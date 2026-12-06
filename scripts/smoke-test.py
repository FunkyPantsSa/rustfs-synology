#!/usr/bin/env python3
"""Run the actual packaged Linux executable on a matching native CI runner."""
import argparse
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


def copy_member(archive, name, destination):
    member = archive.getmember(name)
    if not member.isfile():
        raise ValueError(f'Expected a regular archive member: {name}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with archive.extractfile(member) as source, destination.open('wb') as output:
        shutil.copyfileobj(source, output)
    destination.chmod(member.mode & 0o777)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spk', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='rustfs-spk-smoke-') as directory:
        root = Path(directory)
        with tarfile.open(args.spk) as spk:
            for name in ('deploy-config', 'package-lock', 'sync-console-link', 'preinst', 'postinst', 'preupgrade', 'postupgrade', 'start-stop-status'):
                copy_member(spk, f'scripts/{name}', root / 'scripts' / name)
            payload = spk.extractfile('package.tgz')
            with tarfile.open(fileobj=payload, mode='r:gz') as package:
                copy_member(package, 'bin/rustfs', root / 'target/bin/rustfs')
                for name in ('config', 'index.html', 'launcher.js', 'launcher.css', 'console-settings.js'):
                    copy_member(package, 'ui/' + name, root / 'target/ui' / name)

        def choose_ports():
            # Hold both sockets until selected, so the two ports cannot be equal.
            listeners = [socket.socket(), socket.socket()]
            try:
                for listener in listeners:
                    listener.bind(('127.0.0.1', 0))
                return [listener.getsockname()[1] for listener in listeners]
            finally:
                for listener in listeners:
                    listener.close()

        api_port, console_port = choose_ports()
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(('RUSTFS_', 'wizard_', 'SYNOPKG_TEMP_'))}
        # Cover printable AK punctuation and whitespace in a real SigV4 request.
        access_key = "smoke key,\"quote'-$HOME"
        secret_key = "smoke' secret-$key"
        env.update(SYNOPKG_PKGDEST=str(root / 'target'), SYNOPKG_PKGVAR=str(root / 'var'),
                   wizard_api_port=str(api_port), wizard_web_port=str(console_port),
                   wizard_access_key=access_key, wizard_secret_key=secret_key)

        def run(name, *arguments, check=True):
            return subprocess.run(['sh', str(root / 'scripts' / name), *arguments],
                                  env=env, check=check, timeout=90)

        def wait_http(url):
            deadline = time.monotonic() + 90
            last_error = None
            while time.monotonic() < deadline:
                if run('start-stop-status', 'status', check=False).returncode:
                    raise RuntimeError('Packaged RustFS process exited before becoming ready')
                try:
                    with urllib.request.urlopen(url, timeout=2) as response:
                        if response.status == 200:
                            print(f'HTTP 200: {url}', flush=True)
                            return
                except (urllib.error.URLError, TimeoutError, OSError) as error:
                    last_error = error
                time.sleep(1)
            raise RuntimeError(f'Endpoint did not become ready: {url}: {last_error}')

        def verify_credentials(*, console_login=False, rejected=False):
            # The Web console signs STS AssumeRole on its own port to sign in.
            # Also verify S3 directly: HTTP readiness alone cannot prove AK/SK work.
            signing_secret = secret_key + '-wrong' if rejected else secret_key
            host = f'127.0.0.1:{console_port if console_login else api_port}'
            service = 'sts' if console_login else 's3'
            body = urllib.parse.urlencode({
                'Action': 'AssumeRole', 'Version': '2011-06-15',
                'RoleArn': 'arn:aws:iam::*:role/Admin', 'RoleSessionName': 'console',
                'DurationSeconds': '43200',
            }).encode() if console_login else None
            method = 'POST' if console_login else 'GET'
            now = datetime.now(timezone.utc)
            stamp, day = now.strftime('%Y%m%dT%H%M%SZ'), now.strftime('%Y%m%d')
            payload_hash = hashlib.sha256(body or b'').hexdigest()
            request_headers = {'host': host, 'x-amz-content-sha256': payload_hash, 'x-amz-date': stamp}
            if console_login:
                request_headers['content-type'] = 'application/x-www-form-urlencoded'
            signed_headers = ';'.join(sorted(request_headers))
            headers = ''.join(f'{name}:{request_headers[name]}\n' for name in sorted(request_headers))
            canonical = f'{method}\n/\n\n{headers}\n{signed_headers}\n{payload_hash}'
            scope = f'{day}/us-east-1/{service}/aws4_request'
            to_sign = f'AWS4-HMAC-SHA256\n{stamp}\n{scope}\n' + hashlib.sha256(canonical.encode()).hexdigest()
            key = ('AWS4' + signing_secret).encode()
            for value in (day, 'us-east-1', service, 'aws4_request'):
                key = hmac.new(key, value.encode(), hashlib.sha256).digest()
            signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
            request_headers['Authorization'] = (
                f'AWS4-HMAC-SHA256 Credential={access_key}/{scope}, '
                f'SignedHeaders={signed_headers}, Signature={signature}')
            request = urllib.request.Request(f'http://{host}/', data=body, method=method,
                                             headers=request_headers)
            operation = 'Web console STS login' if console_login else 'S3 ListBuckets'
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    if rejected:
                        raise RuntimeError(f'{operation} unexpectedly accepted the wrong secret key')
                    expected = b'SessionToken' if console_login else b'ListAllMyBucketsResult'
                    if response.status != 200 or expected not in response.read():
                        raise RuntimeError(f'{operation} did not accept the wizard credentials')
            except urllib.error.HTTPError as error:
                if not rejected or error.code != 403:
                    raise
                print(f'{operation} correctly rejected an invalid secret key.', flush=True)
                return
            print(f'Authenticated {operation} succeeded with wizard AK/SK.', flush=True)

        run('preinst')
        run('postinst')
        config = root / 'var/rustfs.env'
        original_config = config.read_bytes()
        for key in ('wizard_api_port', 'wizard_web_port', 'wizard_access_key', 'wizard_secret_key'):
            env[key] = ''
        try:
            for attempt in range(3):
                run('start-stop-status', 'start')
                wait_http(f'http://127.0.0.1:{api_port}/health/ready')
                wait_http(f'http://127.0.0.1:{console_port}/rustfs/console/health')
                wait_http(f'http://127.0.0.1:{console_port}/rustfs/console/')
                verify_credentials()
                verify_credentials(rejected=True)
                verify_credentials(console_login=True)
                verify_credentials(console_login=True, rejected=True)
                settings = (root / 'target/ui/console-settings.js').read_text()
                if f'PORT = {console_port};' not in settings:
                    raise RuntimeError('DSM shortcut did not follow the Web console port')
                if access_key in settings or secret_key in settings:
                    raise RuntimeError('DSM shortcut exposed credentials')
                entry = json.loads((root / 'target/ui/config').read_text())['.url']['com.rustfs.console']
                if f':{console_port}/rustfs/console/' not in entry['url']:
                    raise RuntimeError('DSM entry did not point at the Web console port')
                if access_key in entry['url'] or secret_key in entry['url']:
                    raise RuntimeError('DSM entry exposed credentials')
                run('start-stop-status', 'prestop')
                run('start-stop-status', 'stop')
                if run('start-stop-status', 'status', check=False).returncode != 3:
                    raise RuntimeError('DSM stopped status must be 3')
                if attempt == 0:
                    # Blank upgrade settings must preserve existing deployment values.
                    run('preupgrade')
                    run('postupgrade')
                    if config.read_bytes() != original_config:
                        raise RuntimeError('Blank upgrade changed existing credentials or settings')
                elif attempt == 1:
                    # Exercise changing both ports and the login credentials on upgrade.
                    api_port, console_port = choose_ports()
                    access_key, secret_key = 'upgraded-access', "upgraded' secret-$key"
                    env.update(wizard_api_port=str(api_port), wizard_web_port=str(console_port),
                               wizard_access_key=access_key, wizard_secret_key=secret_key)
                    run('preupgrade')
                    run('postinst')  # DSM also runs install hooks during an upgrade.
                    run('postupgrade')
                    for key in ('wizard_api_port', 'wizard_web_port', 'wizard_access_key', 'wizard_secret_key'):
                        env[key] = ''
            print('PASS: custom ports and authenticated AK/SK work on install and upgrade; DSM shortcut follows the port.')
        except BaseException:
            run('start-stop-status', 'diagnose', check=False)
            raise
        finally:
            run('start-stop-status', 'stop', check=False)


if __name__ == '__main__':
    main()
