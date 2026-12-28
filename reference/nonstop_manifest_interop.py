"""Cross-language HMAC byte interoperability, not compiled Atto guest evidence."""
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from nonstop_manifest import sign, verify

JAVA = r'''
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.util.HexFormat;
public class NonStopManifestMac {
    public static void main(String[] args) throws Exception {
        var key = HexFormat.of().parseHex(args[0]);
        var mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        mac.update("atto/nonstop/checkpoint-authority/v1\0".getBytes(StandardCharsets.US_ASCII));
        mac.update(HexFormat.of().parseHex(args[1]));
        System.out.println(HexFormat.of().formatHex(mac.doFinal()));
    }
}
'''


def main():
    key = bytes(range(32))  # synthetic fixture, never a production key
    count = 0
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / 'NonStopManifestMac.java'
        source.write_text(JAVA, encoding='ascii')
        subprocess.run(['javac', '-d', tmp, str(source)], check=True)
        for scope in ('cluster-a', 'cluster-b'):
            for epoch in (1, 2, (1 << 63)-1):
                for version in (0, 64):
                    for owner in ('p', 'b'):
                        checksum = hashlib.sha256(f'{scope}:{epoch}:{version}:{owner}'.encode()).hexdigest()
                        raw = sign(key, 'key', scope, 'actor', epoch, owner, version, checksum)
                        body, tag = json.loads(raw)
                        def java_mac(text):
                            return subprocess.check_output(['java', '-cp', tmp, 'NonStopManifestMac', key.hex(), text.encode('ascii').hex()], text=True).strip()
                        if java_mac(body) != tag:
                            raise AssertionError('MAC mismatch')
                        if verify(raw, {'key': key}, scope) != ('actor', epoch, owner, version, checksum):
                            raise AssertionError('manifest mismatch')
                        if java_mac(body + ' ') == tag:
                            raise AssertionError('modified bytes accepted')
                        count += 1
    print(json.dumps({'valid_vectors': count, 'tampered_vectors': count}))


if __name__ == '__main__':
    main()
