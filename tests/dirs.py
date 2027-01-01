"""Tests for directory candidates and the Zsh fzf directory picker."""
import os
from pathlib import Path
import pty
import select
import signal
import subprocess as sp
import sys
import tempfile
import time

binary = str(Path(sys.argv[1]).resolve())


def run(args, env, cwd, expect=0):
    proc = sp.run(args, cwd=cwd, env=env, text=True, capture_output=True, timeout=15)
    if expect is not None:
        assert proc.returncode == expect, (args, proc.returncode, proc.stdout, proc.stderr)
    return proc


def write_config(path, mode=0o644, extra=''):
    text = f'[prompt]\nenabled = false\n[suggest]\nenabled = true\npersist = true\nprivate_mode = false\n[highlight]\nenabled = false\n{extra}'
    path.write_text(text)


def cli_checks():
    with tempfile.TemporaryDirectory(prefix='ish-dirs-') as tmp:
        root = Path(tmp).resolve()
        cur = root / 'cur'
        cur.mkdir()
        (cur / 'alpha').mkdir()
        (cur / 'beta').mkdir()
        (cur / '.hidden').mkdir()
        (cur / 'file.txt').write_text('x')
        hist = root / 'hist'
        (hist / 'first').mkdir(parents=True)
        (hist / 'second').mkdir()
        (hist / 'ghost').mkdir()
        (hist / 'private').mkdir()
        events = root / 'events.tsv'
        cfg = root / 'config.toml'
        write_config(cfg)
        now = int(time.time())
        rows = [
            (now, 'ls', hist / 'first'),
            (now, 'ls', hist / 'first'),
            (now, 'ls', hist / 'second'),
            (now, 'ls', hist / 'anthony'),
            (now, ' ls', hist / 'private'),
            (now, 'ls', cur / 'alpha'),
            (now, 'ls', cur),
        ]
        with events.open('w') as f:
            for ts, cmd, cwd in rows:
                f.write(f'{ts}\t\t{cmd}\t{cwd}\n')
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(root),
               'XDG_CONFIG_HOME': str(root / 'xdg-config'), 'XDG_DATA_HOME': str(root / 'xdg-data'),
               'XDG_CACHE_HOME': str(root / 'cache'), 'ISH_CONFIG': str(cfg), 'ISH_EVENTS': str(events),
               'ISH_SOCKET': str(root / 'socket'), 'ISH_INSTALL_DIR': str(root / 'install'), 'TERM': 'xterm-256color'}

        out = run([binary, 'dirs', '--cwd', str(cur)], env, tmp).stdout.splitlines()
        assert out == [
            str(cur / 'alpha'),
            str(cur / 'beta'),
            str(hist / 'first'),
            str(hist / 'second'),
        ], out
        cache = root / 'cache' / 'ish' / 'dirs.index'
        assert cache.exists() and cache.stat().st_mode & 0o777 == 0o600, cache
        out = run([binary, 'dirs', '--cwd', str(cur), '--local'], env, tmp).stdout.splitlines()
        assert out == [str(cur / 'alpha'), str(cur / 'beta')], out
        out = run([binary, 'dirs', '--cwd', str(cur), '--local', '--hidden'], env, tmp).stdout.splitlines()
        assert out == [str(cur / '.hidden'), str(cur / 'alpha'), str(cur / 'beta')], out
        out = run([binary, 'dirs', '--cwd', str(cur), '--limit', '1'], env, tmp).stdout.splitlines()
        assert out == [str(cur / 'alpha')], out
        fzf_lines = run([binary, 'dirs', '--cwd', str(cur), '--fzf'], env, tmp).stdout.splitlines()
        assert len(fzf_lines) == 4, fzf_lines
        fields = [line.split('\t') for line in fzf_lines]
        assert all(len(f) == 3 and f[0] == f[2] for f in fields), fields
        assert '\x1b[' in fields[0][1] and '▸' in fields[0][1] and 'local' in fields[0][1], fields[0]
        assert '\x1b[' in fields[2][1] and '↺' in fields[2][1], fields[2]
        assert '~/hist/' in fields[2][1] and 'first/' in fields[2][1] and '2 commands' in fields[2][1], fields[2]
        # A changed events file invalidates the cache.
        (hist / 'third').mkdir()
        with events.open('a') as f:
            f.write(f'{now}\t\tls\t{hist / "third"}\n')
        out = run([binary, 'dirs', '--cwd', str(cur)], env, tmp).stdout.splitlines()
        assert out == [
            str(cur / 'alpha'),
            str(cur / 'beta'),
            str(hist / 'first'),
            str(hist / 'second'),
            str(hist / 'third'),
        ], out
        proc = run([binary, 'dirs', '--limit', '0'], env, tmp, expect=None)
        assert proc.returncode != 0 and 'limit' in proc.stderr, (proc.stdout, proc.stderr)
        proc = run([binary, 'dirs', '--bogus'], env, tmp, expect=None)
        assert proc.returncode == 2 and 'usage' in (proc.stdout + proc.stderr), (proc.stdout, proc.stderr)

        # Private mode and persist=false never expose event history.
        for section in ('[suggest]\nenabled = true\npersist = true\nprivate_mode = true\n',
                        '[suggest]\nenabled = true\npersist = false\nprivate_mode = false\n',
                        '[suggest]\nenabled = false\npersist = true\nprivate_mode = false\n'):
            cfg.write_text('[prompt]\nenabled = false\n' + section + '[highlight]\nenabled = false\n')
            out = run([binary, 'dirs', '--cwd', str(cur)], env, tmp).stdout.splitlines()
            assert out == [str(cur / 'alpha'), str(cur / 'beta')], out
        print('directory candidates, ranking, metadata, cache and privacy passed')


