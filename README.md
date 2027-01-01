# ish

ish brings a Git-aware prompt, history-based suggestions, syntax highlighting, and optional plugin management to Zsh. Written in Blood, it integrates with Zsh's editor and completion system. Suggestions run locally. Git downloads any plugins you choose to install.

## Quick start

Building requires Zsh, Git, `make`, and Blood. The project has been tested on Apple Silicon macOS with Zsh 5.9 and Blood 0.0.30.

From the project directory, build and install to `~/.local/bin`:

```sh
make
make install
```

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
| Tab | Use Zsh completion |
| Leading space or tab | Exclude the command from ish and, when suggestions are enabled, Zsh history |
| `ish-private on` / `ish-private off` | Pause or resume learning, editor communication, and Zsh history recording for this tab |
| `ish-private status` | Show the tab's privacy setting |

The prompt arrow turns red when the last command fails. Durations appear after two seconds. Alias, function, builtin, and executable resolution uses the active shell state, including PATH changes. The standalone `ish highlight` command cannot access aliases private to a Zsh process.

## Configuration

Run `ish config init` to create a minimal TOML file without overwriting an existing one. The default path is `~/.config/ish/config.toml`. Use `ish config show` to see effective values and `ish config check` to validate the file. This example enables a progressive prompt and avoids a second persistent history:

```toml
[prompt]
theme = "ocean"
format = "directory git_branch git_status docker_context tools duration"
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

[highlight]
enabled = true
```

- Available themes are `default`, `minimal`, `ocean`, and `plain`. Explicit settings override the theme. Colors use numeric ANSI SGR parameters. Add `status` to the format to show the numeric exit code.
- `async = true` displays the directory and duration first, then sends the complete prompt to ZLE through a background pipe. Results for finished lines are discarded. This is disabled by default. Suggestions and highlighting always use ZLE events.
- `git_cache_ms = 0` requests current Git data. Try 300 in slow repositories. Unstaged changes may take that long to appear. Changes to the index, HEAD, and local references invalidate the cache. Linked worktrees and certain Git environments query Git directly. Remove `git_status` from the format to show only the branch.
- Dart, Node, Python, Bun, Swift, and Blood versions are detected from files in the current directory. Executables on PATH, including mise shims, are respected. `tool_timeout_ms` limits each probe and `tool_budget_ms` limits their shared time budget. Filesystem reads have their own latency.
- `repository = true` groups subdirectories by Git root. Outside Git, or when disabled, the current directory is used. Run `ish daemon reload` after creating or removing a Git root to invalidate cached paths.

## History and privacy

For compatibility, `persist` and `bootstrap_history` are enabled by default. A local plaintext log at `~/.local/share/ish/events.tsv` stores the time, previous command, command, and directory. It is created with mode 0600. An auxiliary counter stores only size and entry count. The log is reduced to the configured window when it exceeds twice that size. Avoid putting secrets in command arguments. The leading-space filter does not detect every credential.

- `persist = false` learns in memory and skips reading or writing ish's event log. `bootstrap_history = false` skips importing Zsh history. With both disabled, a reload discards what was learned in memory.
- `enabled = false` or `private_mode = true` suspends daemon learning and suggestions. Zsh history is separate. Use `ish-private on` before a sensitive session to prevent that tab from recording commands in Zsh history. Starting with `private_mode = true` also enables the local privacy switch.
- The daemon reads configuration changes on the next request. Read or TOML errors suspend ish history. Open a new tab to install or remove hooks, change bindings, or change asynchronous prompt mode.
- Commands with leading whitespace are excluded. Each tab holds a context identifier that becomes invalid when configuration changes. Import matches timestamps and text in extended history. Without timestamps, duplicate counts by text are approximate.
- `ish history clean` previews counts only. `ish history clean --apply` atomically removes private or malformed rows and clears private previous-command fields. It affects only ish events. Review the preview and keep a private backup if you need the original.

## Daemon and diagnostics

```zsh
ish doctor
ish daemon status
ish daemon reload
ish daemon stop
ish benchmark --runs 50
```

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

`make test` runs checks, lint, and native tests. `make integration` uses Python 3, Zsh, Git, Unix sockets, and pseudo-terminals with isolated temporary directories. `make package` creates an archive for the current OS and architecture in `dist/`, along with its SHA-256 checksum. It does not publish the archive.

## License

Distributed under the [MIT License](LICENSE). Copyright © 2027 Iván Salazar.
