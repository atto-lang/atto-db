#define _POSIX_C_SOURCE 200809L
#include "sqlite_scheduled_snapshot.h"
#include "sqlite_snapshot_copy_internal.h"
#include <stdlib.h>
#include <stdatomic.h>
struct atto_snapshot_budget { uint64_t limit, persistent_limit; _Atomic uint64_t used, persistent; };

#if defined(__linux__)
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>
#endif
struct atto_sqlite_snapshot_driver {
 atto_sqlite_store *disk,*memory,*capture;
 atto_snapshot_copy *copy;
 uint64_t cut;
 atto_snapshot_budget *budget;
 uint64_t reserved,capture_limit,capture_charge;
 int dynamic_capture;
 atto_sqlite_snapshot_policy p;
 uint64_t now,committed,durable,dirty_since,retry_at,delay;
 int uncertain,draining,failed,lock_fd;
};
atto_sqlite_status atto_snapshot_budget_create_headroom(uint64_t limit,uint64_t headroom,atto_snapshot_budget**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;if(!limit||headroom>=limit)return ATTO_SQLITE_INVALID;
 atto_snapshot_budget*b=malloc(sizeof(*b));if(!b)return ATTO_SQLITE_ERROR;
 b->limit=limit;b->persistent_limit=limit-headroom;atomic_init(&b->used,0);atomic_init(&b->persistent,0);*out=b;return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_snapshot_budget_create(uint64_t limit,atto_snapshot_budget**out){return atto_snapshot_budget_create_headroom(limit,0,out);}
atto_sqlite_status atto_snapshot_budget_usage(const atto_snapshot_budget*b,uint64_t*out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=0;if(!b)return ATTO_SQLITE_INVALID;
 *out=atomic_load(&b->used);return ATTO_SQLITE_OK;
}
/* The supervisor must quiesce all users before destroying the pool. */
atto_sqlite_status atto_snapshot_budget_destroy(atto_snapshot_budget**owner){
 if(!owner||!*owner)return ATTO_SQLITE_INVALID;
 if(atomic_load(&(*owner)->used)||atomic_load(&(*owner)->persistent))return ATTO_SQLITE_BACKPRESSURE;
 free(*owner);*owner=NULL;return ATTO_SQLITE_OK;
}
static int reserve_budget(atto_snapshot_budget*b,uint64_t n){
 uint64_t used=atomic_load(&b->used);
 do{if(n>b->limit-used)return 0;}while(!atomic_compare_exchange_weak(&b->used,&used,used+n));
 return 1;
}
static void release_budget(atto_snapshot_budget*b,uint64_t n){(void)atomic_fetch_sub(&b->used,n);}
/* Permanent reservations are charged against a separate ceiling first.
 * Transient capture reservations can use the full shared ceiling. A failed
 * second CAS admission refunds the provisional persistent charge. */
static int reserve_persistent(atto_snapshot_budget*b,uint64_t n){
 uint64_t used=atomic_load(&b->persistent);
 do{if(n>b->persistent_limit-used)return 0;}while(!atomic_compare_exchange_weak(&b->persistent,&used,used+n));
 if(reserve_budget(b,n))return 1;
 (void)atomic_fetch_sub(&b->persistent,n);return 0;
}
static void release_persistent(atto_snapshot_budget*b,uint64_t n){
 release_budget(b,n);(void)atomic_fetch_sub(&b->persistent,n);
}
/* Release only after the private image has been destroyed. All driver
 * operations are serialized, including this helper. */
static void release_capture(atto_sqlite_snapshot_driver*d){
 atto_sqlite_close(d->capture);d->capture=NULL;
 if(d->capture_charge){release_budget(d->budget,d->capture_charge);d->capture_charge=0;}
}
static uint64_t sat_add(uint64_t a,uint64_t b){return a>UINT64_MAX-b?UINT64_MAX:a+b;}
static int valid(atto_sqlite_snapshot_policy p){
 return p.interval&&p.threshold&&p.retry_base&&p.retry_cap>=p.retry_base&&p.max_pages>0&&p.max_bytes;
}
atto_sqlite_status atto_snapshot_driver_open(const char *path,atto_sqlite_snapshot_policy p,uint64_t now,atto_sqlite_snapshot_driver **out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!path||!*path||!valid(p)||now==UINT64_MAX)return ATTO_SQLITE_INVALID;
 atto_sqlite_snapshot_driver *d=calloc(1,sizeof(*d));
 if(!d)return ATTO_SQLITE_ERROR;
 d->lock_fd=-1;d->p=p;d->now=now;d->delay=p.retry_base;
 atto_sqlite_status s=atto_sqlite_open(path,&d->disk);
 if(s==ATTO_SQLITE_OK)s=atto_sqlite_restore_memory_limited(d->disk,p.max_pages,p.max_bytes,&d->memory);
 if(s!=ATTO_SQLITE_OK){atto_snapshot_driver_close(d);return s;}
 *out=d;return ATTO_SQLITE_OK;
}
/* Directory inode lock avoids lock-file deletion/recreation and aliases of
 * the directory path. Conservative: one cooperating snapshot per directory.
 * Trusted ancestors, private directory, and no nonparticipating writers or
 * renames are preconditions. Do not fork with a live handle. */