def fake_fzf(root, name='fzf'):
    path = root / name
    path.write_text(
        '#!/bin/sh\n'
        'printf "%s\\n" "$@" > "$FAKE_FZF_ARGS"\n'
        'cat > "$FAKE_FZF_STDIN"\n'
        'printf "\\n"\n'
        'printf "%s\\n" "$FAKE_FZF_KEY"\n'
        'printf "%s\\n" "$FAKE_FZF_PICK"\n'
    )
    path.chmod(0o755)
    return path


def widget_session(root, env, cwd, key=b'\x18f'):
    master, slave = pty.openpty()
    shell = sp.Popen(['/bin/zsh', '-dfi'], env=env, cwd=cwd, stdin=slave, stdout=slave, stderr=slave)
    os.close(slave)

    def send(data, wait=.35):
        os.write(master, data)
        until = time.monotonic() + wait
        output = b''
        while time.monotonic() < until:
            if select.select([master], [], [], .02)[0]:
                try:
                    output += os.read(master, 65536)
                except OSError:
                    break
        return output

    def snapshot():
        send(b'\x18q')
        snap = root / 'snap'
        assert snap.exists(), 'snapshot widget did not run'
        lines = snap.read_text().splitlines()
        snap.unlink()
        return lines

    setup = b"""bindkey -e; _snap() { print -rl -- "$BUFFER" "$PWD" "$LBUF$RBUF" > "$ISH_TEST_SNAP"; }; zle -N _snap; bindkey '^Xq' _snap; eval "$("$BIN" init zsh)"\n"""
    send(setup, .5)
    return master, shell, send, snapshot


