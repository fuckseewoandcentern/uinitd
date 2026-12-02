# Uinitd

这是中文说明。程序默认使用英文。系统语言是中文时（`LANG` 或 `LC_MESSAGES` 以 `zh` 开头，或浏览器 `Accept-Language` 为中文），界面和提示会使用中文语言包。也可以用 `--lang zh` 或环境变量 `UINITD_LANG=zh` 强制指定。英文说明见 [README.md](README.md)。

Uinitd 盯着 systemd 的 `.service` 文件，把它们写成下面这些 init 的服务，并在源文件消失时删掉自己生成的那一份：

- OpenRC
- runit
- SysVinit
- s6
- s6-rc
- dinit
- GNU Shepherd
- finit

它也会把**自己**装成这些 init 的服务。守护进程起来之后继续做同一件事：单元新增或改动就重新生成，单元删除就把对应服务停掉并删掉。

生成出来的文件都带 `uinitd: generated` 标记。没有这个标记的文件不会被覆盖，也不会被删除。

## 页面

在仓库根目录运行：

```bash
python3 -m uinitd serve
```

浏览器打开命令行里打印的地址。默认是沙箱：示例单元放在 `var/uinitd/watch`，生成结果放在 `var/uinitd/root`，目录结构和真实系统一样。这台机器的 1 号进程如果是 systemd，程序不会去改 `/etc`。

页面上可以：

- 点开一个单元，并排看八种 init 的脚本
- 删掉源单元，确认生成的服务一起消失
- 贴一份新的单元，先预览，再写入沙箱
- 看 uinitd 自己在每种 init 下的服务文件

## 命令

```bash
python3 -m uinitd detect
python3 -m uinitd convert uinitd/examples/cache-warmer.service
python3 -m uinitd sync
python3 -m uinitd daemon
python3 -m uinitd install
python3 -m uinitd uninstall
python3 -m uinitd uninstall --purge
```

`uninstall` 只卸掉 uinitd 自己的服务。`--purge` 会连同它生成的其他服务一起删掉。

在 OpenRC、runit、s6、dinit、Shepherd、finit 或 SysVinit 真正作为 1 号进程的机器上，用 `python3 -m uinitd install --system` 把文件写进系统目录。1 号进程是 systemd 时，`--system` 会拒绝，除非同时加上 `--force-live-paths`。OpenRC 和 SysVinit 都使用 `/etc/init.d`，所以同时生成时会分别放到 `etc/openrc` 和 `etc/sysv`。只有一种目标，或者 `--system` 认出了正在运行的那一种时，才占用真正的 `/etc/init.d`。

`--live` 会在写完文件之后调用本机 init 的启动命令。默认只写文件。

## 同步规则

监听目录里的 `*.service`，以及旁边的 `单元名.service.d/*.conf`。先出现的监听目录优先。

- 具体实例（`queue-worker@mail.service`）会转换，模板（`queue-worker@.service`）会跳过
- 默认跳过 `systemd-*`、`dbus`、`getty`、`user@*` 和 `uinitd.service`，避免把 init 自己再翻译一遍
- `[Install]` 里有 `WantedBy=`，并且目录里没有 `*.wants`，就视为启用。真的 systemd 目录里则以 `*.wants` / `*.requires` 链接为准
- 源文件内容变了就重写；没变就不动文件
- 源文件没了，就删除登记过、并且带有本程序标记的生成文件和启用链接

## 翻译到哪里

| systemd | 生成结果 |
| --- | --- |
| `Type=simple` / `exec` / `idle` | 前台进程，由该 init 监督 |
| `Type=oneshot` | OpenRC / SysV 跑完即止；s6-rc 用 oneshot；dinit 用 `scripted`；finit 用 `task`；Shepherd 用 `#:one-shot?`；runit 和 s6 跑完后保持停止，`RemainAfterExit=yes` 时改为保持启动 |
| `Type=forking` | OpenRC / SysV / dinit / finit 使用 `PIDFile`。runit、s6、Shepherd 仍会生成，但脚本里会写明这不可靠 |
| `Type=notify` | finit 写 `notify:systemd`。其他 init 按普通进程监督 |
| `Restart=always` / `on-failure` / `no` | 能表达的 init 写成各自的重启策略。分不清退出码的地方会在注释里说明 |
| `User=` / `Group=` | `run-as`、`command_user`、`@user:group`，或 `setpriv` / `runuser` / `chpst` |
| `Environment=` / `EnvironmentFile=` | 直接传给支持 env 文件的 init；其余在脚本里按 `KEY=VALUE` 读入，不当成 shell 去执行 |
| `Requires=` 指向另一个已转换的单元 | 写成硬依赖 |
| `After=` / `Wants=` 指向已转换单元 | 写成排序。s6-rc 只有硬依赖，注释里会说明 |
| `network-online.target` 等 | OpenRC 用 `net`，SysV 用 `$network`，finit 用 `<net/route/default>`。dinit、s6、Shepherd 不引用可能不存在的服务名 |

这些没有对应项，只会写进警告：socket 激活、`Protect*`、`SystemCallFilter`、`DynamicUser`、大部分 cgroup 和资源限额、`WatchdogSec`、`Conflicts=`。

## 开发

需要 Python 3.11 或更高。

```bash
python3 -m pip install pytest
python3 -m pytest
```