atto_sqlite_status atto_snapshot_driver_open_exclusive(const char*path,atto_sqlite_snapshot_policy p,uint64_t now,atto_sqlite_snapshot_driver**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!path||path[0]!='/'||!valid(p)||now==UINT64_MAX)return ATTO_SQLITE_INVALID;
#if defined(__linux__)
 const char*base=strrchr(path,'/')+1;
 if(!*base||!strcmp(base,".")||!strcmp(base,".."))return ATTO_SQLITE_INVALID;
 size_t len=(size_t)(base-path)-1;
 if(!len)return ATTO_SQLITE_INVALID;
 char*dir=malloc(len+1);
 if(!dir)return ATTO_SQLITE_ERROR;
 memcpy(dir,path,len);dir[len]=0;
 int fd=open(dir,O_RDONLY|O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC);
 free(dir);
 if(fd<0)return ATTO_SQLITE_INVALID;
 struct stat st;
 atto_sqlite_status result=ATTO_SQLITE_INVALID;
 if(fstat(fd,&st)!=0||!S_ISDIR(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)!=0)goto done;
 if(flock(fd,LOCK_EX|LOCK_NB)!=0){
  result=(errno==EWOULDBLOCK||errno==EAGAIN)?ATTO_SQLITE_BACKPRESSURE:ATTO_SQLITE_ERROR;
  goto done;
 }
 /* Validate the database and any SQLite-managed sidecars before open.
  * Same-UID hostile filesystem races are outside this advisory contract. */
 static const char*suffixes[]={"","-journal","-wal","-shm"};
 size_t base_len=strlen(base);
 if(base_len>SIZE_MAX-9)goto done;
 char*name=malloc(base_len+9);
 if(!name){result=ATTO_SQLITE_ERROR;goto done;}
 for(size_t i=0;i<sizeof suffixes/sizeof suffixes[0];i++){
  memcpy(name,base,base_len);strcpy(name+base_len,suffixes[i]);
  if(fstatat(fd,name,&st,AT_SYMLINK_NOFOLLOW)==0){
   if(!S_ISREG(st.st_mode)||st.st_nlink!=1||st.st_uid!=geteuid()||(st.st_mode&022)!=0){free(name);goto done;}
  }else if(errno!=ENOENT){free(name);goto done;}
 }
 free(name);
 result=atto_snapshot_driver_open(path,p,now,out);
 if(result==ATTO_SQLITE_OK){(*out)->lock_fd=fd;return result;}
done:
 (void)close(fd);return result;
#else
 (void)p;(void)now;return ATTO_SQLITE_INVALID;
#endif
}
/* Reserve worst-case main image capacity BEFORE opening either store.
 * Capture headroom remains reserved until teardown, even when idle. */
atto_sqlite_status atto_snapshot_driver_open_budgeted(const char*path,atto_sqlite_snapshot_policy p,uint64_t now,atto_snapshot_budget*b,uint64_t capture_bytes,atto_sqlite_snapshot_driver**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!b||!path||!valid(p)||now==UINT64_MAX||capture_bytes>UINT64_MAX-p.max_bytes)return ATTO_SQLITE_INVALID;
 uint64_t total=p.max_bytes+capture_bytes;
 if(!reserve_persistent(b,total))return ATTO_SQLITE_BACKPRESSURE;
 atto_sqlite_status rc=atto_snapshot_driver_open_exclusive(path,p,now,out);
 if(rc!=ATTO_SQLITE_OK){release_persistent(b,total);return rc;}
 (*out)->budget=b;(*out)->reserved=total;(*out)->capture_limit=capture_bytes;return ATTO_SQLITE_OK;
}
/* Unlike fixed headroom, this reserves only the live image at open.
 * Additional capture capacity is acquired immediately before cloning. */
