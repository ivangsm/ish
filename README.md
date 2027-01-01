# ish

ish brings a Git-aware prompt, history search, ranked suggestions, directory navigation, syntax highlighting, and optional plugin management to Zsh. Written in Blood, it integrates with Zsh's editor and completion system. Suggestions run locally. Git downloads any plugins you choose to install.

## Quick start

### Install a release

Download and inspect the installer, then run it to install the latest version in `~/.local/bin`.

```sh
curl -fsSLo install-ish.sh https://raw.githubusercontent.com/ivangsm/ish/v1.3.0/install.sh
less install-ish.sh
sh install-ish.sh
```

The installer supports macOS arm64 and Linux x86_64 or aarch64 with glibc or musl. It requires curl or wget, tar, and sha256sum or shasum. Set `ISH_INSTALL_DIR` to choose the executable directory or `ISH_VERSION=1.3.0` to pin a release. It checks the published archive checksum and the extracted executable's reported version before replacing the installed file. The archive and checksum come from the same release. Use only trusted distribution servers.

```sh
ish update --check
ish update
ish update --version 1.3.0
ish update --rollback
```

`--force` allows a reinstall. Starting with the 1.2 updater, a successful update keeps one previous executable and its checksum alongside the installed binary for offline rollback. Upgrades performed by older versions or by the standalone installer do not create that backup. The executable directory must be writable. Reopen existing tabs after updating or reverting. If the new program cannot run, reinstall a known version using `ISH_VERSION`.

### Build from source

Building requires Zsh, Git, `make`, and Blood 0.0.30.

From the project directory, build and install to `~/.local/bin`:

```sh
make
make install
```

### Enable Zsh integration

Ensure `~/.local/bin` is in your `PATH`, then add this line to `~/.zshrc` after initializing mise, aliases, and functions:

```zsh
eval "$(ish init zsh)"
```

Open a new terminal and run `ish version` and `ish doctor`. Keep your `compinit` configuration for Tab completion. Disable other prompt, highlighting, or suggestion integrations that compete for the same widgets or keys.

`make install` accepts `PREFIX` and `DESTDIR`. You can also copy the executable from a distribution archive into a directory on your PATH. If you already load ish with an absolute path, you can keep that initialization line. The integration defines an `ish` function when the executable is absent from PATH.

Existing tabs retain their previous integration until restarted. Version 1 uses a separate socket and ignores the legacy `/tmp/ish-$USER.sock` path. Installation leaves existing history untouched. Close or restart old sessions before cleaning events.

## Daily use

| Action | Result |
| --- | --- |
| Right arrow at the end of the line | Accept the whole suggestion |
| Alt+F, or Esc then F | Accept the next word |
| No suggestion | Preserve the key's previous action |
| Alt+N / Alt+P | Cycle through up to eight ranked suggestions without inserting one |
| `ish-jump api` or `z api` | Jump to a unique directory match |
| Alt+C, when enabled | Open the fzf directory picker |
| Ctrl+R, when enabled | Search project history, then press Ctrl+R again for global history |
| Tab | Use Zsh completion |
| Leading space or tab | Exclude the command from ish and, when suggestions are enabled, Zsh history |
| `ish-private on` / `ish-private off` | Pause or resume learning, editor communication, and Zsh history recording for this tab |
| `ish-private status` | Show the tab's privacy setting |

The prompt arrow turns red when the last command fails. Durations appear after two seconds. Alias, function, builtin, and executable resolution uses the active shell state, including PATH changes. The standalone `ish highlight` command cannot access aliases private to a Zsh process.

## Directory navigation

```zsh
ish dirs                       # local children, favorites and learned locations
ish dirs api backend --limit 5
ish dirs --local --hidden
ish dirs --pin "$HOME/src/my project"
ish dirs --pins
ish dirs --unpin "$HOME/src/my project"
ish-jump api
```

`ish dirs` prints paths for scripts. The shell function `ish-jump` changes the current directory. The shorter `z` is defined only if the name is free. A unique match or a unique exact folder name jumps directly. If several paths match, the function opens fzf when enabled and available, otherwise it lists the choices. All search terms must appear in the path. Exact directory names and favorites take priority. The results reserve space for learned destinations even when there are many local folders.

