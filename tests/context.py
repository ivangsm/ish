"""Integration tests for contextual technology and Docker prompt detection."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess as sp
import sys
import tempfile


binary = str(Path(sys.argv[1]).resolve())
git = shutil.which("git")
assert git, "git is required to create temporary repository fixtures"

SHIM_OUTPUTS = {
    "blood": "blood 0.0.30",
    "dart": "Dart SDK version: 3.14.3 (stable)",
    "node": "v20.0.0",
    "python": "Python 3.12.0",
    "bun": "1.2.3",
    "swift": "Swift version 6.4.4 (swift-6.4.4-RELEASE)",
}
VERSIONS = {
    "blood": "v0.0.30",
    "dart": "v3.14.3",
    "node": "v20.0.0",
    "python": "v3.12.0",
    "bun": "v1.2.3",
    "swift": "v6.4.4",
}
DEFAULT_FORMAT = "directory git_branch git_status docker_context tools duration"


class Fixture:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ish-context-")
        self.home = Path(self.tmp.name)
        self.work = self.home / "work"
        self.work.mkdir()
        self.shims = self.home / "shims"
        self.shims.mkdir()
        self.log = self.home / "shim-calls"
        self.config = self.home / "ish.toml"
        self.docker_config = self.home / ".docker" / "config.json"
        self.docker_config.parent.mkdir()
        self.docker_config.write_text('{"currentContext":"orbstack"}')

        for name, version in SHIM_OUTPUTS.items():
            path = self.shims / name
            path.write_text(
                "#!/bin/sh\n"
                'if [ -n "${ISH_SHIM_LOG:-}" ]; then '
                f"printf '%s\\n' '{name}' >> \"$ISH_SHIM_LOG\"; fi\n"
                f"printf '%s\\n' '{version}'\n"
            )
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        git_shim = self.shims / "git"
        git_shim.write_text(f"#!/bin/sh\nexec '{git}' \"$@\"\n")
        git_shim.chmod(git_shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        for external in ("docker", "orbstack"):
            path = self.shims / external
            path.write_text(
                "#!/bin/sh\n"
                'if [ -n "${ISH_SHIM_LOG:-}" ]; then '
                f"printf '%s\\n' '{external}' >> \"$ISH_SHIM_LOG\"; fi\n"
                "printf 'unexpected external process\\n' >&2\n"
                "exit 1\n"
            )
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        # Every fixture also contains a fake HOME/.blood installation as a negative case.
        blood = self.home / ".blood" / "bin" / "blood"
        blood.parent.mkdir(parents=True)
        blood.write_text(
            "#!/bin/sh\n"
            'if [ -n "${ISH_SHIM_LOG:-}" ]; then printf "%s\\n" blood >> "$ISH_SHIM_LOG"; fi\n'
            f"printf '%s\\n' '{SHIM_OUTPUTS['blood']}'\n"
        )
        blood.chmod(blood.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.env = {
            "HOME": str(self.home),
            "ZDOTDIR": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "ISH_CONFIG": str(self.config),
            "ISH_SHIM_LOG": str(self.log),
            "PATH": str(self.shims),
            "LANG": "C",
            "LC_ALL": "C",
            "TERM": "dumb",
            "PWD": str(self.work),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }

    def close(self):
        self.tmp.cleanup()

    def write_config(self, format="docker_context", docker_context=None):
        lines = [
            "[prompt]",
            "color = false",
            f'format = "{format}"',
            "tool_cache_ttl_secs = 0",
            "tool_timeout_ms = 2000",
            "tool_budget_ms = 5000",
            "tools = true",
        ]
        if docker_context is not None:
            lines.append(f'docker_context = "{docker_context}"')
        self.config.write_text("\n".join(lines) + "\n")

    def calls(self):
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def clear_calls(self):
        self.log.unlink(missing_ok=True)

    def run(self, *args, cwd=None, env=None, timeout=5, ok=True):
        child_env = dict(self.env)
        child_env.pop("DOCKER_CONTEXT", None)
        child_env.pop("GIT_DIR", None)
        child_env.pop("GIT_WORK_TREE", None)
        child_env.pop("GIT_COMMON_DIR", None)
        child_env.pop("GIT_INDEX_FILE", None)
        child_env.pop("GIT_PREFIX", None)
        if env:
            child_env.update(env)
        run_cwd = Path(cwd or self.work)
        child_env["PWD"] = str(run_cwd)
        proc = sp.run(
            [binary, *map(str, args)],
            cwd=run_cwd,
            env=child_env,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
        assert (proc.returncode == 0) == ok, (
            args, proc.returncode, proc.stdout, proc.stderr
        )
        return proc

    def prompt(self, *, cwd=None, format="docker_context", mode=None, args=(), env=None):
        self.write_config(format=format, docker_context=mode)
        self.clear_calls()
        return self.run("prompt", *args, cwd=cwd, env=env).stdout.strip()


def has(text, *needles):
    for needle in needles:
        assert needle in text, (needle, text)


def lacks(text, *needles):
    for needle in needles:
        assert needle not in text, (needle, text)


def no_calls(f):
    assert f.calls() == [], f.calls()


def init_repo(f, path):
    path.mkdir(parents=True, exist_ok=True)
    env = dict(f.env)
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_PREFIX"):
        env.pop(key, None)
    sp.run([git, "init", "--quiet", str(path)], cwd=f.home, env=env, check=True, timeout=5)


def tech_tests():
    # Names and directories that merely resemble markers must not probe tools.
    f = Fixture()
    try:
        for name in (".blood", "example.blood"):
            target = f.work / name
            target.mkdir()
            output = f.prompt(format="tools")
            assert not any(version in output for version in VERSIONS.values()) and not f.calls(), (
                name, output, f.calls()
            )
            target.rmdir()

        (f.work / ".blood").write_text("regular file, not a marker")
        output = f.prompt(format="tools")
        lacks(output, VERSIONS["blood"])
        assert "blood" not in f.calls(), f.calls()
        (f.work / ".blood").unlink()

        for marker in ("package.blood", "main.blood"):
            (f.work / marker).write_text("")
            output = f.prompt(format="tools")
            has(output, VERSIONS["blood"])
            assert "blood" in f.calls(), f.calls()
            (f.work / marker).unlink()

        # A HOME that only contains the executable and Docker context is not itself a project.
        output = f.prompt(cwd=f.home, format="directory docker_context tools")
        has(output, "~")
        lacks(output, "orbstack", VERSIONS["blood"])
        no_calls(f)
        (f.home / "package.blood").write_text("")
        output = f.prompt(cwd=f.home, format="directory docker_context tools")
        has(output, "~", VERSIONS["blood"])
        lacks(output, "orbstack")
        assert "blood" in f.calls(), f.calls()
        (f.home / "package.blood").unlink()

        # Project-file names as directories and other non-marker filenames do not activate tools.
        names = (
            "package.json", "pubspec.yaml", "pyproject.toml", "bunfig.toml",
            "Package.swift", "requirements.txt", "Pipfile", "yarn.lock",
            "pnpm-lock.yaml", "bun.lock", "bun.lockb", "package.blood",
            "main.blood",
        )
        for name in names:
            (f.work / name).mkdir()
        output = f.prompt(format="tools")
        lacks(output, *VERSIONS.values())
        no_calls(f)
        for name in names:
            (f.work / name).rmdir()

        (f.work / "node_modules").write_text("regular file")
        output = f.prompt(format="tools")
        lacks(output, VERSIONS["node"])
        assert "node" not in f.calls(), f.calls()
        (f.work / "node_modules").unlink()
        (f.work / "node_modules").mkdir()
        output = f.prompt(format="tools")
        has(output, VERSIONS["node"])
        assert "node" in f.calls(), f.calls()
        (f.work / "node_modules").rmdir()
        node_target = f.work / "node-modules-target"
        node_target.mkdir()
        (f.work / "node_modules").symlink_to(node_target, target_is_directory=True)
        output = f.prompt(format="tools")
        has(output, VERSIONS["node"])
        assert "node" in f.calls(), f.calls()
        (f.work / "node_modules").unlink()
        node_target.rmdir()

        # A valid symlink to a regular project file is a marker; links to directories
        # and dangling links are not.
        target = f.work / "regular-file"
        target.write_text("")
        (f.work / "link.blood").symlink_to(target)
        output = f.prompt(format="tools")
        has(output, VERSIONS["blood"])
        assert "blood" in f.calls(), f.calls()
        (f.work / "link.blood").unlink()

        directory = f.work / "blood-directory"
        directory.mkdir()
        (f.work / "package.blood").symlink_to(directory, target_is_directory=True)
        output = f.prompt(format="tools")
        lacks(output, VERSIONS["blood"])
        assert "blood" not in f.calls(), f.calls()
        (f.work / "package.blood").unlink()
        (f.work / "package.json").symlink_to(f.work / "missing-package.json")
        output = f.prompt(format="tools")
        lacks(output, VERSIONS["node"])
        assert "node" not in f.calls(), f.calls()
        (f.work / "package.json").unlink()

        # Symlink cycles and dangling links must never produce false positives.
        (f.work / "cycle.blood").symlink_to("cycle.blood")
        output = f.prompt(format="tools")
        lacks(output, VERSIONS["blood"])
        assert "blood" not in f.calls(), f.calls()
        (f.work / "cycle.blood").unlink()

        # Bun wins over Node when both ecosystems have indicators.
        (f.work / "bun.lock").write_text("")
        (f.work / "package.json").write_text("{}")
        output = f.prompt(format="tools")
        has(output, VERSIONS["bun"])
        lacks(output, VERSIONS["node"])
        calls = f.calls()
        assert "bun" in calls and "node" not in calls, calls
        (f.work / "bun.lock").unlink()
        (f.work / "package.json").unlink()

        # Blood markers do not imply Docker merely because the user has an active context.
        for marker in ("package.blood", "main.blood"):
            (f.work / marker).write_text("")
            output = f.prompt(format="docker_context tools")
            has(output, VERSIONS["blood"])
            lacks(output, "orbstack")
            (f.work / marker).unlink()
        assert "docker" not in f.calls() and "orbstack" not in f.calls()
    finally:
        f.close()
    print("context: technology markers passed")


DOCKER_MARKERS = (
    "Dockerfile",
    "Dockerfile.prod",
    "api.Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "docker-compose.override.yml",
    "docker-compose.dev.yaml",
    "compose.yml",
    "compose.yaml",
    "compose.override.yml",
    "compose.dev.yaml",
    ".devcontainer/devcontainer.json",
)


def docker_tests():
    f = Fixture()
    try:
        # Auto is the default for a missing config property and an empty TOML config.
        f.config.unlink(missing_ok=True)
        (f.work / "Dockerfile").write_text("")
        output = f.run("prompt").stdout
        has(output, "orbstack")
        (f.work / "Dockerfile").unlink()
        output = f.run("prompt").stdout
        lacks(output, "orbstack")

        f.config.write_text("")
        (f.work / "Dockerfile").write_text("")
        output = f.run("prompt").stdout
        has(output, "orbstack")
        (f.work / "Dockerfile").unlink()
        output = f.run("prompt").stdout
        lacks(output, "orbstack")

        # Always ignores the absence of a local Docker marker; never suppresses a valid one.
        output = f.prompt(format="docker_context", mode="always")
        has(output, "orbstack")
        output = f.prompt(cwd=f.home, format="docker_context", mode="always")
        has(output, "orbstack")
        (f.work / "Dockerfile").write_text("")
        output = f.prompt(format="docker_context", mode="never")
        lacks(output, "orbstack")
        (f.work / "Dockerfile").unlink()

        # Every supported root-level and devcontainer marker participates in auto mode.
        for marker in DOCKER_MARKERS:
            target = f.work / marker
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}")
            output = f.prompt(format="docker_context")
            has(output, "orbstack")
            target.unlink()
            parent = target.parent
            while parent != f.work and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent

        negatives = ("Dockerfile.", ".Dockerfile", "docker-compose..yml", "compose..yaml")
        for name in negatives:
            (f.work / name).write_text("")
        (f.work / "Dockerfile").mkdir()
        (f.work / "compose.yaml").mkdir()
        (f.work / ".dockerignore").write_text("")
        (f.work / ".devcontainer").mkdir()
        (f.work / ".devcontainer" / "devcontainer.json").mkdir()
        (f.home / ".orbstack").mkdir()
        output = f.prompt(format="docker_context")
        lacks(output, "orbstack")
        for name in negatives + (".dockerignore",):
            (f.work / name).unlink()
        (f.work / "Dockerfile").rmdir()
        (f.work / "compose.yaml").rmdir()
        (f.work / ".devcontainer" / "devcontainer.json").rmdir()
        (f.work / ".devcontainer").rmdir()
        (f.home / ".orbstack").rmdir()

        # Docker markers accept valid symlinks and reject directory or dangling links.
        docker_target = f.work / "docker-target"
        docker_target.write_text("FROM scratch\n")
        (f.work / "Dockerfile").symlink_to(docker_target)
        output = f.prompt(format="docker_context")
        has(output, "orbstack")
        (f.work / "Dockerfile").unlink()
        compose_dir = f.work / "compose-dir"
        compose_dir.mkdir()
        (f.work / "compose.yaml").symlink_to(compose_dir, target_is_directory=True)
        output = f.prompt(format="docker_context")
        lacks(output, "orbstack")
        (f.work / "compose.yaml").unlink()
        compose_dir.rmdir()
        (f.work / "compose.yaml").symlink_to(f.work / "missing-compose")
        output = f.prompt(format="docker_context")
        lacks(output, "orbstack")
        (f.work / "compose.yaml").unlink()
        container_dir = f.work / "container-dir"
        container_dir.mkdir()
        (container_dir / "devcontainer.json").write_text("{}")
        (f.work / ".devcontainer").symlink_to(container_dir, target_is_directory=True)
        output = f.prompt(format="docker_context")
        has(output, "orbstack")
        (f.work / ".devcontainer").unlink()
        (f.work / ".devcontainer").mkdir()
        json_target = f.work / "devcontainer-target.json"
        json_target.write_text("{}")
        (f.work / ".devcontainer" / "devcontainer.json").symlink_to(json_target)
        output = f.prompt(format="docker_context")
        has(output, "orbstack")
        (f.work / ".devcontainer" / "devcontainer.json").unlink()
        (f.work / ".devcontainer").rmdir()
        json_target.unlink()
        (container_dir / "devcontainer.json").unlink()
        container_dir.rmdir()
        docker_target.unlink()

        # The normal HOME fixture has .blood/bin/blood and .docker/config.json, but is not
        # a Docker or Blood project just because those support directories exist.
        output = f.prompt(cwd=f.home, format="directory docker_context tools")
        has(output, "~")
        lacks(output, "orbstack", VERSIONS["blood"])
        no_calls(f)

        # Config context is used only after a marker; environment context takes precedence.
        (f.work / "Dockerfile").write_text("")
        output = f.prompt(format="docker_context", env={"DOCKER_CONTEXT": "desktop"})
        has(output, "desktop")
        lacks(output, "orbstack")
        output = f.prompt(format="docker_context", env={"DOCKER_CONTEXT": "default"})
        lacks(output, "🐳", "orbstack", "default")
        output = f.prompt(format="docker_context", env={"DOCKER_CONTEXT": ""})
        has(output, "orbstack")
        (f.work / "Dockerfile").unlink()

        # Empty and default Docker contexts never display a context.
        (f.work / "Dockerfile").write_text("")
        for context in ("", "default"):
            f.docker_config.write_text(json.dumps({"currentContext": context}))
            output = f.prompt(format="docker_context")
            lacks(output, context if context else "🐳")
        f.docker_config.write_text('{"currentContext":"orbstack"}')
        (f.work / "Dockerfile").unlink()

        # Git-root search includes root/subdirectory markers, but never crosses above root.
        repo = f.home / "git-root"
        init_repo(f, repo)
        (repo / "Dockerfile").write_text("")
        sub = repo / "sub"
        sub.mkdir()
        output = f.prompt(cwd=sub, format="docker_context")
        has(output, "orbstack")
        f.write_config(format="docker_context")
        f.clear_calls()
        assert "orbstack" in f.run("prompt", "--cwd", ".", cwd=sub).stdout
        assert "orbstack" in f.run("prompt", "--cwd", "sub", cwd=repo).stdout
        repo_mid = f.home / "git-mid"
        init_repo(f, repo_mid)
        mid = repo_mid / "app" / "mid"
        mid.mkdir(parents=True)
        (mid / "compose.yaml").write_text("")
        deep = mid / "deep"
        deep.mkdir()
        output = f.prompt(cwd=deep, format="docker_context")
        has(output, "orbstack")
        nonrec = f.home / "no-recursion"
        (nonrec / "child").mkdir(parents=True)
        (nonrec / "child" / "Dockerfile").write_text("")
        output = f.prompt(cwd=nonrec, format="docker_context")
        lacks(output, "orbstack")
        (sub / "package.blood").write_text("")
        output = f.prompt(cwd=sub, format="docker_context tools")
        has(output, "orbstack", VERSIONS["blood"])
        (sub / "package.blood").unlink()

        parent = f.home / "outside-root"
        parent.mkdir()
        (parent / "Dockerfile").write_text("")
        nested_repo = parent / "repo"
        init_repo(f, nested_repo)
        nested = nested_repo / "sub"
        nested.mkdir()
        output = f.prompt(cwd=nested, format="docker_context")
        lacks(output, "orbstack")

        parent_without_repo = f.home / "outside-git"
        parent_without_repo.mkdir()
        (parent_without_repo / "Dockerfile").write_text("")
        child = parent_without_repo / "child"
        child.mkdir()
        output = f.prompt(cwd=child, format="docker_context")
        lacks(output, "orbstack")

        # Malformed and structurally invalid Docker config is ignored without breaking prompt.
        (f.work / "Dockerfile").write_text("")
        bad_configs = (
            None,
            "{",
            '{"nested":{"currentContext":"evil"}}',
            '{"currentContext":1}',
            '{"currentContext":{"name":"orbstack"}}',
            "[]",
        )
        for content in bad_configs:
            if content is None:
                f.docker_config.unlink(missing_ok=True)
            else:
                f.docker_config.write_text(content)
            proc = f.run("prompt")
            lacks(proc.stdout, "orbstack")
            assert proc.returncode == 0
        f.docker_config.unlink(missing_ok=True)
        f.docker_config.mkdir()
        proc = f.run("prompt")
        lacks(proc.stdout, "orbstack")
        assert proc.returncode == 0
        f.docker_config.rmdir()
        f.docker_config.write_text("{")
        output = f.prompt(format="docker_context", mode="always")
        lacks(output, "🐳", "orbstack")
        f.docker_config.write_text('{"currentContext":"orbstack"}')
        (f.work / "Dockerfile").unlink()

        # Zsh prompt substitutions are escaped according to --prompt-subst mode.
        context = "ctx$HOME`id`%x\\y"
        f.docker_config.write_text(json.dumps({"currentContext": context}))
        (f.work / "Dockerfile").write_text("")
        output = f.prompt(format="docker_context", args=("--prompt-subst", "off"))
        has(output, "ctx$HOME`id`%%x\\y")
        output = f.prompt(format="docker_context", args=("--prompt-subst", "on"))
        has(output, "ctx\\$HOME\\`id\\`%%x\\\\y")
        (f.work / "Dockerfile").unlink()

        # A FIFO detects unwanted Docker-config access without allowing it to hang the suite.
        fifo = f.home / ".docker" / "config.json"
        fifo.unlink(missing_ok=True)
        for mode, marker, fmt in (
            (None, True, "directory"),
            (None, True, "tools"),
            ("never", True, "docker_context"),
            ("never", True, "docker_context tools"),
            (None, False, "docker_context"),
        ):
            if marker:
                (f.work / "Dockerfile").write_text("")
            else:
                (f.work / "Dockerfile").unlink(missing_ok=True)
            os.mkfifo(fifo)
            try:
                output = f.prompt(format=fmt, mode=mode)
                lacks(output, "orbstack")
            finally:
                fifo.unlink(missing_ok=True)
        (f.work / "Dockerfile").unlink(missing_ok=True)

        # --fast uses its reduced format and performs no contextual probes.
        f.docker_config.write_text('{"currentContext":"orbstack"}')
        (f.work / "Dockerfile").write_text("")
        output = f.prompt(format=DEFAULT_FORMAT, args=("--fast",))
        lacks(output, "orbstack", *VERSIONS.values())
        no_calls(f)

        # Custom Docker icon, via label, and color survive contextual auto detection.
        f.config.write_text(
            '[prompt]\n'
            'format = "docker_context"\n'
            'color = true\n'
            'docker_context = "auto"\n'
            'docker_icon = "DK "\n'
            'via_label = "at"\n'
        )
        output = f.run("prompt").stdout
        has(output, "at ", "DK orbstack", "\x1b[1;34m")
        assert not any(name in f.calls() for name in ("git", "docker", "orbstack")), f.calls()
    finally:
        f.close()
    print("context: Docker markers, scope, config and escaping passed")


def config_tests():
    f = Fixture()
    try:
        # config init writes the template to the isolated config path.
        proc = f.run("config", "init")
        assert f.config.is_file(), (proc.stdout, proc.stderr, f.config)
        has(f.config.read_text(), 'docker_context = "auto"')

        # config check accepts all supported modes and the v1.2.0 omission.
        for mode in ("auto", "always", "never"):
            f.config.write_text(f'[prompt]\ndocker_context = "{mode}"\n')
            f.run("config", "check")
            output = f.run("config", "show").stdout
            has(output, f'docker_context = "{mode}"')
        legacy = (
            '[prompt]\n'
            'enabled = true\n'
            'theme = "default"\n'
            f'format = "{DEFAULT_FORMAT}"\n'
            'color = false\n'
            'tools = true\n'
            '[suggest]\n'
            'enabled = true\n'
            '[highlight]\n'
            'enabled = true\n'
        )
        f.config.write_text(legacy)
        f.run("config", "check")
        has(f.run("config", "show").stdout, 'docker_context = "auto"')

        for value in ("true", "1", '"sometimes"', '""', '"AUTO"'):
            f.config.write_text(f"[prompt]\ndocker_context = {value}\n")
            f.run("config", "check", ok=False)

        # Defaults and complete config-show roundtrip preserve prompt format and mode.
        f.config.unlink()
        defaults = f.run("config", "show").stdout
        has(defaults, 'docker_context = "auto"', f'format = "{DEFAULT_FORMAT}"')
        roundtrip = f.home / "roundtrip.toml"
        roundtrip.write_text(defaults)
        f.env["ISH_CONFIG"] = str(roundtrip)
        f.run("config", "check")
        roundtrip_output = f.run("config", "show").stdout
        has(roundtrip_output, 'docker_context = "auto"', f'format = "{DEFAULT_FORMAT}"')

        for mode in ("always", "never"):
            selected = f.home / f"{mode}.toml"
            selected.write_text(defaults.replace('docker_context = "auto"',
                                                 f'docker_context = "{mode}"'))
            f.env["ISH_CONFIG"] = str(selected)
            f.run("config", "check")
            selected_show = f.run("config", "show").stdout
            has(selected_show, f'docker_context = "{mode}"', f'format = "{DEFAULT_FORMAT}"')
            roundtrip.write_text(selected_show)
            f.env["ISH_CONFIG"] = str(roundtrip)
            f.run("config", "check")
            has(f.run("config", "show").stdout,
                f'docker_context = "{mode}"', f'format = "{DEFAULT_FORMAT}"')
    finally:
        f.close()
    print("context: CLI config validation, defaults and roundtrip passed")


tech_tests()
docker_tests()
config_tests()