atto_sqlite_status atto_snapshot_driver_open_dynamic(const char*path,atto_sqlite_snapshot_policy p,uint64_t now,atto_snapshot_budget*b,uint64_t capture_limit,atto_sqlite_snapshot_driver**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!capture_limit)return ATTO_SQLITE_INVALID;
 atto_sqlite_status rc=atto_snapshot_driver_open_budgeted(path,p,now,b,0,out);
 if(rc==ATTO_SQLITE_OK){(*out)->dynamic_capture=1;(*out)->capture_limit=capture_limit;}
 return rc;
}
atto_sqlite_result atto_snapshot_driver_put(atto_sqlite_snapshot_driver*d,uint64_t now,const char*id,const uint8_t digest[32],const char*key,int64_t expected,const void*data,size_t bytes){
 atto_sqlite_result r={ATTO_SQLITE_INVALID,0,0};
 if(!d||now<d->now)return r;
 if(d->uncertain){r.status=ATTO_SQLITE_UNKNOWN;return r;}
 if(d->failed){r.status=ATTO_SQLITE_ERROR;return r;}
 if(d->draining){r.status=ATTO_SQLITE_FENCED;return r;}
 if(d->copy&&!d->capture){r.status=ATTO_SQLITE_BACKPRESSURE;return r;}
 /* Preflight counter before the mutation; exhausted clocks must not accept new dirty work. */
 if(now==UINT64_MAX||d->committed==UINT64_MAX){r.status=ATTO_SQLITE_BACKPRESSURE;return r;}
 d->now=now;
 r=atto_sqlite_put(d->memory,id,digest,key,expected,data,bytes);
 if(r.status==ATTO_SQLITE_OK){
  if(d->committed==d->durable)d->dirty_since=now;
  d->committed++;
 }else if(r.status==ATTO_SQLITE_UNKNOWN){
  d->uncertain=1;
  if(d->copy)(void)atto_snapshot_copy_cancel(&d->copy);
  release_capture(d);
 }
 return r;
}
atto_snapshot_tick atto_snapshot_driver_tick(atto_sqlite_snapshot_driver*d,uint64_t now,int force,int copy_pages){
 if(!d||now<d->now||copy_pages<=0||(force!=0&&force!=1))return SNAP_INVALID;
 if(d->uncertain)return SNAP_UNKNOWN;
 if(d->failed)return SNAP_ERROR;
 if(d->copy)return SNAP_COPYING;
 if(now==UINT64_MAX)return SNAP_EXHAUSTED;
 d->now=now;
 if(d->committed==d->durable)return SNAP_CLEAN;
 /* Force bypasses the normal dirty threshold, never retry backoff. */
 if(now<d->retry_at)return SNAP_BACKOFF;
 if(!force&&!d->draining&&d->committed-d->durable<d->p.threshold&&now-d->dirty_since<d->p.interval)return SNAP_NOT_DUE;
 /* Serialized caller: no new write may interleave between capture and credit.
  * The existing SQLite backup transaction provides atomic disk replacement. */
 uint64_t cut=d->committed;
 atto_sqlite_status s=atto_sqlite_snapshot_to_disk(d->memory,d->disk,copy_pages);
 if(s==ATTO_SQLITE_OK){d->durable=cut;d->retry_at=0;d->delay=d->p.retry_base;return SNAP_PUBLISHED;}
 if(s==ATTO_SQLITE_UNKNOWN){d->uncertain=1;return SNAP_UNKNOWN;}
 if(s!=ATTO_SQLITE_BACKPRESSURE){d->failed=1;return SNAP_ERROR;}
 d->retry_at=sat_add(now,d->delay);
 d->delay=d->delay>d->p.retry_cap/2?d->p.retry_cap:d->delay*2;
 return SNAP_RETRY;
}
static atto_snapshot_tick settle_copy(atto_sqlite_snapshot_driver*d,atto_copy_result r){
 if(r==COPY_MORE)return SNAP_COPYING;
 release_capture(d);
 if(r==COPY_PUBLISHED){d->durable=d->cut;d->retry_at=0;d->delay=d->p.retry_base;return SNAP_PUBLISHED;}
 if(r==COPY_UNKNOWN){d->uncertain=1;return SNAP_UNKNOWN;}
 if(r==COPY_ERROR){d->failed=1;return SNAP_ERROR;}
 d->retry_at=sat_add(d->now,d->delay);
 d->delay=d->delay>d->p.retry_cap/2?d->p.retry_cap:d->delay*2;
 return SNAP_RETRY;
}
/* One backup_step per call. Freeze source mutations for the whole copy,
 * so the copied bytes and captured watermark cannot diverge. */
