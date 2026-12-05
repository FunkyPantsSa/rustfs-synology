#!/usr/bin/env python3
"""Run the actual packaged Linux executable on a matching native CI runner."""
import argparse
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tarfile
import tempfile
import time
import urllib.error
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
            for name in ('postinst', 'start-stop-status'):
                copy_member(spk, f'scripts/{name}', root / 'scripts' / name)
            payload = spk.extractfile('package.tgz')
            with tarfile.open(fileobj=payload, mode='r:gz') as package:
                copy_member(package, 'bin/rustfs', root / 'target/bin/rustfs')
        # Hold both sockets until selected, so the two ports cannot be equal.
        listeners = [socket.socket(), socket.socket()]
        try:
            for listener in listeners:
                listener.bind(('127.0.0.1', 0))
            api_port, console_port = [listener.getsockname()[1] for listener in listeners]
        finally:
            for listener in listeners:
                listener.close()
        env = {key: value for key, value in os.environ.items() if not key.startswith('RUSTFS_')}
        env.update(SYNOPKG_PKGDEST=str(root / 'target'), SYNOPKG_PKGVAR=str(root / 'var'))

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

        run('postinst')
        config = root / 'var/rustfs.env'
        with config.open('a') as output:
            output.write(f'\nRUSTFS_ADDRESS=127.0.0.1:{api_port}\n'
                         f'RUSTFS_CONSOLE_ADDRESS=127.0.0.1:{console_port}\n')
        original_config = config.read_bytes()
        try:
            for attempt in range(2):
                run('start-stop-status', 'start')
                wait_http(f'http://127.0.0.1:{api_port}/health/ready')
                wait_http(f'http://127.0.0.1:{console_port}/rustfs/console/health')
                run('start-stop-status', 'prestop')
                run('start-stop-status', 'stop')
                if run('start-stop-status', 'status', check=False).returncode != 3:
                    raise RuntimeError('DSM stopped status must be 3')
                run('postinst')
                if config.read_bytes() != original_config:
                    raise RuntimeError('Installation changed existing credentials or settings')
            print('PASS: packaged binary starts, both endpoints respond, and restart preserves configuration.')
        except BaseException:
            run('start-stop-status', 'diagnose', check=False)
            raise
        finally:
            run('start-stop-status', 'stop', check=False)


if __name__ == '__main__':
    main()