def widget_checks():
    with tempfile.TemporaryDirectory(prefix='ish-fzf-') as tmp:
        root = Path(tmp).resolve()
        start = root / 'start'
        start.mkdir()
        (start / 'alpha').mkdir()
        (start / 'beta').mkdir()
        target = root / 'target dir'
        target.mkdir()
        fakebin = root / 'fakebin'
        fakebin.mkdir()
        fake_fzf(fakebin)
        cfg = root / 'config.toml'
        cfg.write_text(
            '[prompt]\nenabled = false\n[suggest]\nenabled = false\npersist = false\n'
            '[highlight]\nenabled = false\n[complete]\nfzf = true\nkey = "^Xf"\n'
        )
        args_log = root / 'args.txt'
        stdin_log = root / 'stdin.txt'
        env = {'HOME': str(root), 'ZDOTDIR': str(root), 'TERM': 'xterm-256color',
               'LANG': os.environ.get('LANG', 'C.UTF-8'), 'SHELL': '/bin/zsh',
               'XDG_CACHE_HOME': str(root / 'cache'),
               'ISH_CONFIG': str(cfg), 'ISH_EVENTS': str(root / 'events.tsv'), 'ISH_SOCKET': str(root / 'socket'), 'BIN': binary,
               'PATH': str(fakebin) + os.pathsep + os.environ.get('PATH', '/usr/bin:/bin'),
               'FAKE_FZF_ARGS': str(args_log), 'FAKE_FZF_STDIN': str(stdin_log),
               'FAKE_FZF_PICK': str(target), 'ISH_TEST_SNAP': str(root / 'snap')}
        master, shell, send, snapshot = widget_session(root, env, start)
        try:
            # Empty buffer executes cd into the selected directory.
            send(b'\x18f', .6)
            lines = snapshot()
            assert lines[1] == str(target), lines
            assert lines[0] == '', lines
            args = args_log.read_text().splitlines()
            for wanted in ('--ansi', '--scheme=path', '--nth=1', '--with-nth=2',
                           '--accept-nth=3', '--expect=ctrl-h,alt-enter', '--print-query', '--no-multi',
                           '--border-label= ish dirs ', '--input-label= search ',
                           '--prompt=› ', '--pointer=▸', '--marker=✓',
                           '--info=inline-right'):
                assert wanted in args, (wanted, args)
            assert '--expect=ctrl-h,alt-enter' in args and '--print-query' in args, args
            assert '--no-multi' in args, args
            assert any('\t' in a for a in args), args
            assert not any(a.startswith('--preview') for a in args), args
            input_text = stdin_log.read_text()
            assert '\x1b[' in input_text, input_text
            listed = input_text.splitlines()
            assert len(listed) == 2 and all(len(line.split('\t')) == 3 for line in listed), listed
            assert any(line.split('\t')[0] == str(start / 'alpha') for line in listed), listed
            # Never discard a compound line or execute its commands.
            send(b'cd ../ && pwd', .2)
            send(b'\x18f', .6)
            lines = snapshot()
            assert lines[0].startswith('cd ../ && pwd') and lines[1] == str(target), lines
            send(b'\x15', .2)
            # A cd/pushd command is replaced and executed.
            send(b'pushd foo', .2)
            send(b'\x18f', .6)
            lines = snapshot()
            assert lines[1] == str(target), lines
            assert lines[0] == '', lines
            # Other command lines receive the quoted path at the cursor.
            send(b'echo ', .2)
            send(b'\x18f', .6)
            lines = snapshot()
            assert lines[0].startswith('echo ') and 'target\\ dir' in lines[0], lines
            assert lines[1] == str(target), lines
            # Compound, quoted and option-bearing buffers stay in the editor.
            before_pwd = lines[1]
            for buffer in ('cd ../ && pwd', "cd 'quoted path'", 'cd -P'):
                send(b'\x15', .1)
                send(buffer.encode(), .15)
                send(b'\x18f', .5)
                lines = snapshot()
                assert lines[0].startswith(buffer) and 'target\\ dir' in lines[0], (buffer, lines)
                assert lines[1] == before_pwd, (buffer, lines)
        finally:
            shell.terminate()
            try:
                shell.wait(timeout=.3)
            except sp.TimeoutExpired:
                shell.kill()
                shell.wait()
            os.close(master)

        # Alt+Enter inserts the selected path without executing the command.
        alt_env = dict(env, FAKE_FZF_KEY='alt-enter')
        master, shell, send, snapshot = widget_session(root, alt_env, start)
        try:
            send(b'cd ', .2)
            send(b'\x18f', .6)
            lines = snapshot()
            assert lines[0].startswith('cd ') and 'target\\ dir' in lines[0], lines
            assert lines[1] == str(start), lines
        finally:
            shell.terminate()
            try:
                shell.wait(timeout=.3)
            except sp.TimeoutExpired:
                shell.kill()
                shell.wait()
            os.close(master)

        # fzf missing with complete.fzf enabled produces an explicit warning.
        emptybin = root / 'emptybin'
        emptybin.mkdir()
        no_fzf_env = dict(env, PATH=str(emptybin))
        master, slave = pty.openpty()
        shell = sp.Popen(['/bin/zsh', '-dfi'], env=no_fzf_env, cwd=start,
                         stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        out = b''
        deadline = time.monotonic() + 1
        os.write(master, b'PS1="P> "; eval "$("$BIN" init zsh)"\n')
        while time.monotonic() < deadline:
            if select.select([master], [], [], .05)[0]:
                try:
                    out += os.read(master, 65536)
                except OSError:
                    break
        shell.terminate()
        try:
            shell.wait(timeout=.3)
        except sp.TimeoutExpired:
            shell.kill()
            shell.wait()
        os.close(master)
        assert b'complete.fzf is enabled but fzf is not on PATH' in out, out
        print('fzf directory picker widget, alt-enter and missing-fzf warning passed')


def main():
    cli_checks()
    widget_checks()


if __name__ == '__main__':
    main()
