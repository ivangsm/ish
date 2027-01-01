"""Small real-fzf PTY acceptance test. Skips cleanly when fzf is unavailable."""
import fcntl
import os
import struct
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import termios
import time

binary = str(Path(sys.argv[1]).resolve())


def main():
    if not shutil.which('fzf'):
        print('real fzf unavailable; skipped')
        return
    with tempfile.TemporaryDirectory(prefix='ish-real-fzf-', dir='/tmp') as tmp:
        root = Path(tmp).resolve()
        start = root / 'start'
        target = start / 'alpha folder'
        hidden = start / '.hidden'
        target.mkdir(parents=True)
        hidden.mkdir()
        cfg = root / 'config.toml'
        cfg.write_text('[prompt]\nenabled=false\n[suggest]\nenabled=true\npersist=true\nprivate_mode=false\n'
                       '[highlight]\nenabled=false\n[complete]\nfzf=true\nhistory=true\nkey="^Xf"\n')
        env = {'HOME': str(root), 'ZDOTDIR': str(root), 'TERM': 'xterm-256color',
               'PATH': os.environ['PATH'], 'ISH_CONFIG': str(cfg),
               'ISH_EVENTS': str(root / 'events.tsv'), 'ISH_SOCKET': str(root / 'socket'),
               'XDG_CACHE_HOME': str(root / 'cache'), 'BIN': binary,
               'LANG': 'en_US.UTF-8', 'SHELL': '/bin/zsh', 'HISTFILE': str(root / 'history'), 'HISTSIZE': '100', 'SAVEHIST': '100', 'FZF_DEFAULT_OPTS': '--print-query --multi',
               'ISH_TEST_SNAP': str(root / 'snap')}
        (root / 'events.tsv').write_text(f'1\t\techo unique-global\t{root}\n')
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(start)
            os.execve('/bin/zsh', ['zsh', '-dfi'], env)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 42, 130, 0, 0))

        def send(data=b'', delay=.25):
            if data:
                os.write(fd, data)
            out = b''
            end = time.monotonic() + delay
            while time.monotonic() < end:
                if select.select([fd], [], [], .015)[0]:
                    try:
                        chunk = os.read(fd, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    out += chunk
                    if b'\x1b[6n' in chunk:
                        os.write(fd, b'\x1b[5;1R' * chunk.count(b'\x1b[6n'))
            return out

        try:
            send(b'''bindkey -e; setopt HIST_IGNORE_SPACE incappendhistory; PS1='p> '; _snap() { print -rl -- "$BUFFER" "$PWD" > "$ISH_TEST_SNAP"; }; zle -N _snap; bindkey '^Xq' _snap; eval "$(\"$BIN\" init zsh)"\n''', .5)
            send(b' cd ', .1)
            picker = send(b'\x18f', .5)
            assert b'ish dirs' in picker, picker[-1200:]
            send(b'alpha folder', .2)
            send(b'\r', .7)
            send(b'\x18q', .2)
            assert root.joinpath('snap').exists(), 'snapshot missing after real fzf selection'
            snapshot = (root / 'snap').read_text().splitlines()
            assert snapshot[1] == str(target), snapshot
            history = (root / 'history').read_text() if (root / 'history').exists() else ''
            events = (root / 'events.tsv').read_text() if (root / 'events.tsv').exists() else ''
            assert 'alpha' not in history and 'alpha' not in events, (history, events)

            # Ctrl+H restarts fzf with hidden candidates and preserves the query slot.
            send(f'cd {start}\r'.encode(), .3)
            send(b' cd ', .1)
            send(b'\x18f', .4)
            send(b'\x08', .3)
            send(b'.hidden', .25)
            send(b'\r', .7)
            send(b'\x18q', .2)
            snapshot = (root / 'snap').read_text().splitlines()
            assert snapshot[1] == str(hidden), snapshot

            # Escape leaves the editor buffer and working directory untouched.
            send(b' cd ', .1)
            send(b'\x18f', .4)
            send(b'\x1b', .3)
            send(b'\x18q', .2)
            snapshot = (root / 'snap').read_text().splitlines()
            assert snapshot[0] == ' cd ' and snapshot[1] == str(hidden), snapshot
            # A leading space must never become a query passed to fzf.
            output = send(b'\x15 echo marked\x12', .3)
            assert b'history search is unavailable' in output, output
            send(b'\x18q', .2)
            assert (root / 'snap').read_text().splitlines()[0] == ' echo marked'
            # Global search finds commands outside the current project, without executing.
            send(b'\x15echo unique', .2)
            send(b'\x12', .5)
            send(b'\x12', .5)
            send(b'\r', .45)
            send(b'\x18q', .2)
            snapshot = (root / 'snap').read_text().splitlines()
            assert snapshot[:2] == ['echo unique-global', str(hidden)], snapshot
            print('real fzf history, selection, hidden toggle, cancellation, option isolation and privacy passed')
        finally:
            try:
                os.write(fd, b'\x03')
                os.close(fd)
            except OSError:
                pass
            try:
                sp.run([binary, 'daemon', 'stop'], env=env, capture_output=True, timeout=2)
            except (sp.TimeoutExpired, OSError):
                pass
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                try:
                    done, _ = os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    break
                if done:
                    break
                time.sleep(.03)


if __name__ == '__main__':
    main()