The optional picker opens with Alt+C. Enter changes directory on an empty line or a simple `cd` or `pushd` command. In a compound command the line stays editable. Alt+Enter inserts a quoted path, Ctrl+H toggles hidden directories and Esc cancels. The picker uses its own fzf options for predictable selection. Real directory changes are counted by Zsh's `chpwd` hook, separately from the number of commands run in each folder. Visits and favorites are stored in private files next to the events log, with suffixes `.dirs.visits` and `.dirs.pins`. An index under the cache directory speeds up repeated lookups.

## Configuration

Run `ish config init` to create a minimal TOML file without overwriting an existing one. The default path is `~/.config/ish/config.toml`. Use `ish config show` to see effective values and `ish config check` to validate the file. This example enables a progressive prompt and avoids a second persistent history:

```toml
[prompt]
theme = "ocean"
format = "directory git_branch git_status docker_context tools duration"
docker_context = "auto"
async = true
duration_min_ms = 2000
character = "❯"
success_color = "1;32"
error_color = "1;31"
git_cache_ms = 0
tool_budget_ms = 300

[suggest]
enabled = true
persist = false
bootstrap_history = true
repository = true
max_events = 50000
decay_days = 14
color = 8
exclude_dirs = []

[highlight]
enabled = true

[complete]
fzf = false
key = "^[c"
history = false
```

- Set `complete.fzf = true` for the directory picker and `complete.history = true` for history search. Both are optional and tested with fzf 0.77.0. Set `complete.key` using Zsh bindkey notation. The history widget starts with your current text, searches the current Git repository or directory, and inserts the selection without running it. Reopen Zsh to apply bindings.
- `suggest.color` is the Zsh foreground color index (0–255) of the unaccepted suggestion. Use Alt+N and Alt+P to cycle before accepting.
- Available themes are `default`, `minimal`, `ocean`, and `plain`. Explicit settings override the theme. Colors use numeric ANSI SGR parameters. Add `status` to the format to show the numeric exit code.
- `docker_context` is `auto` by default: Docker appears only when the current directory has a valid Docker project marker, or when it is inside a Git repository and a marker exists in that directory or an ancestor through the repository root, and the active context is non-empty and not `default`. `always` preserves v1.2.0 behavior, showing any active non-empty context other than `default` regardless of directory. `never` hides Docker without querying the context, Docker configuration, or project markers. `DOCKER_CONTEXT` takes precedence over `currentContext` in `~/.docker/config.json`. Valid markers are regular files named `Dockerfile`, `Dockerfile.*`, `*.Dockerfile`, `docker-compose.yml`, `docker-compose.yaml`, `docker-compose.*.yml`, `docker-compose.*.yaml`, `compose.yml`, `compose.yaml`, `compose.*.yml`, `compose.*.yaml`, or `.devcontainer/devcontainer.json`; wildcard portions must be non-empty, and directories with these names do not count.
- `async = true` displays the directory and duration first, then sends the complete prompt to ZLE through a background pipe. Results for finished lines are discarded. This is disabled by default. Suggestions and highlighting always use ZLE events.
- `git_cache_ms = 0` requests current Git data. Try 300 in slow repositories. Unstaged changes may take that long to appear. Changes to the index, HEAD, and local references invalidate the cache. Linked worktrees and certain Git environments query Git directly. Remove `git_status` from the format to show only the branch.
- Dart, Node, Python, Bun, Swift, and Blood versions are detected only from valid regular files (or symlinks to regular files) in the current directory; `node_modules` must be a directory. Executables on PATH, including mise shims, are respected. `tool_timeout_ms` limits each probe and `tool_budget_ms` limits their shared time budget. Filesystem reads have their own latency.
- `repository = true` groups subdirectories by Git root. Outside Git, or when disabled, the current directory is used. Run `ish daemon reload` after creating or removing a Git root to invalidate cached paths.

## History and privacy

For compatibility, `persist` and `bootstrap_history` are enabled by default. A local plaintext log at `~/.local/share/ish/events.tsv` stores the time, previous command, command, and directory. It is created with mode 0600. An auxiliary counter stores only size and entry count. The log is reduced to the configured window when it exceeds twice that size. Avoid putting secrets in command arguments. The leading-space filter does not detect every credential.

