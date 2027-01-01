"""End-to-end tests for daemon and ZLE. All user state lives in a temporary HOME."""
import os
from pathlib import Path
import pty
import select
import socket
import signal
import subprocess as sp
import sys
import tempfile
import time

binary = str(Path(sys.argv[1]).resolve())
def run(*args, ok=True):
    proc = sp.run([binary, *args], cwd=home, env=env, text=True, capture_output=True, timeout=8)
    assert (proc.returncode == 0) == ok, (args, proc.returncode, proc.stdout, proc.stderr)
    return proc.stdout

def rpc(message):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(str(sock))
        client.sendall((message + '\n').encode())
        return client.makefile().readline().rstrip('\n')

def start():
    proc = sp.Popen([binary, 'daemon'], cwd=home, env=env)
    for _ in range(300):
        assert proc.poll() is None, 'daemon exited'
        if sock.exists():
            try:
                if rpc('P') == 'PONG':
                    return proc
            except OSError:
                pass
        time.sleep(.01)
    proc.terminate()
    proc.wait()
    raise AssertionError('daemon startup timed out')

def interactive():
    # Child shell has a real ZLE and no user rc files. Inspect the editor through a widget.
    master, slave = pty.openpty()
    shell = sp.Popen(['/bin/zsh', '-dfi'], env=env, cwd=home,
                     stdin=slave, stdout=slave, stderr=slave)
    os.close(slave)
    def send(data, wait=.16):
        os.write(master, data)
        until = time.monotonic() + wait
        output = b''
        while time.monotonic() < until:
            if select.select([master], [], [], .02)[0]:
                output += os.read(master, 65536)
        assert b'not found' not in output and b'bad math' not in output, output
        return output
    def snapshot():
        out = send(b'\x18q')
        assert (home/'snap').exists(), out
        lines = (home/'snap').read_text().splitlines()
        (home/'snap').unlink()
        return lines
    try:
        setup = b"""bindkey -e; setopt histignorespace histreduceblanks; alias ll='ls -l'; ubup() { :; }; _snap() { print -rl -- "$BUFFER" "$POSTDISPLAY" "$region_highlight" "$_ISH_RESP" > snap; }; zle -N _snap; bindkey '^Xq' _snap; eval "$("$BIN" init zsh)"\n"""
        init = send(setup, .4)
        assert b'ASYNC' in init, init
        assert b'_ish_' not in init, init
        send(b'ec')
        lines = snapshot()
        assert lines[:2] == ['ec', 'ho alpha beta'], lines
        assert f'2 {2 + len(lines[1])} fg=8 memo=ish' in lines[2], lines
        # Cycling must never insert or execute the proposed suffix by itself.
        send(b'\x1bn')
        assert snapshot()[:2] == ['ec', 'ho alternate']
        send(b'\x1bp')
        assert snapshot()[:2] == ['ec', 'ho alpha beta']
        send(b'\x1bf')
        lines = snapshot()
        assert lines[:2] == ['echo', ' alpha beta'], lines
        assert f'4 {4 + len(lines[1])} fg=8 memo=ish' in lines[2], lines
        send(b'\x1b[C')
        assert snapshot()[:2] == ['echo alpha beta', '']
        for word in ['ll', 'ubup', 'setopt', 'unsetopt']:
            send(b'\x15' + word.encode())
            lines = snapshot()
            assert 'fg=green,bold memo=ish' in lines[2], lines
        send(b'\x15 echo PRIVATE_SENTINEL\n')
        send(b'echo public\n')
        for mode in ['enabled=false', 'private_mode=true', 'persist=false', 'enabled="wrong"']:
            cfg.write_text('[suggest]\n' + mode + '\n')
            send(b'echo PRIVATE_POLICY\n')
            cfg.unlink()
            send(b'echo restored\n')
        # Tab is self-inserted with quoted-insert.
        send(b'\x16\techo PRIVATE_TAB\n')
        send(b'echo after-tab\n')
        send(b'ish-private on\n')
        send(b'echo PRIVATE_SESSION\n')
        send(b'ish-private off\n')
        send(b'echo visible\n')
        send(b'echo next\n')
        assert '\techo visible\techo next\t' in events.read_text(), events.read_text()
        assert 'PRIVATE' not in events.read_text() and 'echo visible' in events.read_text(), events.read_text()
        send(b' echo hidden')
        assert snapshot()[1] == ''
        send(b'\x15')
        # No synchronous read while a daemon is suspended.
        os.kill(server.pid, signal.SIGSTOP)
        try:
            send(b'ec', .01)
            assert snapshot()[:2] == ['ec', '']
        finally:
            os.kill(server.pid, signal.SIGCONT)
        send(b'\x15ll')
        assert snapshot()[0:2] == ['ll', '']
    finally:
        shell.terminate()
        try: shell.wait(timeout=.3)
        except sp.TimeoutExpired:
            shell.kill()
            shell.wait()
        os.close(master)

