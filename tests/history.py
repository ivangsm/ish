"""Cross-feature regressions. Use only synthetic history, configs and sockets."""
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
import tempfile
import time

binary = str(Path(sys.argv[1]).resolve())


def run(*args, ok=True, extra=None):
    proc = sp.run([binary, *args], env=dict(env, **(extra or {})), cwd=work,
                  capture_output=True, text=True, timeout=8)
    assert (proc.returncode == 0) == ok, (args, proc)
    return proc.stdout


def rpc(line):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(2)
        client.connect(str(sock))
        client.sendall((line + '\n').encode())
        return client.makefile().readline().rstrip('\n')


def shell(script):
    proc = sp.run(['/bin/zsh', '-dfc', 'bindkey -e; eval "$("$BIN" init zsh)"\n' + script],
                  env=env, cwd=work, capture_output=True, text=True, timeout=8)
    assert proc.returncode == 0, proc
    assert 'parse error' not in proc.stderr, proc
    return proc.stdout


with tempfile.TemporaryDirectory(dir='/tmp', prefix='ish-history-') as tmp:
    home = Path(tmp).resolve()
    work, secret, other = (home / name for name in ('work', "private ' repo", 'work-two'))
    sub = work / 'sub'
    for d in [work / '.git', sub, secret / 'inside', other]:
        d.mkdir(parents=True)
    link = home / 'alias'
    link.symlink_to(secret, target_is_directory=True)
    events = home / 'events'
    cfg = home / 'config'
    sock = home / 'socket'
    env = dict(HOME=str(home), PWD=str(work), BIN=binary, PATH=os.environ['PATH'],
               ISH_SOCKET=str(sock), ISH_CONFIG=str(cfg), ISH_EVENTS=str(events),
               ISH_HISTFILE=str(home / 'hist'), TERM='xterm-256color', ZDOTDIR=str(home),
               SECRET=str(secret), ALIAS_DIR=str(link), LANG='en_US.UTF-8')
    (home / 'hist').write_text('echo imported-from-unknown-dir\n')
    cfg.write_text(f'[suggest]\nexclude_dirs=["{secret}"]\ncolor=243\n[prompt]\nenabled=false\n')
    events.write_text(f'1\t\techo past-secret\t{secret}\n2\t\tgit diff\t{sub}\n'
                      f'3\t\tgit status\t{work}\n4\tgit diff\techo other\t{other}\n'
                      f'5\t\tgit diff\t{sub}\n6\t\t private\t{sub}\n'
                      f'7\t\tline\\nnext\\tword\t{sub}\n8\t\techo bad\x1b[1m\t{sub}\n')
    with events.open('a') as stream:
        stream.write(f'9\t\techo malformed\t{sub}\textra\n')
    original = events.read_bytes()
    alternate = home / secret.name.upper()
    protected = [secret, secret / 'inside', link]
    if alternate.exists() and alternate.samefile(secret):
        protected.append(alternate / 'inside')
        run('dirs', '--pin', str(alternate), ok=False)
        assert 'removed=1 ' in run('history', 'forget', '--cwd', str(alternate))
    else:
        alternate.mkdir()
        assert 'removed=0 ' in run('history', 'forget', '--cwd', str(alternate))
    for path in protected:
        run('record', '', 'echo new-secret', str(path))
        assert not run('history', 'search', '--cwd', str(path), '--global')
        run('suggest', 'git ', '--cwd', str(path), ok=False)
    assert events.read_bytes() == original
    run('suggest', 'echo past', ok=False)
    run('suggest', 'echo imported', ok=False)
    assert run('history', 'search').splitlines() == ['line\\nnext\\tword', 'git diff', 'git status']
    assert run('history', 'search', 'GIT', '--limit', '1') == 'git diff\n'
    assert run('history', 'search', '--global', 'echo') == 'echo other\n'
    assert run('history', 'search', '--global', '--fzf', 'line') == 'line\\nnext\\tword\tline\\nnext\\tword\n'
    assert not run('history', 'search', '--global', extra={'ISH_SESSION_PRIVATE': '1'})
    for args in [('forget',), ('forget', '--cwd', ''), ('forget', '--cwd', 'work', '--apply'),
                 ('forget', '--cwd', str(work), '--aply'), ('search', '--limit', '0')]:
        run('history', *args, ok=False)
    assert events.read_bytes() == original
    special = run('init', 'zsh', extra={'ISH_SOCKET': str(home / "__FZF_KEY__/'test")})
    sp.run(['/bin/zsh', '-nf'], input=special, text=True, check=True, timeout=5, env=env)
    server = sp.Popen([binary, 'daemon'], cwd=work, env=env)
    try:
        for _ in range(250):
            if sock.exists():
                break
            time.sleep(.01)
        assert 'protocol=2' in rpc('INFO')
        assert 'compatible\ttrue' in run('doctor')
        assert 'executable\t' in run('doctor')
        assert 'key_conflicts\t^R=custom' in run('doctor', extra={'ISH_KEY_CONFLICTS': '^R=custom'})
        assert rpc(f'R\t\techo new-secret\t{link}') == 'OK'
        assert rpc(f'S\t1\tgit \t\t{secret}') == 'S\t1\t'
        assert rpc(f'Z\t1\tgit \t\t{work}\t0').split('\t')[2] == 'git diff'
        assert rpc(f'Z\t2\tgit \t\t{work}\t1').split('\t')[2] == 'git status'
        assert events.read_bytes() == original
        result = shell('''
cd "$ALIAS_DIR" || exit 1
_ish_history_guard 'echo hidden' && exit 2
[[ $ISH_SESSION_PRIVATE == 1 ]] || exit 3
cd "$OLDPWD" || exit 4
_ish_history_guard 'echo visible' || exit 5
[[ -z $ISH_SESSION_PRIVATE ]] || exit 6
ish-private on >/dev/null
[[ -z $("$BIN" history search --global) ]] || exit 7
ish-private off >/dev/null
print -r -- "$_ISH_COLOR"
''')
        assert result.strip() == '243', result
        run('dirs', '--pin', str(sub))
        run('dirs', '--visit', str(sub))
        run('dirs', '--cwd', str(home))
        assert str(secret) not in (home / '.cache/ish/dirs.index').read_text()
        preview = run('history', 'forget', '--cwd', str(work))
        assert 'removed=7 sanitized=1' in preview, preview
        assert 'git diff' not in preview and events.read_bytes() == original
        assert str(sub) in run('dirs', '--pins')
        applied = run('history', 'forget', '--cwd', str(work), '--apply')
        assert 'preview=false' in applied and 'directories=0' not in applied, applied
        assert str(sub) not in run('dirs', '--pins')
        assert 'git diff' not in events.read_text() and 'echo other' in events.read_text()
        assert 'past-secret' in events.read_text() and 'malformed' not in events.read_text()
        assert rpc(f'S\t1\tgit \t\t{work}') == 'S\t1\t'
        assert not (home / '.cache/ish/dirs.index').exists()
        assert run('history', 'search', '--global') == 'echo other\n'
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=5)

    # A busy daemon must confirm the reload even when it exceeds the ping timeout.
    for index, reply in enumerate([b'OK\n', b'ERR\n']):
        address = str(home / f'busy{index}')
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(address)
            listener.listen(1)
            listener.settimeout(3)
            proc = sp.Popen([binary, 'history', 'forget', '--cwd', str(work), '--apply'],
                            cwd=work, env=dict(env, ISH_SOCKET=address), stdout=sp.PIPE, stderr=sp.PIPE)
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(3)
                assert conn.makefile().readline() == 'RELOAD\n'
                time.sleep(.2)
                conn.sendall(reply)
            out, err = proc.communicate(timeout=3)
            assert (proc.returncode == 0) == (index == 0), (out, err)

    pins = home / 'events.dirs.pins'
    for bad in [b'broken', b'\xff']:
        raw = f'{sub}\t1\t10\n'.encode() + bad + b'\n'
        pins.write_bytes(raw)
        run('dirs', '--pin', str(work), ok=False)
        run('history', 'forget', '--cwd', str(work), '--apply', ok=False, extra={'ISH_SOCKET': str(home / 'offline')})
        assert pins.read_bytes() == raw

print('project exclusions, history search, cycling, diagnostics and scoped cleanup passed')
