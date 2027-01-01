"""Isolated CLI tests for directory search, learning, pins, and privacy."""
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

binary = str(Path(sys.argv[1]).resolve())


def run(args, env, cwd, expect=0):
    result = sp.run([binary, *args], cwd=cwd, env=env, text=True,
                    capture_output=True, timeout=15)
    if expect is not None:
        assert result.returncode == expect, (args, result.returncode,
                                             result.stdout, result.stderr)
    return result


def config(path, extra=''):
    path.write_text('[prompt]\nenabled = false\n[suggest]\nenabled = true\n'
                    'persist = true\n' + extra +
                    '[highlight]\nenabled = false\n')


def main():
    with tempfile.TemporaryDirectory(prefix='ish-navigation-') as tmp:
        root = Path(tmp).resolve()
        cwd = root / 'work'
        cwd.mkdir()
        (cwd / 'Local API').mkdir()
        (cwd / 'api local').mkdir()
        (cwd / 'api').mkdir()
        (cwd / '.hidden local').mkdir()
        old = root / 'archives' / 'api old'
        old.mkdir(parents=True)
        space = root / 'team space' / 'api service'
        space.mkdir(parents=True)
        hidden = root / '.private' / 'api hidden'
        hidden.mkdir(parents=True)
        events = root / 'events.tsv'
        cfg = root / 'config.toml'
        config(cfg)
        now = int(time.time())
        rows = [(now - 100, 'ls', old), (now - 90, 'git status', old),
                (now - 80, 'ls', space), (now - 70, 'ls', hidden)]
        events.write_text(''.join(f'{ts}\t\t{cmd}\t{path}\n'
                                  for ts, cmd, path in rows))
        env = dict(PATH=os.environ['PATH'], HOME=str(root), PWD=str(root), XDG_CACHE_HOME=str(root / 'cache'),
                   XDG_CONFIG_HOME=str(root / 'xdg'), ISH_CONFIG=str(cfg),
                   ISH_EVENTS=str(events))

        # Query matches every token against full paths before the result limit.
        got = run(['dirs', '--cwd', str(cwd), '--limit', '1', 'service', 'team'],
                  env, root).stdout.splitlines()
        assert got == [str(space)], got
        got = run(['dirs', '--cwd', str(cwd), '--limit', '1', 'api'],
                  env, root).stdout.splitlines()
        assert got == [str(cwd / 'api')], got  # exact basename first
        got = run(['dirs', '--cwd', str(cwd), 'hidden'], env, root).stdout.splitlines()
        assert str(hidden) not in got, got
        got = run(['dirs', '--cwd', str(cwd), '--hidden', 'hidden'], env, root).stdout.splitlines()
        assert str(hidden) in got and str(cwd / '.hidden local') in got, got

        # Visit and favorite data work without a command event for that path.
        favorite = root / 'favorite with spaces'
        favorite.mkdir()
        run(['dirs', '--pin', str(favorite)], env, root)
        assert run(['dirs', '--pins'], env, root).stdout.splitlines() == [str(favorite)]
        got = run(['dirs', '--cwd', str(cwd), '--limit', '1', 'favorite'], env, root).stdout.splitlines()
        assert got == [str(favorite)], got
        learned = root / 'real visit'
        learned.mkdir()
        run(['dirs', '--visit', str(learned)], env, root)
        got = run(['dirs', '--cwd', str(cwd), 'visit'], env, root).stdout.splitlines()
        assert got == [str(learned)], got
        for suffix in ('visits', 'pins'):
            stored = root / ('events.tsv.dirs.' + suffix)
            assert stored.stat().st_mode & 0o777 == 0o600
        assert run(['dirs', '--cwd', str(cwd), '--limit', '1'], env, root).stdout.strip() == str(favorite)
        run(['dirs', '--unpin', str(favorite)], env, root)
        assert run(['dirs', '--pins'], env, root).stdout == ''

        # Use a shell with no daemon during pure jump assertions.
        cfg.write_text('[suggest]\nenabled=false\n[highlight]\nenabled=false\n[prompt]\nenabled=false\n')
        script = """
bindkey -e
eval "$("$BIN" init zsh)"
ish-jump nowhere-absent && exit 1
[[ $PWD == "$START" ]] || exit 2
ish-jump local >/dev/null && exit 3
[[ $PWD == "$START" ]] || exit 4
z "local api" || exit 5
print -r -- "$PWD"
"""
        result = sp.run(['/bin/zsh', '-dfc', script], cwd=cwd,
            env=dict(env, PWD=str(cwd), BIN=binary, START=str(cwd)), text=True, capture_output=True, timeout=8)
        assert result.returncode == 0 and result.stdout.strip() == str(cwd / 'Local API'), result

        # The configured event window is honored and changing it invalidates the index.
        event_paths = [str(old)] + [str(space)] * 100
        events.write_text(''.join(f'{now+i}\t\tls\t{p}\n'
                                  for i, p in enumerate(event_paths)))
        config(cfg, 'max_events = 100\n')
        got = run(['dirs', '--cwd', str(cwd)], env, root).stdout.splitlines()
        assert str(old) not in got and str(space) in got, got
        proc = run(['dirs', '--cwd', str(root / 'missing')], env, root, expect=None)
        assert proc.returncode != 0 and 'cwd is not a directory' in proc.stderr, (proc.stdout, proc.stderr)

        # Private/persistence-off modes expose or record no learned directory data.
        config(cfg, 'private_mode = true\n')
        run(['dirs', '--pin', str(favorite)], env, root, expect=None)
        assert run(['dirs', '--pins'], env, root).stdout == ''
        assert run(['dirs', '--local', '--cwd', str(cwd)], env, root).stdout.splitlines() == [
            str(cwd / 'Local API'), str(cwd / 'api'), str(cwd / 'api local')]

    print('navigation checks passed')


if __name__ == '__main__':
    main()