with tempfile.TemporaryDirectory(prefix='ish-', dir='/tmp') as tmp:
    home = Path(tmp)
    sock, cfg, events = (home/name for name in ('socket', 'config', 'events'))
    env = dict(HOME=tmp, ZDOTDIR=tmp, TERM='xterm-256color', PATH='/usr/bin:/bin:/usr/sbin:/sbin',
               ISH_CONFIG=str(cfg), ISH_EVENTS=str(events), ISH_SOCKET=str(sock), BIN=binary,
               ISH_HISTFILE=str(home/'history'), LANG='en_US.UTF-8', PWD=tmp)
    # Never replace a non-socket on startup.
    sock.write_text('keep')
    run('daemon', ok=False)
    assert sock.read_text() == 'keep'
    sock.unlink()
    events.write_text('1\t private_previous\techo alpha beta\t/tmp\n2\t\t private_line\t/tmp\n')
    preview = run('history', 'clean')
    assert 'removed=1 sanitized=1' in preview and 'private' not in preview
    assert 'private_previous' in events.read_text()
    run('history', 'clean', '--apply')
    run('record', '', ' private_cli', tmp)
    assert 'private' not in events.read_text()
    assert events.stat().st_mode & 0o777 == 0o600
    (home/'history').write_text('echo alpha beta\n')
    server = start()
    try:
        assert 'valid=true' in run('daemon', 'status')
        run('daemon', ok=False)
        assert sock.stat().st_mode & 0o777 == 0o600
        for prev,cmd in [('', 'make A'),('', 'make B'),('make A', 'git status'),('make B', 'git log')]:
            assert rpc(f'R\t{prev}\t{cmd}\t/tmp') == 'OK'
        for _ in range(2):
            for prev,expected in [('make A','git status'),('make B','git log')]:
                assert rpc(f'S\t1\tgit \t{prev}\t/tmp') == 'S\t1\t'+expected
                assert run('suggest', 'git ', '--prev', prev, '--cwd', '/tmp').strip() == expected
            run('daemon','reload')
        before = events.read_bytes()
        for text in ('[suggest]\nenabled=false', '[suggest]\nprivate_mode=true', '[suggest', '[suggest]\nenabled="no"'):
            cfg.write_text(text)
            assert rpc('R\t\techo DENY\t/tmp') == 'OK'
            assert rpc('S\t2\tec\t\t/tmp') == 'S\t2\t'
            assert 'suggest=false' in run('daemon','status')
            assert before == events.read_bytes()
        run('config','check',ok=False)
        # A bad ish config disables only ish history. Keep Zsh's own history intact.
        result = sp.run(['/bin/zsh','-dfc','eval "$("$BIN" init zsh)"; _ish_history_guard "echo public"'],
                        env=env, cwd=home, timeout=5)
        assert result.returncode == 0
        cfg.write_text('[prompt]\nenabled=false\n[suggest]\nenabled=false\n[highlight]\nenabled=false\n')
        result = sp.run(['/bin/zsh','-dfc','PS1=keep; bindkey "^[[C" end-of-line; eval "$("$BIN" init zsh)"; print -r -- "$PS1"; bindkey "^[[C"; print "$precmd_functions $preexec_functions"'],
                        env=env, cwd=home, text=True, capture_output=True, timeout=5)
        assert result.stdout.strip() == 'keep\n"^[[C" end-of-line', result
        cfg.write_text('[suggest]\npersist=false\nbootstrap_history=false\n')
        assert rpc('R\t\techo volatile\t/tmp') == 'OK'
        assert before == events.read_bytes()
        assert rpc('S\t3\tec\t\t/tmp') == 'S\t3\techo volatile'
        cfg.unlink()
        run('daemon','reload')
        cfg.write_text('[prompt]\nasync=true\nformat="directory docker_context"\n')
        (home/'Dockerfile').write_text('')
        env['DOCKER_CONTEXT'] = 'ASYNC'
        assert rpc(f'R\t\techo alternate\t{home}') == 'OK'
        for _ in range(2):
            assert rpc(f'R\t\techo alpha beta\t{home}') == 'OK'
        interactive()
        (home/'Dockerfile').unlink()
        cfg.unlink(missing_ok=True)
        print(run('benchmark','--runs','15'))
        (home/'history').write_text(''.join(f'git diff branch_{i:05d}\n' for i in range(50000)))
        run('daemon', 'reload')
        print('50,000 matching entries', run('benchmark', '--runs', '30'))
        run('daemon','stop')
        assert server.wait(timeout=3) == 0 and not sock.exists()
        # Multiple simultaneous launches must agree on one server.
        peers = [sp.Popen([binary, 'daemon'], cwd=home, env=env) for _ in range(4)]
        time.sleep(.35)
        live = [p for p in peers if p.poll() is None]
        if len(live) != 1:
            for p in live:
                p.terminate()
                p.wait()
            raise AssertionError('wrong number of daemon instances')
        server = live[0]
        assert rpc('P') == 'PONG'
        server.kill()
        server.wait()
        server = start()
        assert rpc('P') == 'PONG'
        print('daemon, history, live reload, session isolation and ZLE passed')
    finally:
        if server.poll() is None:
            try: run('daemon','stop')
            finally:
                if server.poll() is None: server.terminate()
                server.wait()