- `persist = false` learns in memory and skips reading or writing ish's event log. `bootstrap_history = false` skips importing Zsh history. With both disabled, a reload discards what was learned in memory.
- `enabled = false` or `private_mode = true` suspends daemon learning and suggestions. Zsh history is separate. Use `ish-private on` before a sensitive session to prevent that tab from recording commands in Zsh history. Starting with `private_mode = true` also enables the local privacy switch.
- The daemon reads configuration changes on the next request. Read or TOML errors suspend ish history. Open a new tab to install or remove hooks, change bindings, or change asynchronous prompt mode.
- Commands with leading whitespace are excluded. Each tab holds a context identifier that becomes invalid when configuration changes. Import matches timestamps and text in extended history. Without timestamps, duplicate counts by text are approximate.
- `ish history clean` previews counts only. `ish history clean --apply` atomically removes private or malformed rows and clears private previous-command fields. It affects only ish events. Review the preview and keep a private backup if you need the original.

### Exclude or forget a project

```toml
[suggest]
exclude_dirs = ["/absolute/path/to/private-project"]
```

Excluded paths cover their descendants and resolved symlinks. The integration suspends editor requests and Zsh recording while inside them. The command that enters a project starts in the previous directory. Prefix it with a space to keep that line private too. Open new tabs after changing exclusions so the shell hooks pick up the new paths. The daemon checks configuration changes on the next request. While any exclusions are configured, ish skips importing native Zsh history because it lacks directory information.

```zsh
ish history search "git" --limit 20
ish history search --global
ish history forget --cwd "$HOME/src/project"
ish history forget --cwd "$HOME/src/project" --apply
```

Search reads recent persisted ish events, newest first, and collapses duplicate commands. The cleanup preview prints counts only. Applying it removes events for the selected absolute directory and descendants, clears matching previous-command references, removes visits and favorites, invalidates the index and reloads the daemon. It leaves Zsh's own history intact. Native entries can reappear through bootstrap when no exclusions are configured. Use `bootstrap_history = false` to prevent reimport.

## Daemon and diagnostics

```zsh
ish doctor
ish daemon status
ish daemon reload
ish daemon stop
ish benchmark --runs 50
```

`ish doctor` reports the executable, configuration, daemon compatibility, fzf availability, and picker key bindings that replaced another widget during initialization. Start a fresh terminal if the integration is out of date. A new tab migrates a running 1.0 or 1.1 daemon on the same socket to the new protocol.

The integration starts the daemon when needed and can restart it during editing after a crash or stop. To turn off the modules, disable suggestions and highlighting and open a new session. `ish stats` rebuilds counts from persistent sources. `ish daemon status` reports the running process. The benchmark reports median and 95th-percentile microseconds for a full prompt render and, when the daemon is running, a combined request with the prefix `git `. It does not print suggestion text.

XDG paths and `ISH_CONFIG`, `ISH_HISTFILE`, `ISH_EVENTS`, `ISH_SOCKET`, `ISH_PLUGINS_CONFIG`, `ISH_PLUGINS_LOCK`, and `ISH_PLUGINS_DIR` are supported. Use absolute paths. The socket lives under `$XDG_RUNTIME_DIR/ish` or the private `ish/run` cache directory, which requires mode 0700. Use separate sockets for independent profiles.

## Optional plugins

```zsh
ish plugin add /path/to/repository --name example --source example.plugin.zsh
ish plugin install
ish plugin status
ish plugin update
ish plugin rollback
```

Git URLs and `--rev` are also supported. Install only trusted sources, since each script runs in your shell. The manifest is `~/.config/ish/plugins.toml` and the lock is `~/.local/share/ish/plugins.lock.toml`. Installation respects the pinned commit and entry script. Updates prepare separate revisions before publishing a new lock. On failure the previous lock remains active. One generation is retained for rollback, and previous revisions remain on disk. Loading checks the origin, HEAD, tracked entry file, and checkout status with Git, adding startup work per plugin. Open a new tab to load changes.

## Verification and distribution

`make test` runs checks, lint, and native tests. `make integration` uses Python 3, Zsh, Git, Unix sockets, and pseudo-terminals with isolated temporary directories. The real picker test runs when fzf is available. Linux x86_64 CI installs a pinned copy. `make package` creates an archive for the current OS and architecture in `dist/`, along with its SHA-256 checksum. It does not publish the archive.

## License

Distributed under the [MIT License](LICENSE). Copyright © 2027 Iván Salazar.
