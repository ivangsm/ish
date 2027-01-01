#!/bin/zsh
# Run against a freshly built executable: tests/plugins.zsh /path/to/ish
set -eu
binary=${1:?supply path to ish executable}
python3 - "$binary" <<'PY'
import os, pathlib, shutil, subprocess, sys, tempfile
binary = os.path.abspath(sys.argv[1])
with tempfile.TemporaryDirectory() as temp:
    base = pathlib.Path(temp)
    os.chdir(base)
    env = dict(os.environ, HOME=temp, ISH_PLUGINS_CONFIG=str(base/'manifest.toml'),
               ISH_PLUGINS_LOCK=str(base/'plugins.lock'), ISH_PLUGINS_DIR=str(base/'plugins'))
    def run(*args, ok=True):
        p = subprocess.run(args, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if ok and p.returncode:
            raise AssertionError((args, p.returncode, p.stdout, p.stderr))
        if not ok and not p.returncode:
            raise AssertionError((args, p.stdout, p.stderr))
        return p
    def ish(*args, **kw): return run(binary, 'plugin', *args, **kw)
    def git(repo, *args): return run('git', '-C', str(repo), *args)
    def commit(repo, value):
        (repo/'plugin.zsh').write_text('echo '+value+'\n')
        git(repo, 'add', 'plugin.zsh')
        git(repo, 'commit', '-qm', value)
        return git(repo, 'rev-parse', 'HEAD').stdout.strip()
    repos = [base/'repo1', base/'repo2']
    for i, repo in enumerate(repos):
        run('git', 'init', '-q', str(repo))
        git(repo, 'config', 'user.email', 'test@example.invalid')
        git(repo, 'config', 'user.name', 'Test')
        (repo/'custom.zsh').write_text('# custom entry\n')
        git(repo, 'add', 'custom.zsh')
        commit(repo, 'v1')
        ish('add', str(repo.relative_to(base)) if i == 0 else str(repo), '--name', 'p'+str(i), '--source', 'plugin.zsh')
    v1 = git(repos[0], 'rev-parse', 'HEAD').stdout.strip()
    ish('install')
    lock = base/'plugins.lock'
    original = lock.read_bytes()
    assert v1 in ish('status').stdout
    load1 = ish('load').stdout
    first_source = pathlib.Path(load1.splitlines()[0].split("'", 2)[1])
    assert 'echo v1' in first_source.read_text()
    shutil.rmtree(first_source.parent)
    ish('install')
    assert ish('load').stdout == load1 and 'echo v1' in first_source.read_text()
    v2 = commit(repos[0], 'v2')
    ish('install')
    assert v1 in ish('status').stdout and v2 not in ish('status').stdout
    # A later plugin failing must not activate the earlier prepared revision.
    repos[1].rename(base/'unavailable')
    ish('update', ok=False)
    assert lock.read_bytes() == original
    assert ish('load').stdout == load1
    (base/'unavailable').rename(repos[1])
    ish('update')
    assert v2 in ish('status').stdout
    assert ish('load').stdout != load1
    previous = pathlib.Path(str(lock) + '.previous')
    assert previous.read_bytes() == original
    ish('install')
    ish('update')
    assert previous.read_bytes() == original
    ish('rollback')
    assert v1 in ish('status').stdout
    assert ish('load').stdout == load1
    # Missing manifest and malformed entries cannot replace an approved lock.
    manifest = base/'manifest.toml'
    saved = manifest.read_bytes()
    manifest.unlink()
    after_rollback = lock.read_bytes()
    ish('install', ok=False)
    assert lock.read_bytes() == after_rollback
    manifest.write_text('plugin = 1\n')
    ish('update', ok=False)
    assert lock.read_bytes() == after_rollback
    manifest.write_bytes(saved)
    # A pinned entry point must survive removal of the explicit selection.
    manifest.write_bytes(saved.replace(b'plugin.zsh', b'custom.zsh', 1))
    ish('update')
    fixed = ish('load').stdout
    assert 'custom.zsh' in fixed
    manifest.write_bytes(saved.replace(b'source = "plugin.zsh"', b'', 1))
    ish('install')
    assert ish('load').stdout == fixed
    manifest.write_bytes(saved)
    ish('update')
    # An untracked file cannot be selected, including by a legacy lock without URL.
    source = pathlib.Path(ish('load').stdout.splitlines()[0].split("'", 2)[1])
    extra = source.parent/'untracked.zsh'
    extra.write_text('echo untracked\n')
    good_lock = lock.read_text()
    for legacy in (False, True):
        bad_lock = good_lock.replace('source = "plugin.zsh"', 'source = "untracked.zsh"', 1)
        if legacy:
            bad_lock = '\n'.join(line for line in bad_lock.split('\n') if not line.startswith('url = '))
        lock.write_text(bad_lock)
        ish('status', ok=False)
        assert not ish('load', ok=False).stdout.strip()
    lock.write_text(good_lock)
    extra.unlink()
    # Zsh can prefer an adjacent compiled file even when it is untracked.
    zwc = pathlib.Path(str(source) + '.zwc')
    zwc.write_bytes(b'unverified')
    ish('status', ok=False)
    assert not ish('load', ok=False).stdout.strip()
    before = lock.read_bytes()
    ish('install', ok=False)
    assert lock.read_bytes() == before
    zwc.unlink()
    # An externally modified checkout must be detected by status and load.
    source.write_text('echo tampered\n')
    status = ish('status', ok=False)
    assert "verification failed" in status.stdout
    load = subprocess.run([binary, 'plugin', 'load'], env=env, text=True, capture_output=True)
    assert not load.stdout.strip(), load.stdout
    print('plugin installation, failed update, rollback and status passed')
PY