def ghost_style_checks():
    with tempfile.TemporaryDirectory(prefix='ish-ghost-') as tmp:
        home = Path(tmp)
        cfg = home / 'config'
        cfg.write_text('[prompt]\nenabled=false\n[suggest]\nenabled=false\n[highlight]\nenabled=false\n')
        script = (
            'eval "$("$BIN" init zsh)"\n'
            '_ISH_SUGGEST=1\n'
            '_ISH_SEQ=1\n'
            'BUFFER=ec\n'
            'CURSOR=2\n'
            "_ISH_RESP=$'HS\\t1\\techo alpha beta'\n"
            '_ish_apply\n'
            'print -r -- "ghost=$POSTDISPLAY"\n'
            'print -r -- "range=$region_highlight"\n'
            '_ISH_SEQ=2\n'
            'BUFFER=ech\n'
            'CURSOR=3\n'
            "_ISH_RESP=$'HS\\t2\\techo alpha beta'\n"
            '_ish_apply\n'
            'print -r -- "ghost2=$POSTDISPLAY"\n'
            'print -r -- "range2=$region_highlight"\n'
            '_ish_finish\n'
            'print -r -- "range3=$region_highlight"\n'
        )
        env = dict(HOME=tmp, ZDOTDIR=tmp, ISH_CONFIG=str(cfg), BIN=binary,
                   TERM='dumb', LANG='en_US.UTF-8', PATH='/usr/bin:/bin:/usr/sbin:/sbin')
        result = sp.run(['/bin/zsh', '-dfc', script], cwd=tmp, env=env,
                        text=True, capture_output=True, timeout=5)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert result.stdout.splitlines() == [
            'ghost=ho alpha beta',
            'range=2 15 fg=8 memo=ish',
            'ghost2=o alpha beta',
            'range2=3 15 fg=8 memo=ish',
            'range3=',
        ], result.stdout
        print('ghost suffix highlight and cleanup passed')

ghost_style_checks()

# Check migration from the v0.1 exported socket and a genuine cold start with no state.
with tempfile.TemporaryDirectory(prefix='ish-init-', dir='/tmp') as tmp:
    home = Path(tmp)
    sock = home/'.cache/ish/run/ish.sock'
    env = dict(HOME=tmp, ZDOTDIR=tmp, TERM='xterm-256color', PATH='/usr/bin:/bin:/usr/sbin:/sbin',
               USER='ish-test-migration', ISH_SOCKET='/tmp/ish-ish-test-migration.sock',
               BIN=binary, LANG='en_US.UTF-8', PWD=tmp)
    try:
        probe = sp.run(['/bin/zsh', '-dfc', 'eval "$("$BIN" init zsh)"; print -r -- "$ISH_SOCKET"'],
                       cwd=tmp, env=env, text=True, capture_output=True, timeout=4)
        assert probe.stdout.strip() == str(sock), probe
        for _ in range(200):
            if sock.exists():
                break
            time.sleep(.01)
        assert sock.exists() and rpc('P') == 'PONG', probe
        assert sock.parent.stat().st_mode & 0o777 == 0o700
        expected_version = sp.check_output([binary, 'version'], text=True, timeout=4).strip().split()[-1]
        assert f'version={expected_version}' in run('daemon', 'status')
        print('cold startup and socket migration passed')
    finally:
        if sock.exists():
            run('daemon', 'stop')
