#!/usr/bin/env python3
"""Run the actual packaged Linux executable on a matching native CI runner."""
import argparse
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import ssl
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
            for name in ('deploy-config', 'package-lock', 'sync-console-link', 'migrate-data',
                         'preinst', 'postinst', 'preupgrade', 'postupgrade', 'start-stop-status'):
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
        original_data = root / 'old-data'
        migrated_data = root / 'new-data'
        original_data.mkdir()
        migrated_data.mkdir()
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(('RUSTFS_', 'wizard_', 'SYNOPKG_'))}
        # Cover printable AK punctuation and whitespace in a real SigV4 request.
        access_key = "smoke key,\"quote'-$HOME"
        secret_key = "smoke' secret-$key"
        env.update(SYNOPKG_PKGDEST=str(root / 'target'), SYNOPKG_PKGVAR=str(root / 'var'),
                   wizard_api_port=str(api_port), wizard_web_port=str(console_port),
                   wizard_access_key=access_key, wizard_secret_key=secret_key,
                   wizard_data_dir=str(original_data), SYNOPKG_PKG_STATUS='INSTALL')
        protocol = 'http'
        tls_context = None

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
                    with urllib.request.urlopen(url, timeout=2, context=tls_context) as response:
                        if response.status == 200:
                            print(f'HTTP 200: {url}', flush=True)
                            return
                except (urllib.error.URLError, TimeoutError, OSError) as error:
                    last_error = error
                time.sleep(1)
            raise RuntimeError(f'Endpoint did not become ready: {url}: {last_error}')

        def signed_request(method, path, body=None, *, console_login=False, rejected=False):
            signing_secret = secret_key + '-wrong' if rejected else secret_key
            host = f'127.0.0.1:{console_port if console_login else api_port}'
            service = 'sts' if console_login else 's3'
            now = datetime.now(timezone.utc)
            stamp, day = now.strftime('%Y%m%dT%H%M%SZ'), now.strftime('%Y%m%d')
            payload_hash = hashlib.sha256(body or b'').hexdigest()
            request_headers = {'host': host, 'x-amz-content-sha256': payload_hash, 'x-amz-date': stamp}
            if console_login:
                request_headers['content-type'] = 'application/x-www-form-urlencoded'
            signed_headers = ';'.join(sorted(request_headers))
            headers = ''.join(f'{name}:{request_headers[name]}\n' for name in sorted(request_headers))
            canonical = f'{method}\n{path}\n\n{headers}\n{signed_headers}\n{payload_hash}'
            scope = f'{day}/us-east-1/{service}/aws4_request'
            to_sign = f'AWS4-HMAC-SHA256\n{stamp}\n{scope}\n' + hashlib.sha256(canonical.encode()).hexdigest()
            key = ('AWS4' + signing_secret).encode()
            for value in (day, 'us-east-1', service, 'aws4_request'):
                key = hmac.new(key, value.encode(), hashlib.sha256).digest()
            signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
            request_headers['Authorization'] = (
                f'AWS4-HMAC-SHA256 Credential={access_key}/{scope}, '
                f'SignedHeaders={signed_headers}, Signature={signature}')
            request = urllib.request.Request(f'{protocol}://{host}{path}', data=body, method=method,
                                             headers=request_headers)
            return urllib.request.urlopen(request, timeout=10, context=tls_context)

        def verify_credentials(*, console_login=False, rejected=False):
            # The Web console signs STS AssumeRole on its own port to sign in.
            body = urllib.parse.urlencode({
                'Action': 'AssumeRole', 'Version': '2011-06-15',
                'RoleArn': 'arn:aws:iam::*:role/Admin', 'RoleSessionName': 'console',
                'DurationSeconds': '43200',
            }).encode() if console_login else None
            operation = 'Web console STS login' if console_login else 'S3 ListBuckets'
            try:
                with signed_request('POST' if console_login else 'GET', '/', body,
                                    console_login=console_login, rejected=rejected) as response:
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
        install_options = ('wizard_api_port', 'wizard_web_port', 'wizard_access_key',
                           'wizard_secret_key', 'wizard_data_dir', 'wizard_migrate_from')
        for key in install_options:
            env.pop(key, None)
        env.pop('SYNOPKG_PKG_STATUS')
        bucket = '/migration-check'
        object_path = f'{bucket}/old-object'
        object_bytes = b'RustFS object to preserve through upgrade and migration'
        try:
            for attempt in range(3):
                run('start-stop-status', 'start')
                wait_http(f'{protocol}://127.0.0.1:{api_port}/health/ready')
                wait_http(f'{protocol}://127.0.0.1:{console_port}/rustfs/console/health')
                wait_http(f'{protocol}://127.0.0.1:{console_port}/rustfs/console/')
                verify_credentials()
                verify_credentials(rejected=True)
                verify_credentials(console_login=True)
                verify_credentials(console_login=True, rejected=True)
                if attempt == 0:
                    with signed_request('PUT', bucket, b''):
                        pass
                    with signed_request('PUT', object_path, object_bytes):
                        pass
                with signed_request('GET', object_path) as response:
                    if response.read() != object_bytes:
                        raise RuntimeError('Existing S3 object bytes changed')
                settings = (root / 'target/ui/console-settings.js').read_text()
                if f'PORT = {console_port};' not in settings:
                    raise RuntimeError('DSM shortcut did not follow the Web console port')
                if access_key in settings or secret_key in settings:
                    raise RuntimeError('DSM shortcut exposed credentials')
                entry = json.loads((root / 'target/ui/config').read_text())['.url']['com.rustfs.console']
                if not entry['url'].startswith(f'{protocol}://') or not entry['url'].endswith(
                        f':{console_port}/rustfs/console/'):
                    raise RuntimeError('DSM entry did not point at the Web console port')
                if access_key in entry['url'] or secret_key in entry['url']:
                    raise RuntimeError('DSM entry exposed credentials')
                run('start-stop-status', 'prestop')
                run('start-stop-status', 'stop')
                if run('start-stop-status', 'status', check=False).returncode != 3:
                    raise RuntimeError('DSM stopped status must be 3')
                if attempt == 0:
                    env['SYNOPKG_PKG_STATUS'] = 'UPGRADE'
                    for hook in ('preupgrade', 'preinst', 'postinst', 'postupgrade'):
                        run(hook)
                    env.pop('SYNOPKG_PKG_STATUS')
                    if config.read_bytes() != original_config:
                        raise RuntimeError('DSM upgrade changed existing credentials or settings')
                elif attempt == 1:
                    # Simulate a new install with the data from the stopped old package.
                    env.update(SYNOPKG_PKG_STATUS='INSTALL', SYNOPKG_PKGVAR=str(root / 'new-var'),
                               wizard_data_dir=str(migrated_data), wizard_migrate_from=str(original_data))
                    run('preinst')
                    run('postinst')
                    env.pop('SYNOPKG_PKG_STATUS')
                    for key in install_options:
                        env.pop(key, None)
                    config = root / 'new-var/rustfs.env'
                    for data in (original_data, migrated_data):
                        if not (data / '.rustfs.sys/format.json').is_file():
                            raise RuntimeError('Migration did not preserve the source and the copied disk metadata')
                    # Follow the README to change settings and enable TLS after installation.
                    api_port, console_port = choose_ports()
                    access_key, secret_key = 'updated-access', "updated' secret-$key"
                    cert_dir = root / 'new-var/certs'
                    cert_dir.mkdir(mode=0o700)
                    cert = cert_dir / 'rustfs_cert.pem'
                    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                                    '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1',
                                    '-out', str(cert), '-keyout', str(cert_dir / 'rustfs_key.pem')],
                                   check=True, capture_output=True)
                    with config.open('a') as settings:
                        settings.write(f'\nRUSTFS_ADDRESS=:{api_port}\nRUSTFS_CONSOLE_ADDRESS=:{console_port}\n'
                                       f'RUSTFS_ACCESS_KEY={shlex.quote(access_key)}\n'
                                       f'RUSTFS_SECRET_KEY={shlex.quote(secret_key)}\n'
                                       f'RUSTFS_TLS_PATH={shlex.quote(str(cert_dir))}\n'
                                       'RUSTFS_DSM_CONSOLE_HOST=127.0.0.1\n')
                    tls_context = ssl.create_default_context(cafile=str(cert))
                    protocol = 'https'
            print('PASS: an S3 object survived both DSM upgrade and a fresh install with data migration over HTTPS.')
        except BaseException:
            run('start-stop-status', 'diagnose', check=False)
            raise
        finally:
            run('start-stop-status', 'stop', check=False)


if __name__ == '__main__':
    main()
