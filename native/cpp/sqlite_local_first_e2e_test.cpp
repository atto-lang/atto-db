// The SQLite store used the way a local-first app uses it.
//
// 1. A phone (a separate process) writes records and sends them to a server, and is killed at
//    random moments. Nothing it reported as saved may be lost, and the server must end up with
//    every change once and in order.
// 2. A laptop receives those changes late, twice and out of order, and must end up the same.
// 3. Thousands of random writes, compared with a plain std::map that does the same.
//
// Build: cc -c native/sqlite_local_store.c -o store.o && c++ -std=c++17 -Inative store.o native/cpp/sqlite_local_first_e2e_test.cpp -lsqlite3
extern "C" {
#include "sqlite_local_store.h"
}
#include <algorithm>
#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <random>
#include <string>
#include <sys/wait.h>
#include <unistd.h>
#include <utility>
#include <vector>

namespace {
#define CHECK(condition) \
  do { if (!(condition)) { std::fprintf(stderr, "%s:%d: failed: %s\n", __FILE__, __LINE__, #condition); std::exit(1); } } while (0)

struct Folder {
  std::string path;
  Folder() { char name[] = "/tmp/atto-local-first-XXXXXX"; CHECK(mkdtemp(name)); path = name; }
  ~Folder() {
    for (const char *file : {"phone", "laptop", "model"})
      for (const char *end : {"", "-wal", "-shm", "-journal"}) unlink((path + "/" + file + end).c_str());
    rmdir(path.c_str());
  }
};

struct Store {
  atto_sqlite_store *raw = nullptr;
  explicit Store(const std::string &path) { CHECK(atto_sqlite_open(path.c_str(), &raw) == ATTO_SQLITE_OK); }
  ~Store() { atto_sqlite_close(raw); }
  Store(const Store &) = delete;
};

struct Digest {
  uint8_t bytes[32] = {};
  explicit Digest(const std::string &text) {
    uint64_t hash = 1469598103934665603u;
    for (int i = 0; i < 4; i++) {
      for (unsigned char c : text) hash = (hash ^ c) * 1099511628211u;
      std::memcpy(bytes + 8 * i, &hash, 8);
    }
  }
};

// ---------------------------------------------------------------- the phone and the server

constexpr int kChanges = 60, kRecords = 5;
struct Change { int64_t version; char id[24], key[24], value[40]; };
struct Message { char kind; int number; Change change; };  // 'S'aved, or 'C'hange to send

std::string id_of(int n) { return "change-" + std::to_string(n); }
std::string key_of(int n) { return "record/" + std::to_string(n % kRecords); }
std::string value_of(int n) { return "value of change " + std::to_string(n); }

atto_sqlite_status save(atto_sqlite_store *store, int n) {
  const std::string value = value_of(n);
  return atto_sqlite_put(store, id_of(n).c_str(), Digest(value).bytes, key_of(n).c_str(), n / kRecords, value.data(), value.size()).status;
}

void phone(const std::string &path, int to_server, int from_server) {
  const auto need = [](bool ok, int code) { if (!ok) _exit(code); };
  atto_sqlite_store *store = nullptr;
  need(atto_sqlite_open(path.c_str(), &store) == ATTO_SQLITE_OK, 10);
  const auto send_all = [&](int most) {
    for (int sent = 0; sent < most; sent++) {
      atto_sqlite_outbox_event event{};
      const auto status = atto_sqlite_next_durable_outbox(store, &event, 1024);
      if (status == ATTO_SQLITE_NOT_FOUND) return;
      need(status == ATTO_SQLITE_OK, 11);
      Message message{};
      message.kind = 'C';
      message.change.version = event.version;
      std::snprintf(message.change.id, sizeof message.change.id, "%s", event.operation_id);
      std::snprintf(message.change.key, sizeof message.change.key, "%s", event.record_key);
      need(event.payload_length < sizeof message.change.value, 12);
      std::memcpy(message.change.value, event.payload, event.payload_length);
      need(write(to_server, &message, sizeof message) == sizeof message, 13);
      int64_t sequence = 0;
      need(read(from_server, &sequence, sizeof sequence) == sizeof sequence, 14);
      need(atto_sqlite_ack_durable_head(store, &event, sequence) == ATTO_SQLITE_OK, 15);
      atto_sqlite_free_outbox_event(&event);
    }
  };
  for (int n = 0; n < kChanges; n++) {
    const auto status = save(store, n);  // After a restart the earlier ones are replayed.
    need(status == ATTO_SQLITE_OK || status == ATTO_SQLITE_REPLAYED, 16);
    Message message{};
    message.kind = 'S';
    message.number = n;
    need(write(to_server, &message, sizeof message) == sizeof message, 17);
    if (n % 3 == 2) send_all(2);  // Slower than the writes, so a backlog builds up.
  }
  send_all(kChanges);
  atto_sqlite_close(store);
  _exit(0);
}

std::vector<Change> phone_and_server(const std::string &path, std::mt19937 &random) {
  std::vector<Change> log;
  std::map<std::string, int64_t> known;
  int saved = -1, kills = 0;
  for (bool finished = false; !finished;) {
    int up[2], down[2];
    CHECK(pipe(up) == 0 && pipe(down) == 0);
    const pid_t child = fork();
    CHECK(child >= 0);
    if (child == 0) { close(up[0]); close(down[1]); phone(path, up[1], down[0]); }
    close(up[1]);
    close(down[0]);
    // Kill after a number of messages: on a message, so the answer to it gets lost, or just after.
    int left = kills < 15 ? 1 + static_cast<int>(random() % 40) : -1;
    const bool lose_answer = random() % 2 == 0;
    Message message{};
    size_t have = 0;
    for (;;) {
      const ssize_t got = read(up[0], reinterpret_cast<char *>(&message) + have, sizeof message - have);
      if (got < 0 && errno == EINTR) continue;
      CHECK(got >= 0);
      if (got == 0) break;
      have += static_cast<size_t>(got);
      if (have < sizeof message) continue;
      have = 0;
      const bool last = left > 0 && --left == 0;
      if (message.kind == 'S') {
        if (message.number > saved) saved = message.number;
      } else {
        const auto entry = known.emplace(message.change.id, static_cast<int64_t>(log.size()) + 1);
        if (entry.second) log.push_back(message.change);
        if (last && lose_answer) kill(child, SIGKILL);
        const ssize_t answered = write(down[1], &entry.first->second, sizeof(int64_t));
        CHECK(answered == sizeof(int64_t) || errno == EPIPE);
      }
      if (last) {
        usleep(random() % 1500);
        kill(child, SIGKILL);
      }
    }
    close(up[0]);
    close(down[1]);
    int status = 0;
    CHECK(waitpid(child, &status, 0) == child);
    if (WIFSIGNALED(status)) {
      CHECK(WTERMSIG(status) == SIGKILL);
      kills++;
    } else {
      if (WEXITSTATUS(status) != 0) std::fprintf(stderr, "the phone stopped with code %d\n", WEXITSTATUS(status));
      CHECK(WEXITSTATUS(status) == 0);
      finished = true;
    }
    Store after(path);
    for (int n = 0; n <= saved; n++) CHECK(save(after.raw, n) == ATTO_SQLITE_REPLAYED);
  }
  CHECK(kills > 0 && saved == kChanges - 1);
  CHECK(log.size() == kChanges);
  for (int n = 0; n < kChanges; n++) {
    CHECK(log[n].id == id_of(n) && log[n].key == key_of(n) && log[n].value == value_of(n));
    CHECK(log[n].version == n / kRecords + 1);
  }
  std::printf("PASS a phone killed %d times lost nothing and sent every change once, in order\n", kills);
  return log;
}

// ---------------------------------------------------------------- the laptop

std::pair<int64_t, std::string> read_record(atto_sqlite_store *store, const std::string &key, bool remote) {
  int64_t version = 0;
  void *payload = nullptr;
  size_t length = 0;
  const auto status = (remote ? atto_sqlite_get_remote : atto_sqlite_get)(store, key.c_str(), &version, &payload, &length);
  if (status == ATTO_SQLITE_NOT_FOUND) return {0, ""};
  CHECK(status == ATTO_SQLITE_OK);
  std::string value(static_cast<char *>(payload), length);
  atto_sqlite_free(payload);
  return {version, value};
}

void laptop(const std::string &path, const std::string &phone_path, const std::vector<Change> &log, std::mt19937 &random) {
  int64_t cursor = 0;
  int refused = 0;
  while (cursor < static_cast<int64_t>(log.size())) {
    Store store(path);
    for (int delivery = 0; delivery < 25; delivery++) {
      // Somewhere near the next change: already seen, exactly next, or too early.
      const int64_t sequence = std::max<int64_t>(1, std::min<int64_t>(log.size(), cursor - 2 + static_cast<int64_t>(random() % 6)));
      const Change &change = log[sequence - 1];
      const std::string value = change.value;
      const auto apply = [&](const std::string &body) {
        return atto_sqlite_apply_remote(store.raw, sequence, change.id, Digest(body).bytes, change.key, change.version, body.data(), body.size()).status;
      };
      const auto expected = sequence <= cursor ? ATTO_SQLITE_REPLAYED : sequence == cursor + 1 ? ATTO_SQLITE_OK : ATTO_SQLITE_GAP;
      CHECK(apply(value) == expected);
      if (expected == ATTO_SQLITE_OK) cursor++; else refused++;
      if (expected == ATTO_SQLITE_REPLAYED) CHECK(apply("changed on the way") == ATTO_SQLITE_ID_COLLISION);
      int64_t stored = -1;
      CHECK(atto_sqlite_get_remote_cursor(store.raw, &stored) == ATTO_SQLITE_OK && stored == cursor);
    }
  }
  CHECK(refused > 0);
  Store mine(path), theirs(phone_path);
  for (int n = 0; n < kRecords; n++) {
    const auto record = read_record(mine.raw, key_of(n), true);
    CHECK(record.first == kChanges / kRecords);
    CHECK(record == read_record(theirs.raw, key_of(n), false));
  }
  std::printf("PASS a laptop ends up the same after %d late, early and repeated deliveries\n", refused);
}

// ---------------------------------------------------------------- random writes against a map

void random_writes(const std::string &path, std::mt19937 &random) {
  struct Write { std::string key; int64_t expected; std::string value; };
  std::map<std::string, std::pair<int64_t, std::string>> records;
  std::map<std::string, Write> done;
  const std::vector<std::string> keys = {"a", "A", "a ", "\xc3\xa9\xe6\xbc\xa2\xf0\x9f\x99\x82", "'; DROP TABLE records; --", std::string(500, 'k')};
  const std::vector<std::string> values = {"", std::string("\0nul\0", 5), "text", std::string(5000, 'v')};
  int counts[11] = {};
  for (int round = 0; round < 30; round++) {
    Store store(path);  // Everything must survive closing and opening.
    for (const auto &key : keys) {
      const auto want = records.find(key);
      CHECK(read_record(store.raw, key, false) == (want == records.end() ? std::pair<int64_t, std::string>{0, ""} : want->second));
    }
    for (int step = 0; step < 60; step++) {
      Write next{keys[random() % keys.size()], 0, values[random() % values.size()]};
      const int64_t version = records.count(next.key) ? records[next.key].first : 0;
      next.expected = random() % 4 == 0 ? static_cast<int64_t>(random() % 5) : version;
      std::string id = "op-" + std::to_string(round * 60 + step);
      if (!done.empty() && random() % 4 == 0) {
        auto old = done.begin();
        std::advance(old, random() % done.size());
        id = old->first;
        if (random() % 2 == 0) next = old->second;
      }
      atto_sqlite_status want;
      const auto old = done.find(id);
      if (old != done.end())
        want = old->second.key == next.key && old->second.expected == next.expected && old->second.value == next.value ? ATTO_SQLITE_REPLAYED : ATTO_SQLITE_ID_COLLISION;
      else
        want = next.expected == version ? ATTO_SQLITE_OK : ATTO_SQLITE_CONFLICT;
      const auto result = atto_sqlite_put(store.raw, id.c_str(), Digest(next.value).bytes, next.key.c_str(), next.expected, next.value.data(), next.value.size());
      CHECK(result.status == want);
      counts[want]++;
      if (want == ATTO_SQLITE_OK) {
        CHECK(result.version == version + 1);
        records[next.key] = {version + 1, next.value};
        done[id] = next;
      }
      const auto now = records.find(next.key);
      if (now != records.end()) CHECK(read_record(store.raw, next.key, false) == now->second);
    }
  }
  for (const auto status : {ATTO_SQLITE_OK, ATTO_SQLITE_REPLAYED, ATTO_SQLITE_CONFLICT, ATTO_SQLITE_ID_COLLISION}) CHECK(counts[status] > 20);
  std::printf("PASS 1800 random writes match a plain map\n");
}
}  // namespace

int main(int argc, char **argv) {
  std::signal(SIGPIPE, SIG_IGN);
  const unsigned seed = argc > 1 ? static_cast<unsigned>(std::strtoul(argv[1], nullptr, 10)) : 1;
  std::printf("seed %u\n", seed);
  std::fflush(stdout);
  std::mt19937 random(seed);
  Folder folder;
  const auto log = phone_and_server(folder.path + "/phone", random);
  laptop(folder.path + "/laptop", folder.path + "/phone", log, random);
  random_writes(folder.path + "/model", random);
}
