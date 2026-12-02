# Uinitd

Uinitd watches systemd `.service` files and writes the matching service for:

- OpenRC
- runit
- SysVinit
- s6
- s6-rc
- dinit
- GNU Shepherd
- finit

It also installs **itself** as a service under each of those inits. After that it keeps watching: a new or changed unit is generated again, and deleting the source unit stops and deletes the generated service.

Generated files carry the marker `uinitd: generated`. A file without that marker is never overwritten and never deleted.

The interface and messages are English by default. On a Chinese system (`LANG` or `LC_MESSAGES` starting with `zh`, or a browser `Accept-Language` of Chinese) they switch to the Chinese language pack. Force a language with `--lang en`, `--lang zh`, or `UINITD_LANG`. The Chinese documentation is [README_CN.md](README_CN.md).

## Page

From the repository root:

```bash
python3 -m uinitd serve
```

Open the address printed by the command. The default is a sandbox: example units live in `var/uinitd/watch`, and generated files live in `var/uinitd/root` with the same layout as a real system. If pid 1 is systemd, uinitd does not modify `/etc`.

On the page you can:

- Open a unit and compare the eight init scripts
- Delete the source unit and watch the generated services disappear
- Paste a unit, preview it, then write it into the sandbox
- Inspect the service files uinitd installs for itself

## Commands

```bash
python3 -m uinitd detect
python3 -m uinitd convert uinitd/examples/cache-warmer.service
python3 -m uinitd sync
python3 -m uinitd daemon
python3 -m uinitd install
python3 -m uinitd uninstall
python3 -m uinitd uninstall --purge
```

`uninstall` removes only uinitd's own service. `--purge` also deletes every service it generated.

On a machine whose pid 1 really is OpenRC, runit, s6, dinit, Shepherd, finit, or SysVinit, `python3 -m uinitd install --system` writes into the system directories. When pid 1 is systemd, `--system` refuses unless you also pass `--force-live-paths`. OpenRC and SysVinit both use `/etc/init.d`, so generating both at once stores them under `etc/openrc` and `etc/sysv`. A single target, or `--system` when that init is the one actually running, uses the real `/etc/init.d`.

`--live` asks the running init to start or stop a service after the files are written. By default uinitd only writes files.

## Sync rules

It watches `*.service` files and the matching `name.service.d/*.conf` drop-ins. The first watch directory wins.

- A concrete instance (`queue-worker@mail.service`) is converted. A template (`queue-worker@.service`) is skipped
- `systemd-*`, `dbus`, `getty`, `user@*`, and `uinitd.service` are denied by default, so the init's own units are not translated again
- A unit with `WantedBy=` is treated as enabled when the directory has no `*.wants` entries. On a real systemd tree, `*.wants` and `*.requires` symlinks decide
- A changed source file is rewritten. An unchanged one is left alone
- When the source file is gone, generated files and enable links that this program recorded and marked are deleted

## What is translated

| systemd | Result |
| --- | --- |
| `Type=simple` / `exec` / `idle` | A foreground process supervised by that init |
| `Type=oneshot` | OpenRC and SysV run it and return. s6-rc uses an oneshot. dinit uses `scripted`. finit uses `task`. Shepherd sets `#:one-shot?`. runit and s6 stay stopped after the job, or stay up when `RemainAfterExit=yes` |
| `Type=forking` | OpenRC, SysV, dinit, and finit use `PIDFile`. runit, s6, and Shepherd still get a file, with a comment that this is unreliable |
| `Type=notify` | finit gets `notify:systemd`. The others supervise an ordinary process |
| `Restart=always` / `on-failure` / `no` | Mapped onto each init's restart setting. Where the exit code cannot be distinguished, the script says so |
| `User=` / `Group=` | `run-as`, `command_user`, `@user:group`, or `setpriv` / `runuser` / `chpst` |
| `Environment=` / `EnvironmentFile=` | Passed through where the init has env files. Otherwise the script reads `KEY=VALUE` lines and does not execute them as shell |
| `Requires=` of another converted unit | A hard dependency |
| `After=` / `Wants=` of a converted unit | Ordering. s6-rc only has hard dependencies, and the comment says so |
| `network-online.target` and similar | OpenRC uses `net`, SysV uses `$network`, finit uses `<net/route/default>`. dinit, s6, and Shepherd do not reference a service name that may not exist |

These have no equivalent and are reported as warnings: socket activation, `Protect*`, `SystemCallFilter`, `DynamicUser`, most cgroup and resource limits, `WatchdogSec`, and `Conflicts=`.

## Development

Python 3.11 or newer.

```bash
python3 -m pip install pytest
python3 -m pytest
```
