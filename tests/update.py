"""End-to-end tests for `ish update` against a local release server."""
import functools
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile
import threading

binary = str(Path(sys.argv[1]).resolve())


def target():
    if sys.platform == 'darwin':
        return 'Darwin-arm64'
    if sys.platform.startswith('linux'):
        machine = {'x86_64': 'x86_64', 'amd64': 'x86_64',
                   'aarch64': 'aarch64', 'arm64': 'aarch64'}[platform.machine()]
        musl = any(any(Path(d).glob('ld-musl-*')) for d in ('/lib', '/usr/lib'))
        return f'Linux-{machine}' + ('-musl' if musl else '')
    raise AssertionError(f'unsupported test platform: {sys.platform}')


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_head(self):
        self.server.requests.append(self.path)
        return super().send_head()


def start_server(root):
    handler = functools.partial(Handler, directory=str(root))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    server.requests = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f'http://127.0.0.1:{server.server_address[1]}'


def fixture(root, version, script):
    rel = root / 'releases' / f'v{version}'
    rel.mkdir(parents=True, exist_ok=True)
    name = f'ish-{version}-{target()}.tar.gz'
    archive = rel / name
    data = script.encode()
    with tarfile.open(archive, 'w:gz') as tf:
        info = tarfile.TarInfo('ish')
        info.size = len(data)
        info.mode = 0o755
        tf.addfile(info, io.BytesIO(data))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (rel / (name + '.sha256')).write_text(f'{digest}  {name}\n')
    return archive


def set_latest(root, version):
    path = root / 'api' / 'latest'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'tag_name': f'v{version}'}))


def binary_version(path):
    return sp.check_output([str(path), 'version'], text=True, timeout=10).strip().split()[-1]


def bump_patch(version):
    major, minor, patch = (int(x) for x in version.split('.'))
    return f'{major}.{minor}.{patch + 1}', f'{major}.{minor + 1}.0'


def copy_binary(home):
    bin_dir = home / 'bin'
    bin_dir.mkdir()
    dest = bin_dir / 'ish'
    shutil.copy2(binary, dest)
    dest.chmod(0o755)
    return dest


def run(bin_path, *args, env, expect=0):
    proc = sp.run([str(bin_path), *args], cwd=bin_path.parent, env=env,
                  text=True, capture_output=True, timeout=30)
    if expect is not None:
        assert proc.returncode == expect, (args, proc.returncode, proc.stdout, proc.stderr)
    return proc


def make_env(home, server_url):
    env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR', 'TMPDIR')
           if key in os.environ}
    env.update(HOME=str(home),
               XDG_CONFIG_HOME=str(home / 'xdg-config'),
               XDG_DATA_HOME=str(home / 'xdg-data'),
               XDG_CACHE_HOME=str(home / 'xdg-cache'),
               XDG_RUNTIME_DIR=str(home / 'xdg-runtime'),
               ISH_SOCKET=str(home / 'ish-test.sock'),
               ISH_RELEASES_API=f'{server_url}/api/latest',
               ISH_DOWNLOAD_BASE=f'{server_url}/releases')
    return env