static atto_snapshot_tick tick_copy(atto_sqlite_snapshot_driver*d,uint64_t now,int force,int pages,int isolated,uint64_t extra_bytes,int adaptive){
 if(!d||now<d->now||pages<=0||(force!=0&&force!=1))return SNAP_INVALID;
 if(d->uncertain)return SNAP_UNKNOWN;
 if(d->failed)return SNAP_ERROR;
 if(adaptive)isolated=d->copy?(d->capture!=NULL):!d->draining;
 if(d->copy&&((d->capture!=NULL)!=isolated))return SNAP_INVALID;
 if(d->copy&&d->dynamic_capture&&isolated&&extra_bytes!=d->capture_charge)return SNAP_INVALID;
 if(now==UINT64_MAX){
  atto_copy_result rc=d->copy?atto_snapshot_copy_cancel(&d->copy):COPY_RETRY;
  release_capture(d);
  if(rc==COPY_UNKNOWN){d->uncertain=1;return SNAP_UNKNOWN;}
  d->failed=1;return SNAP_EXHAUSTED;
 }
 d->now=now;
 if(!d->copy){
  if(d->committed==d->durable)return SNAP_CLEAN;
  if(now<d->retry_at)return SNAP_BACKOFF;
  if(!force&&!d->draining&&d->committed-d->durable<d->p.threshold&&now-d->dirty_since<d->p.interval)return SNAP_NOT_DUE;
  if(isolated){
   if(d->dynamic_capture){
    if(!reserve_budget(d->budget,extra_bytes)){
     if(!adaptive)return settle_copy(d,COPY_RETRY);
     isolated=0;
    }else d->capture_charge=extra_bytes;
   }
   if(isolated){
    atto_sqlite_status rc=atto_snapshot_clone_memory(d->memory,d->p.max_pages,extra_bytes,&d->capture);
    if(rc==ATTO_SQLITE_BACKPRESSURE&&adaptive){release_capture(d);isolated=0;}
    else if(rc==ATTO_SQLITE_BACKPRESSURE)return settle_copy(d,COPY_RETRY);
    else if(rc==ATTO_SQLITE_UNKNOWN)return settle_copy(d,COPY_UNKNOWN);
    else if(rc!=ATTO_SQLITE_OK)return settle_copy(d,COPY_ERROR);
   }
  }
  atto_sqlite_status s=atto_snapshot_copy_start(d->capture?d->capture:d->memory,d->disk,&d->copy);
  if(s!=ATTO_SQLITE_OK)return settle_copy(d,COPY_ERROR);
  d->cut=d->committed;
 }
 return settle_copy(d,atto_snapshot_copy_step(&d->copy,pages));
}
atto_snapshot_tick atto_snapshot_driver_tick_incremental(atto_sqlite_snapshot_driver*d,uint64_t now,int force,int pages){
 return tick_copy(d,now,force,pages,0,0,0);
}
/* Capture itself is synchronous, bounded by page/byte admission; subsequent
 * disk batches use only the immutable private image. */
atto_snapshot_tick atto_snapshot_driver_tick_isolated(atto_sqlite_snapshot_driver*d,uint64_t now,int force,int pages,uint64_t extra_bytes){
 if(!extra_bytes||!d||(d->budget&&extra_bytes>d->capture_limit))return SNAP_INVALID;
 return tick_copy(d,now,force,pages,1,extra_bytes,0);
}
/* Adaptive dynamic mode: prefer an isolated image; if main-image capacity
 * is unavailable, freeze source mutations and copy directly. During drain,
 * avoid a new clone entirely. A live backup retains its original mode. */
