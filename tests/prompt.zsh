#!/bin/zsh
# Run against a freshly built executable: tests/prompt.zsh /path/to/ish
set -eu
binary=${1:?supply path to ish executable}
python3 - "$binary" <<'PY'
import os, pty, select, subprocess, sys, tempfile, time, termios, shutil
binary = os.path.abspath(sys.argv[1])
with tempfile.TemporaryDirectory() as home:
    env = dict(os.environ, HOME=home, XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home, TERM='dumb', ZDOTDIR=home)
    env.pop('ISH_CONFIG', None)
    literal = 'literal-\\-$HOME-$(touch EXECUTED)-`touch EXECUTED`-100%-中'
    cwd = os.path.join(home, literal)
    os.mkdir(cwd)
    for subst in (False, True):
        prompt = subprocess.check_output([binary, 'prompt', '--cwd', cwd, '--prompt-subst', 'on' if subst else 'off'], env=env).decode()
        master, slave = pty.openpty()
        attrs = termios.tcgetattr(slave)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        proc = subprocess.Popen(['/bin/zsh', '-dfi'], stdin=slave, stdout=slave, stderr=slave, cwd=home, env=env)
        os.close(slave)
        # Quote the prompt as shell data, including embedded newlines and quotes.
        quoted = "'" + prompt.replace("'", "'\\''") + "'"
        command = ('setopt' if subst else 'unsetopt') + ' promptsubst\nPS1=' + quoted + '\n'
        os.write(master, command.encode())
        data = b''
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if select.select([master], [], [], .1)[0]:
                data += os.read(master, 65536)
                if literal.encode() in data: break
        proc.kill(); proc.wait(); os.close(master)
        assert literal.encode() in data, (subst, data)
        assert not os.path.exists(os.path.join(home, 'EXECUTED'))
    # Fake a mise-style shim: it returns the project version from its actual cwd.
    shimdir = os.path.join(home, 'shims'); os.mkdir(shimdir)
    node = os.path.join(shimdir, 'node')
    with open(node, 'w') as f:
        f.write('#!/bin/sh\ncat .node-version\n')
    os.chmod(node, 0o755)
    env['PATH'] = shimdir + os.pathsep + os.environ['PATH']
    config = os.path.join(home, 'config.toml')
    env['ISH_CONFIG'] = config
    with open(config, 'w') as f:
        f.write('[prompt]\nformat = "tools"\ncolor = false\ntool_cache_ttl_secs = 0\n')
    for version in ('1.2.3', '4.5.6'):
        project = os.path.join(home, version); os.mkdir(project)
        open(os.path.join(project, 'package.json'), 'w').close()
        with open(os.path.join(project, '.node-version'), 'w') as f: f.write(version)
        result = subprocess.check_output([binary, 'prompt', '--cwd', project], env=env).decode()
        assert 'v' + version in result, result
    # Environment overrides must invalidate a cached shim in the same directory.
    with open(node, 'w') as f: f.write('#!/bin/sh\necho "$MISE_NODE_VERSION"\n')
    with open(config, 'w') as f: f.write('[prompt]\nformat = "tools"\ncolor = false\n')
    for version in ('20.3.2','22.4.3'):
        env['MISE_NODE_VERSION'] = version
        result = subprocess.check_output([binary, 'prompt', '--cwd', project], env=env).decode()
        assert 'v' + version in result, result
    # A nonzero shim exit must not be treated as a version.
    with open(node, 'w') as f: f.write('#!/bin/sh\necho 9.9.9\nexit 1\n')
    result = subprocess.check_output([binary, 'prompt', '--cwd', project], env=env).decode()
    assert 'v9.9.9' not in result, result
    real_git = shutil.which('git', path=os.environ['PATH'])
    repo = os.path.join(home, 'repo'); os.mkdir(repo)
    subprocess.run([real_git, 'init', '-q', repo], check=True)
    counter = os.path.join(home, 'git-calls')
    with open(os.path.join(shimdir, 'git'), 'w') as f:
        f.write('#!/bin/sh\necho x >> "$GIT_COUNT"\nexec "$REAL_GIT" "$@"\n')
    os.chmod(os.path.join(shimdir, 'git'), 0o755)
    env.update(GIT_COUNT=counter, REAL_GIT=real_git)
    with open(config, 'w') as f:
        f.write('[prompt]\nformat = "git_branch git_status"\ncolor = false\ngit_cache_ms = 5000\n')
    def prompt_at(path):
        return subprocess.check_output([binary, 'prompt', '--cwd', path], env=env).decode()
    first = prompt_at(repo); second = prompt_at(repo)
    assert first == second
    assert len(open(counter).readlines()) == 1
    # Index changes invalidate, as does switching repository/cwd.
    with open(os.path.join(repo, 'file'), 'w') as f: f.write('x')
    subprocess.run([real_git, '-C', repo, 'add', 'file'], check=True)
    assert '+' in prompt_at(repo)
    assert len(open(counter).readlines()) == 2
    child = os.path.join(repo, 'child'); os.mkdir(child)
    prompt_at(child)
    assert len(open(counter).readlines()) == 3
    subprocess.run([real_git, '-C', repo, 'symbolic-ref', 'HEAD', 'refs/heads/new-branch'], check=True)
    assert 'new-branch' in prompt_at(repo)
    assert len(open(counter).readlines()) == 4
    # Disabled caching and an expired window must both issue a fresh query.
    with open(config, 'w') as f:
        f.write('[prompt]\nformat = "git_branch"\ncolor = false\ngit_cache_ms = 0\n')
    before = len(open(counter).readlines())
    prompt_at(repo); prompt_at(repo)
    assert len(open(counter).readlines()) == before + 2
    with open(config, 'w') as f:
        f.write('[prompt]\nformat = "git_branch"\ncolor = false\ngit_cache_ms = 10\n')
    prompt_at(repo); before = len(open(counter).readlines())
    time.sleep(.05); prompt_at(repo)
    assert len(open(counter).readlines()) == before + 1
    # Across all tools, one slow shim cannot spend the timeout for each tool.
    calls = os.path.join(home, 'tool-calls')
    env['TOOL_COUNT'] = calls
    for name in ('node', 'python'):
        shim = os.path.join(shimdir, name)
        with open(shim, 'w') as f:
            f.write('#!/bin/sh\necho x >> "$TOOL_COUNT"\nexec /bin/sleep 1\n')
        os.chmod(shim, 0o755)
    open(os.path.join(project, 'pyproject.toml'), 'w').close()
    with open(config, 'w') as f:
        f.write('[prompt]\nformat = "tools"\ncolor = false\ntool_cache_ttl_secs = 0\ntool_timeout_ms = 500\ntool_budget_ms = 100\n')
    start = time.monotonic(); prompt_at(project); elapsed = time.monotonic() - start
    assert elapsed < .8, elapsed
    assert len(open(calls).readlines()) == 1
    print('prompt rendering, tool cwd, errors, budget and Git cache passed')
PY