with tempfile.TemporaryDirectory(prefix='ish-update-') as tmp:
    root = Path(tmp) / 'server'
    root.mkdir()
    server, base = start_server(root)
    try:
        current = binary_version(binary)
        newer, alternate = bump_patch(current)

        # Up-to-date behavior does not replace the binary.
        set_latest(root, current)
        home = Path(tmp) / 'uptodate'
        home.mkdir()
        inst = copy_binary(home)
        before = inst.read_bytes()
        env = make_env(home, base)
        out = run(inst, 'update', '--check', env=env).stdout
        assert f'up to date: {current}' in out, out
        out = run(inst, 'update', env=env).stdout
        assert f'up to date: {current}' in out, out
        assert inst.read_bytes() == before

        # Newer release: checksum, extraction, version check, atomic replacement.
        fixture(root, newer, f'#!/bin/sh\nprintf "ish {newer}\\n"\n')
        set_latest(root, newer)
        home = Path(tmp) / 'update'
        home.mkdir()
        inst = copy_binary(home)
        before = inst.read_bytes()
        env = make_env(home, base)
        out = run(inst, 'update', '--check', env=env).stdout
        assert f'update available: {current} -> {newer}' in out, out
        assert inst.read_bytes() == before
        out = run(inst, 'update', env=env).stdout
        assert f'updated {current} -> {newer}' in out, out
        assert binary_version(inst) == newer
        assert inst.read_bytes() != before
        assert inst.stat().st_mode & 0o111
        assert not list(inst.parent.glob('.ish-update-*'))
        assert any(f'/releases/v{newer}/ish-{newer}-{target()}.tar.gz' in p for p in server.requests)

        # Explicit --version ignores latest and installs that version.
        fixture(root, alternate, f'#!/bin/sh\nprintf "ish {alternate}\\n"\n')
        home = Path(tmp) / 'explicit'
        home.mkdir()
        inst = copy_binary(home)
        env = make_env(home, base)
        out = run(inst, 'update', '--version', alternate, env=env).stdout
        assert f'updated {current} -> {alternate}' in out, out
        assert binary_version(inst) == alternate

        # Force reinstalls the current version even when not newer.
        rel = root / 'releases' / f'v{current}'
        rel.mkdir(parents=True, exist_ok=True)
        name = f'ish-{current}-{target()}.tar.gz'
        archive = rel / name
        with tarfile.open(archive, 'w:gz') as tf:
            data = Path(binary).read_bytes()
            info = tarfile.TarInfo('ish')
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        (rel / (name + '.sha256')).write_text(f'{hashlib.sha256(archive.read_bytes()).hexdigest()}  {name}\n')
        set_latest(root, current)
        home = Path(tmp) / 'force'
        home.mkdir()
        inst = copy_binary(home)
        before = inst.read_bytes()
        env = make_env(home, base)
        out = run(inst, 'update', '--force', env=env).stdout
        assert f'reinstalled {current}' in out, out
        assert binary_version(inst) == current
        assert inst.read_bytes() == before
        out = run(inst, 'update', '--rollback', env=env).stdout
        assert f'rolled back to {current}' in out, out
        assert binary_version(inst) == current

        # Checksum mismatch refuses to replace the binary.
        broken = f'{int(current.split(".")[0])}.{int(current.split(".")[1])}.{int(current.split(".")[2]) + 2}'
        archive = fixture(root, broken, f'#!/bin/sh\nprintf "ish {broken}\\n"\n')
        (archive.parent / (archive.name + '.sha256')).write_text('0' * 64 + '  ' + archive.name + '\n')
        set_latest(root, broken)
        home = Path(tmp) / 'checksum'
        home.mkdir()
        inst = copy_binary(home)
        before = inst.read_bytes()
        env = make_env(home, base)
        proc = run(inst, 'update', env=env, expect=None)
        assert proc.returncode != 0 and 'checksum' in proc.stderr, (proc.stdout, proc.stderr)
        assert inst.read_bytes() == before
        assert not list(inst.parent.glob('.ish-update-*'))

        # Missing asset fails cleanly.
        set_latest(root, '99.99.99')
        home = Path(tmp) / 'missing'
        home.mkdir()
        inst = copy_binary(home)
        before = inst.read_bytes()
        env = make_env(home, base)
        proc = run(inst, 'update', env=env, expect=None)
        assert proc.returncode != 0 and 'cannot download' in proc.stderr, (proc.stdout, proc.stderr)
        assert inst.read_bytes() == before
        assert not list(inst.parent.glob('.ish-update-*'))

        # Empty/repeated flags fail before issuing a request; --rollback is standalone.
        home = Path(tmp) / 'badflags'
        home.mkdir()
        inst = copy_binary(home)
        env = make_env(home, base)
        before_requests = len(server.requests)
        before = inst.read_bytes()
        for bad_args in (('update', '--version', ''), ('update', '--version=',),
                         ('update', '--version', current, '--version', newer),
                         ('update', '--version=' + current, '--version', newer),
                         ('update', '--rollback', '--force')):
            proc = run(inst, *bad_args, env=env, expect=None)
            assert proc.returncode != 0, (bad_args, proc.stdout, proc.stderr)
        assert len(server.requests) == before_requests
        assert inst.read_bytes() == before
        proc = run(inst, 'update', '--rollback', env=env, expect=None)
        assert proc.returncode != 0 and 'rollback metadata is missing' in proc.stderr, (proc.stdout, proc.stderr)

        # Nested tag_name is not treated as the root release tag.
        (root / 'api' / 'latest').write_text(json.dumps({'metadata': {'tag_name': f'v{newer}'}}))
        home = Path(tmp) / 'nestedtag'
        home.mkdir()
        inst = copy_binary(home)
        proc = run(inst, 'update', env=make_env(home, base), expect=None)
        assert proc.returncode != 0 and 'cannot parse latest release' in proc.stderr, (proc.stdout, proc.stderr)

        # A failed update leaves an existing verified rollback pair intact.
        home = Path(tmp) / 'preservebackup'
        home.mkdir()
        inst = copy_binary(home)
        env = make_env(home, base)
        rel = root / 'releases' / f'v{current}'
        rel.mkdir(parents=True, exist_ok=True)
        name = f'ish-{current}-{target()}.tar.gz'
        archive = rel / name
        with tarfile.open(archive, 'w:gz') as tf:
            data = Path(binary).read_bytes()
            info = tarfile.TarInfo('ish')
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        (rel / (name + '.sha256')).write_text(f'{hashlib.sha256(archive.read_bytes()).hexdigest()}  {name}\n')
        set_latest(root, current)
        inst.chmod(0o750)
        run(inst, 'update', '--force', env=env)
        assert inst.stat().st_mode & 0o777 == 0o750
        backup_before = (inst.parent / (inst.parent / '.ish.previous.meta').read_text().splitlines()[1]).read_bytes()
        set_latest(root, '88.88.88')
        proc = run(inst, 'update', env=env, expect=None)
        assert proc.returncode != 0
        assert (inst.parent / (inst.parent / '.ish.previous.meta').read_text().splitlines()[1]).read_bytes() == backup_before
        proc = run(inst, 'update', '--rollback', env=env)
        assert proc.returncode == 0 and binary_version(inst) == current

        assert inst.stat().st_mode & 0o777 == 0o750

        # Corrupt rollback data is refused without touching the installed binary.
        home = Path(tmp) / 'corruptbackup'
        home.mkdir()
        inst = copy_binary(home)
        env = make_env(home, base)
        rel = root / 'releases' / f'v{current}'
        rel.mkdir(parents=True, exist_ok=True)
        name = f'ish-{current}-{target()}.tar.gz'
        archive = rel / name
        with tarfile.open(archive, 'w:gz') as tf:
            data = Path(binary).read_bytes()
            info = tarfile.TarInfo('ish')
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        (rel / (name + '.sha256')).write_text(f'{hashlib.sha256(archive.read_bytes()).hexdigest()}  {name}\n')
        set_latest(root, current)
        run(inst, 'update', '--force', env=env)
        before = inst.read_bytes()
        (inst.parent / (inst.parent / '.ish.previous.meta').read_text().splitlines()[1]).write_bytes(b'corrupt')
        proc = run(inst, 'update', '--rollback', env=env, expect=None)
        assert proc.returncode != 0 and 'integrity check failed' in proc.stderr
        assert inst.read_bytes() == before

        # Invalid version and unknown options fail without changes.
        home = Path(tmp) / 'invalid'
        home.mkdir()
        inst = copy_binary(home)
        before = inst.read_bytes()
        env = make_env(home, base)
        proc = run(inst, 'update', '--version', 'nope', env=env, expect=None)
        assert proc.returncode != 0 and 'invalid version' in proc.stderr, (proc.stdout, proc.stderr)
        assert inst.read_bytes() == before
        proc = run(inst, 'update', '--bogus', env=env, expect=None)
        assert proc.returncode == 2 and 'usage' in (proc.stdout + proc.stderr), (proc.stdout, proc.stderr)

        # No downloader.
        home = Path(tmp) / 'nodl'
        home.mkdir()
        inst = copy_binary(home)
        before = inst.read_bytes()
        env = make_env(home, base)
        env['PATH'] = '/nonexistent'
        proc = run(inst, 'update', env=env, expect=None)
        assert proc.returncode != 0 and 'curl or wget is required' in proc.stderr, (proc.stdout, proc.stderr)
        assert inst.read_bytes() == before
    finally:
        server.shutdown()
        server.server_close()

print('update check, download, checksum, atomic replace and failure paths passed')
