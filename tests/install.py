"""End-to-end tests for install.sh against a local release server."""
import functools
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import platform
import subprocess as sp
import sys
import tarfile
import tempfile
import threading

binary = str(Path(sys.argv[1]).resolve())
install_sh = str(Path(sys.argv[2]).resolve())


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


with tempfile.TemporaryDirectory(prefix='ish-install-') as tmp:
    root = Path(tmp) / 'server'
    root.mkdir()
    handler = functools.partial(Handler, directory=str(root))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_address[1]}'
    try:
        version = sp.check_output([binary, 'version'], text=True, timeout=10).strip().split()[-1]
        rel = root / 'releases' / f'v{version}'
        rel.mkdir(parents=True)
        name = f'ish-{version}-{target()}.tar.gz'
        archive = rel / name
        data = Path(binary).read_bytes()
        with tarfile.open(archive, 'w:gz') as tf:
            info = tarfile.TarInfo('ish')
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum = rel / (name + '.sha256')
        checksum.write_text(f'{digest}  {name}\n')
        api = root / 'api' / 'latest'
        api.parent.mkdir(parents=True)
        api.write_text(json.dumps({'tag_name': f'v{version}'}))

        def env_for(home, **extra):
            env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR', 'TMPDIR')
                   if key in os.environ}
            env.update(HOME=str(home),
                       XDG_CONFIG_HOME=str(home / 'xdg-config'),
                       XDG_DATA_HOME=str(home / 'xdg-data'),
                       XDG_CACHE_HOME=str(home / 'xdg-cache'),
                       XDG_RUNTIME_DIR=str(home / 'xdg-runtime'),
                       ISH_SOCKET=str(home / 'ish-test.sock'),
                       ISH_RELEASES_API=f'{base}/api/latest',
                       ISH_DOWNLOAD_BASE=f'{base}/releases')
            env.update(extra)
            return env

        def install(home, **extra):
            return sp.run(['/bin/sh', install_sh], cwd=home, env=env_for(home, **extra),
                          text=True, capture_output=True, timeout=60)

        # Latest resolved through the API, installed into ~/.local/bin.
        home = Path(tmp) / 'default'
        home.mkdir()
        proc = install(home)
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        installed = home / '.local' / 'bin' / 'ish'
        assert installed.exists() and installed.stat().st_mode & 0o111
        got = sp.check_output([str(installed), 'version'], text=True, timeout=10).strip()
        assert got == f'ish {version}', got
        assert f'installed ish {version} to {installed}' in proc.stdout, proc.stdout
        assert not list((home / '.local' / 'bin').glob('.ish-install.*'))

        # Pinned version and custom install directory.
        home = Path(tmp) / 'pinned'
        home.mkdir()
        custom = home / 'custom-bin'
        proc = install(home, ISH_INSTALL_DIR=str(custom), ISH_VERSION=f'v{version}')
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        installed = custom / 'ish'
        assert sp.check_output([str(installed), 'version'], text=True).strip() == f'ish {version}'

        # Existing binary is replaced.
        home = Path(tmp) / 'replace'
        home.mkdir()
        custom = home / 'bin'
        custom.mkdir()
        (custom / 'ish').write_text('old')
        (custom / 'ish').chmod(0o755)
        proc = install(home, ISH_INSTALL_DIR=str(custom), ISH_VERSION=version)
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        assert sp.check_output([str(custom / 'ish'), 'version'], text=True).strip() == f'ish {version}'

        # A symlink to a regular destination file is replaced as a file, not mislabeled as a directory.
        home = Path(tmp) / 'file-symlink-dest'
        home.mkdir()
        custom = home / 'bin'
        custom.mkdir()
        target_file = custom / 'target-file'
        target_file.write_text('old target')
        (custom / 'ish').symlink_to(target_file)
        proc = install(home, ISH_INSTALL_DIR=str(custom), ISH_VERSION=version)
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        assert not (custom / 'ish').is_symlink()
        assert sp.check_output([str(custom / 'ish'), 'version'], text=True).strip() == f'ish {version}'

        # A destination named ish that is a directory, including a symlink to one, is rejected intact.
        for name, symlink in (('directory-dest', False), ('symlink-dest', True)):
            home = Path(tmp) / name
            home.mkdir()
            custom = home / 'bin'
            custom.mkdir()
            target_dir = custom / 'real-ish-dir'
            target_dir.mkdir()
            marker = target_dir / 'keep'
            marker.write_text('preserve')
            if symlink:
                (custom / 'ish').symlink_to(target_dir, target_is_directory=True)
            else:
                (custom / 'ish').mkdir()
            proc = install(home, ISH_INSTALL_DIR=str(custom), ISH_VERSION=version)
            assert proc.returncode != 0 and 'destination is a directory' in proc.stderr, (proc.stdout, proc.stderr)
            assert marker.read_text() == 'preserve'
            assert not list(custom.glob('.ish-install.*'))

        # The Makefile install target also refuses a directory at bin/ish.
        make_home = Path(tmp) / 'make-install'
        destination = make_home / 'root'
        make_target = destination / 'prefix' / 'bin' / 'ish'
        make_target.mkdir(parents=True)
        marker = make_target / 'keep'
        marker.write_text('preserve')
        proc = sp.run(['make', '-o', 'ish', '-f', str(Path(install_sh).parent / 'Makefile'), 'install',
                       f'DESTDIR={destination}', 'PREFIX=/prefix'],
                      cwd=Path(install_sh).parent, env=env_for(make_home),
                      text=True, capture_output=True, timeout=60)
        assert proc.returncode != 0 and 'destination is a directory' in proc.stderr, (proc.stdout, proc.stderr)
        assert marker.read_text() == 'preserve'

        # A symlink archive entry is rejected before it can be probed as a candidate executable.
        home = Path(tmp) / 'symlink-archive'
        home.mkdir()
        with tarfile.open(archive, 'w:gz') as tf:
            info = tarfile.TarInfo('ish')
            info.type = tarfile.SYMTYPE
            info.linkname = 'missing-target'
            tf.addfile(info)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        checksum.write_text(f'{digest}  {name}\n')
        proc = install(home)
        assert proc.returncode != 0 and 'archive ish is not a regular file' in proc.stderr, (proc.stdout, proc.stderr)
        assert not (home / '.local' / 'bin' / 'ish').exists()
        assert not list((home / '.local' / 'bin').glob('.ish-install.*'))

        # Checksum mismatch fails without installing.
        with tarfile.open(archive, 'w:gz') as tf:
            data = Path(binary).read_bytes()
            info = tarfile.TarInfo('ish')
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        home = Path(tmp) / 'badsum'
        home.mkdir()
        checksum.write_text('0' * 64 + '  ' + name + '\n')
        crypto = None
        try:
            proc = install(home)
            assert proc.returncode != 0 and 'checksum mismatch' in proc.stderr, (proc.stdout, proc.stderr)
            assert not (home / '.local' / 'bin' / 'ish').exists()
            assert not list((home / '.local' / 'bin').glob('.ish-install.*'))
        finally:
            checksum.write_text(f'{digest}  {name}\n')

        # Invalid version and missing asset fail cleanly.
        home = Path(tmp) / 'invalid'
        home.mkdir()
        proc = install(home, ISH_VERSION='1.2')
        assert proc.returncode != 0 and 'invalid version' in proc.stderr, (proc.stdout, proc.stderr)
        proc = install(home, ISH_VERSION='98.76.54')
        assert proc.returncode != 0 and 'cannot download' in proc.stderr, (proc.stdout, proc.stderr)
        assert not (home / '.local' / 'bin' / 'ish').exists()

        # No downloader.
        home = Path(tmp) / 'nodl'
        home.mkdir()
        proc = sp.run(['/bin/sh', install_sh], cwd=home,
                      env=dict(env_for(home), PATH='/nonexistent'), text=True, capture_output=True)
        assert proc.returncode != 0 and 'curl or wget is required' in proc.stderr, (proc.stdout, proc.stderr)
    finally:
        server.shutdown()
        server.server_close()

print('installer latest, pinned, replace, checksum and failure paths passed')