atto_snapshot_tick atto_snapshot_driver_tick_adaptive(atto_sqlite_snapshot_driver*d,uint64_t now,int force,int pages,uint64_t extra_bytes){
 if(!d||!d->dynamic_capture||!extra_bytes||extra_bytes>d->capture_limit)return SNAP_INVALID;
 return tick_copy(d,now,force,pages,1,extra_bytes,1);
}
atto_snapshot_tick atto_snapshot_driver_cancel_copy(atto_sqlite_snapshot_driver*d,uint64_t now){
 if(!d||!d->copy||now<d->now||now==UINT64_MAX)return SNAP_INVALID;
 d->now=now;return settle_copy(d,atto_snapshot_copy_cancel(&d->copy));
}
atto_sqlite_status atto_snapshot_driver_progress(const atto_sqlite_snapshot_driver*d,atto_snapshot_progress*out){
 if(!d||!out)return ATTO_SQLITE_INVALID;
 *out=(atto_snapshot_progress){d->committed,d->durable,d->now,d->retry_at,d->uncertain};return ATTO_SQLITE_OK;
}
/* The owner can disarm its timer when no work remains. Never arm a timer
 * at UINT64_MAX: that value is reserved for terminal clock exhaustion. */
atto_sqlite_status atto_snapshot_driver_deadline(const atto_sqlite_snapshot_driver*d,uint64_t*out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=0;
 if(!d)return ATTO_SQLITE_INVALID;
 if(d->uncertain)return ATTO_SQLITE_UNKNOWN;
 if(d->failed)return ATTO_SQLITE_ERROR;
 if(d->committed==d->durable)return ATTO_SQLITE_NOT_FOUND;
 uint64_t due=d->copy||d->draining||d->committed-d->durable>=d->p.threshold?d->now:sat_add(d->dirty_since,d->p.interval);
 if(due<d->now)due=d->now;
 if(due<d->retry_at)due=d->retry_at;
 if(due==UINT64_MAX)return ATTO_SQLITE_BACKPRESSURE;
 *out=due;return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_snapshot_driver_begin_shutdown(atto_sqlite_snapshot_driver*d,uint64_t now){
 if(!d||now<d->now||now==UINT64_MAX)return ATTO_SQLITE_INVALID;
 if(d->uncertain)return ATTO_SQLITE_UNKNOWN;
 if(d->failed)return ATTO_SQLITE_ERROR;
 d->now=now;d->draining=1;
 return d->committed==d->durable?ATTO_SQLITE_OK:ATTO_SQLITE_BACKPRESSURE;
}
atto_sqlite_status atto_snapshot_driver_finish_shutdown(atto_sqlite_snapshot_driver**owner){
 if(!owner||!*owner)return ATTO_SQLITE_INVALID;
 atto_sqlite_snapshot_driver*d=*owner;
 if(d->uncertain)return ATTO_SQLITE_UNKNOWN;
 if(d->failed)return ATTO_SQLITE_ERROR;
 if(!d->draining)return ATTO_SQLITE_INVALID;
 if(d->copy||d->committed!=d->durable)return ATTO_SQLITE_BACKPRESSURE;
 atto_snapshot_driver_close(d);*owner=NULL;return ATTO_SQLITE_OK;
}
void atto_snapshot_driver_close(atto_sqlite_snapshot_driver*d){
 if(d){if(d->copy)(void)atto_snapshot_copy_cancel(&d->copy);release_capture(d);atto_sqlite_close(d->memory);atto_sqlite_close(d->disk);
#if defined(__linux__)
 if(d->lock_fd>=0)(void)close(d->lock_fd);
#endif
 if(d->budget)release_persistent(d->budget,d->reserved);
 free(d);}
}

typedef struct { uint64_t ticket,target,expires; atto_snapshot_wait wait; } wait_slot;
typedef struct {
 atto_sqlite_snapshot_driver *driver;
 uint64_t id;
 wait_slot waits[ATTO_SNAPSHOT_MAX_TICKETS];
 int stopped;
} scheduler_slot;
struct atto_snapshot_scheduler {
 size_t capacity,cursor,tickets_per_slot,receipt_cursor;int pages;uint64_t now,next,next_ticket;
 scheduler_slot slots[];
};
static scheduler_slot *find_slot(atto_snapshot_scheduler*s,uint64_t id){
 if(!s||!id)return NULL;
 for(size_t i=0;i<s->capacity;i++)if(s->slots[i].driver&&s->slots[i].id==id)return &s->slots[i];
 return NULL;
}
atto_sqlite_status atto_snapshot_scheduler_create_with_tickets(size_t capacity,size_t tickets_per_slot,int pages,uint64_t now,atto_snapshot_scheduler**out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=NULL;
 if(!capacity||capacity>1024||!tickets_per_slot||tickets_per_slot>ATTO_SNAPSHOT_MAX_TICKETS||pages<=0||now==UINT64_MAX)return ATTO_SQLITE_INVALID;
 atto_snapshot_scheduler*s=calloc(1,sizeof(*s)+capacity*sizeof(scheduler_slot));
 if(!s)return ATTO_SQLITE_ERROR;
 s->capacity=capacity;s->tickets_per_slot=tickets_per_slot;s->pages=pages;s->now=now;s->next=1;s->next_ticket=1;*out=s;return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_snapshot_scheduler_create(size_t capacity,int pages,uint64_t now,atto_snapshot_scheduler**out){
 return atto_snapshot_scheduler_create_with_tickets(capacity,1,pages,now,out);
}
atto_sqlite_status atto_snapshot_scheduler_attach(atto_snapshot_scheduler*s,atto_sqlite_snapshot_driver**owner,uint64_t*id){
 if(!id)return ATTO_SQLITE_INVALID;
 *id=0;
 if(!s||!owner||!*owner)return ATTO_SQLITE_INVALID;
 atto_sqlite_snapshot_driver*d=*owner;
 if(!d->dynamic_capture||d->copy||d->now>s->now||d->uncertain||d->failed)return ATTO_SQLITE_INVALID;
 if(s->next==UINT64_MAX)return ATTO_SQLITE_BACKPRESSURE;
 for(size_t i=0;i<s->capacity;i++)if(!s->slots[i].driver){
  s->slots[i]=(scheduler_slot){.driver=d,.id=s->next++};*id=s->slots[i].id;*owner=NULL;return ATTO_SQLITE_OK;
 }
 return ATTO_SQLITE_BACKPRESSURE;
}
static int scheduler_time(atto_snapshot_scheduler*s,uint64_t now){
 if(!s||now<s->now||now==UINT64_MAX)return 0;
 s->now=now;
 for(size_t i=0;i<s->capacity;i++){
  scheduler_slot*x=&s->slots[i];
  if(!x->driver)continue;
  for(size_t j=0;j<s->tickets_per_slot;j++){
   wait_slot*w=&x->waits[j];if(w->ticket&&w->wait==SNAP_WAIT_PENDING&&now>=w->expires)w->wait=SNAP_WAIT_EXPIRED;
  }
 }
 return 1;
}
static wait_slot*find_wait(scheduler_slot*x,uint64_t ticket){
 if(!x||!ticket)return NULL;
 for(size_t j=0;j<ATTO_SNAPSHOT_MAX_TICKETS;j++)if(x->waits[j].ticket==ticket)return &x->waits[j];
 return NULL;
}
static int has_pending(const scheduler_slot*x){
 for(size_t j=0;j<ATTO_SNAPSHOT_MAX_TICKETS;j++)if(x->waits[j].ticket&&x->waits[j].wait==SNAP_WAIT_PENDING)return 1;
 return 0;
}
static void settle_wait(scheduler_slot*x){
 for(size_t j=0;j<ATTO_SNAPSHOT_MAX_TICKETS;j++){
  wait_slot*w=&x->waits[j];if(!w->ticket||w->wait!=SNAP_WAIT_PENDING)continue;
  if(x->driver->durable>=w->target)w->wait=SNAP_WAIT_DURABLE;
  else if(x->driver->uncertain)w->wait=SNAP_WAIT_UNKNOWN;
  else if(x->driver->failed||x->stopped)w->wait=SNAP_WAIT_FAILED;
 }
}
/* A pending ticket requests early service but never bypasses retry backoff.
 * Its deadline is also a wakeup even if retry is scheduled later. */
static atto_sqlite_status slot_due(const scheduler_slot*x,uint64_t now,uint64_t*out){
 atto_sqlite_status r=atto_snapshot_driver_deadline(x->driver,out);
 if(has_pending(x)&&!x->driver->uncertain&&!x->driver->failed){
  uint64_t due=x->driver->retry_at>now?x->driver->retry_at:now;
  if(due!=UINT64_MAX){*out=due;return ATTO_SQLITE_OK;}
 }
 return r;
}
atto_sqlite_status atto_snapshot_scheduler_request(atto_snapshot_scheduler*s,uint64_t id,uint64_t now,uint64_t expires,uint64_t*ticket){
 if(!ticket)return ATTO_SQLITE_INVALID;
 *ticket=0;
 scheduler_slot*x=find_slot(s,id);
 if(!x||x->stopped||expires<=now||expires==UINT64_MAX||!scheduler_time(s,now))return ATTO_SQLITE_INVALID;
 if(s->next_ticket==UINT64_MAX)return ATTO_SQLITE_BACKPRESSURE;
 for(size_t j=0;j<s->tickets_per_slot;j++){
  wait_slot*w=&x->waits[j];if(w->ticket)continue;
  *w=(wait_slot){s->next_ticket++,x->driver->committed,expires,SNAP_WAIT_PENDING};
  settle_wait(x);*ticket=w->ticket;return ATTO_SQLITE_OK;
 }
 return ATTO_SQLITE_BACKPRESSURE;
}
atto_sqlite_status atto_snapshot_scheduler_wait(atto_snapshot_scheduler*s,uint64_t id,uint64_t ticket,uint64_t now,atto_snapshot_wait*out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=SNAP_WAIT_FAILED;
 scheduler_slot*x=find_slot(s,id);
 wait_slot*w=find_wait(x,ticket);
 if(!w||!scheduler_time(s,now))return ATTO_SQLITE_INVALID;
 settle_wait(x);*out=w->wait;return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_snapshot_scheduler_cancel_wait(atto_snapshot_scheduler*s,uint64_t id,uint64_t ticket,uint64_t now){
 scheduler_slot*x=find_slot(s,id);
 wait_slot*w=find_wait(x,ticket);
 if(!w||!scheduler_time(s,now))return ATTO_SQLITE_INVALID;
 if(w->wait==SNAP_WAIT_PENDING)w->wait=SNAP_WAIT_CANCELLED;
 return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_snapshot_scheduler_release_wait(atto_snapshot_scheduler*s,uint64_t id,uint64_t ticket){
 scheduler_slot*x=find_slot(s,id);
 wait_slot*w=find_wait(x,ticket);
 if(!w)return ATTO_SQLITE_INVALID;
 if(w->wait==SNAP_WAIT_PENDING)return ATTO_SQLITE_BACKPRESSURE;
 *w=(wait_slot){0};return ATTO_SQLITE_OK;
}
atto_sqlite_result atto_snapshot_scheduler_put(atto_snapshot_scheduler*s,uint64_t id,uint64_t now,const char*op,const uint8_t digest[32],const char*key,int64_t expected,const void*bytes,size_t n){
 scheduler_slot*x=find_slot(s,id);atto_sqlite_result r={ATTO_SQLITE_INVALID,0,0};
 if(!x||!scheduler_time(s,now))return r;
 if(x->stopped){r.status=ATTO_SQLITE_FENCED;return r;}
 r=atto_snapshot_driver_put(x->driver,now,op,digest,key,expected,bytes,n);settle_wait(x);return r;
}
atto_sqlite_status atto_snapshot_scheduler_deadline(const atto_snapshot_scheduler*s,uint64_t*out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=0;if(!s)return ATTO_SQLITE_INVALID;
 uint64_t min=UINT64_MAX;
 for(size_t i=0;i<s->capacity;i++){
  const scheduler_slot*x=&s->slots[i];if(!x->driver||x->stopped)continue;
  for(size_t j=0;j<s->tickets_per_slot;j++){
   const wait_slot*w=&x->waits[j];if(w->ticket&&w->wait==SNAP_WAIT_PENDING&&w->expires<min)min=w->expires;
  }
  uint64_t due=0;atto_sqlite_status r=slot_due(x,s->now,&due);
  if(r==ATTO_SQLITE_NOT_FOUND)continue;
  if(r!=ATTO_SQLITE_OK){*out=s->now;return ATTO_SQLITE_OK;}
  if(due<min)min=due;
 }
 if(min==UINT64_MAX)return ATTO_SQLITE_NOT_FOUND;
 *out=min<s->now?s->now:min;return ATTO_SQLITE_OK;
}
atto_sqlite_status atto_snapshot_scheduler_turn(atto_snapshot_scheduler*s,uint64_t now,atto_snapshot_turn*out){
 if(!out)return ATTO_SQLITE_INVALID;
 *out=(atto_snapshot_turn){0,SNAP_CLEAN};
 if(!scheduler_time(s,now))return ATTO_SQLITE_INVALID;
 for(size_t k=0;k<s->capacity;k++){
  size_t i=(s->cursor+k)%s->capacity;scheduler_slot*x=&s->slots[i];
  if(!x->driver||x->stopped)continue;
  uint64_t due=0;atto_sqlite_status r=slot_due(x,now,&due);
  if(r==ATTO_SQLITE_NOT_FOUND||(r==ATTO_SQLITE_OK&&due>now))continue;
  out->id=x->id;s->cursor=(i+1)%s->capacity;
  if(r!=ATTO_SQLITE_OK)out->tick=r==ATTO_SQLITE_UNKNOWN?SNAP_UNKNOWN:r==ATTO_SQLITE_BACKPRESSURE?SNAP_EXHAUSTED:SNAP_ERROR;
  else out->tick=atto_snapshot_driver_tick_adaptive(x->driver,now,has_pending(x),s->pages,x->driver->capture_limit);
  if(out->tick==SNAP_UNKNOWN||out->tick==SNAP_ERROR||out->tick==SNAP_INVALID||out->tick==SNAP_EXHAUSTED)x->stopped=1;
  settle_wait(x);return ATTO_SQLITE_OK;
 }
 return ATTO_SQLITE_NOT_FOUND;
}
atto_snapshot_tick atto_snapshot_scheduler_cancel(atto_snapshot_scheduler*s,uint64_t id,uint64_t now){
 scheduler_slot*x=find_slot(s,id);
 if(!x||x->stopped||!scheduler_time(s,now))return SNAP_INVALID;
 atto_snapshot_tick r=atto_snapshot_driver_cancel_copy(x->driver,now);settle_wait(x);return r;
}
atto_sqlite_status atto_snapshot_scheduler_drain(atto_snapshot_scheduler*s,uint64_t id,uint64_t now){
 scheduler_slot*x=find_slot(s,id);if(!x||!scheduler_time(s,now))return ATTO_SQLITE_INVALID;
 /* Stopped means supervisor intervention is required; do not claim drain. */
 if(x->stopped)return ATTO_SQLITE_ERROR;
 return atto_snapshot_driver_begin_shutdown(x->driver,now);
}
atto_sqlite_status atto_snapshot_scheduler_finish(atto_snapshot_scheduler*s,uint64_t id){
 scheduler_slot*x=find_slot(s,id);if(!x)return ATTO_SQLITE_INVALID;
 if(x->stopped)return ATTO_SQLITE_ERROR;
 for(size_t j=0;j<s->tickets_per_slot;j++)if(x->waits[j].ticket)return ATTO_SQLITE_BACKPRESSURE;
 return atto_snapshot_driver_finish_shutdown(&x->driver);
}
atto_sqlite_status atto_snapshot_scheduler_abort(atto_snapshot_scheduler*s,uint64_t id){
 scheduler_slot*x=find_slot(s,id);if(!x)return ATTO_SQLITE_INVALID;
 atto_snapshot_driver_close(x->driver);x->driver=NULL;return ATTO_SQLITE_OK;
}
void atto_snapshot_scheduler_destroy(atto_snapshot_scheduler*s){
 if(s){for(size_t i=0;i<s->capacity;i++)atto_snapshot_driver_close(s->slots[i].driver);free(s);}
}

/* Receipt copies are non-destructive. A supervisor acknowledges successful
 * delivery using release_wait. Unacknowledged receipts may be returned again.
 * Independent cursor prevents low-index retained receipts starving others. */
atto_sqlite_status atto_snapshot_scheduler_collect(atto_snapshot_scheduler*s,uint64_t now,atto_snapshot_receipt*out,size_t capacity,size_t*count){
 if(!count)return ATTO_SQLITE_INVALID;
 *count=0;
 if(!s||!out||!capacity||capacity>ATTO_SNAPSHOT_MAX_RECEIPT_BATCH||!scheduler_time(s,now))return ATTO_SQLITE_INVALID;
 const size_t total=s->capacity*s->tickets_per_slot;
 const size_t start=s->receipt_cursor;
 for(size_t k=0;k<total;k++){
  size_t i=(start+k)%total;
  scheduler_slot*x=&s->slots[i/s->tickets_per_slot];
  if(!x->driver)continue;
  const wait_slot*w=&x->waits[i%s->tickets_per_slot];
  if(!w->ticket||w->wait==SNAP_WAIT_PENDING)continue;
  out[*count]=(atto_snapshot_receipt){.id=x->id,.ticket=w->ticket,.target=w->target,.outcome=w->wait};
  (*count)++;
  s->receipt_cursor=(i+1)%total;
  if(*count==capacity)break;
 }
 return *count?ATTO_SQLITE_OK:ATTO_SQLITE_NOT_FOUND;
}
