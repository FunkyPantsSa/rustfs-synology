# RustFS Synology SPK

从 RustFS 官方 Linux 二进制生成 DSM 7 原生 `.spk`，目前输出两种独立架构包：

- `x86_64`：Synology x86-64 平台系列。
- `armv8`：Synology ARMv8 平台系列（如 rtd1296、armada37xx、rtd1619、rtd1619b）。不包含 32 位 ARM 设备。

官方平台映射见 [Synology Developer Guide](https://help.synology.com/developer-guide/appendix/platarchs.html)。RustFS 上游 1.0.7 发布页提供 x86_64 与 aarch64 的 Linux musl 压缩包；CI 对压缩包校验 SHA-256 后再打包。

## GitHub Actions

`.github/workflows/build-spk.yml` 在 `dev` 分支有推送时构建，并将两个 `.spk` 分别作为 Actions artifact 上传（保留 14 天）。也可在 Actions 页面手动运行，指定 RustFS 稳定版版本号（默认 `1.0.7`）。

输出文件名：

```text
rustfs-1.0.7-0004-synology-x86_64.spk
rustfs-1.0.7-0004-synology-armv8.spk
```

## 本地打包已有二进制

二进制必须是 Linux ELF 且与目标 CPU 架构匹配；建议使用 RustFS 官方 musl 构建。

```bash
chmod +x ./rustfs
./scripts/build-spk.sh \
  --binary ./rustfs \
  --synology-arch x86_64 \
  --version 1.0.7 \
  --revision 0004 \
  --output-dir dist
```

ARM64 版本使用 `--synology-arch armv8`。打包需要 Bash、Python 3 和 tar；Python 仅用于构建和测试，NAS 运行时不需要。构建前及复制后都校验完整 ELF64 头、program headers、文件边界、CPU 和可执行入口，拒绝截断文件、普通共享库、macOS 可执行文件、脚本和架构错配；支持 ET_EXEC、带解释器的 PIE 以及标记为 `DF_1_PIE` 的静态 PIE。此结构校验不验证指令集、动态依赖或目标 NAS 的 CPU/内核兼容性。归档完整生成后通过同文件系统硬链接原子发布，不覆盖既有文件；输出文件系统需支持硬链接，失败不会留下同名半成品。CI 会自动下载并校验上游 release binary。套件修订号默认 `0004`，与上游版本分别管理，可直接升级已安装的 `1.0.7-0001` / `0002` / `0003`。SPK 包含安装与升级配置向导、RustFS 官方套件图标和 DSM 应用图标（16–256 px）。套件修订号会显示在套件中心，请安装最新的 `0004` 包；旧的 `0002` 产物没有配置向导，`0003` 产物没有 DSM 应用入口。图标来源及许可见 [assets/README.md](assets/README.md)。

## 安装与首次配置

1. 在 DSM「套件中心」中手动安装对应架构的 `.spk`。已有 `0001` / `0002` / `0003` 时直接安装 `0004` 升级，不要先卸载。安装和升级都会显示配置向导；升级时端口、AK/SK 留空即保留原值。
2. 安装向导中可直接修改 **S3 API 端口**（默认 `9000`）、**Web 控制台端口**（默认 `9001`）、**Access Key (AK)** 和 **Secret Key (SK)**。端口范围为 `1024–65535`，两个端口必须不同，请选择未被其他服务占用的端口。AK/SK 必须同时填写或同时留空；AK 至少 3 位、SK 至少 8 位，支持可打印 ASCII 字符（包括引号和 `$` 等符号），不可使用公开默认值 `rustfsadmin`。AK 不能含 `/`，也不能以 RustFS 认证保留的 `keystone:` 开头。SK 使用密码框输入。
3. AK/SK 均留空时，首次安装自动生成独立随机的 AK（20 位十六进制）和 SK（40 位十六进制）。配置保存在 `/var/packages/rustfs/var/rustfs.env`，权限为 `0600`。通过 SSH 运行下面的命令可读取自己的登录凭据，不要将输出发到公开渠道。
4. 默认数据目录是套件持久目录 `/var/packages/rustfs/var/data`。如需自定义 `RUSTFS_VOLUMES`，确保该目录已创建并且 `rustfs` 套件用户可写。重要数据请放到有备份策略的共享目录，并在卸载或升级前备份。
5. 安装后在 **DSM 主菜单 → RustFS** 或 **套件中心 → RustFS → 打开** 进入控制台。需要桌面图标时，从主菜单将 RustFS 拖到桌面（或右键添加快捷方式）。DSM 入口直接打开 `http://NAS地址:你设置的Web端口/rustfs/console/`，不再经过 DSM 5000 端口的中间页面：安装、升级和每次启动时，套件都会按实际 Web 端口和 NAS 地址（优先默认路由源 IP，其次 NAS 主机名）重新生成入口配置；设置非空的 `RUSTFS_TLS_PATH` 时入口自动改用 HTTPS。也可直接访问 `http://NAS地址:你设置的Web端口/rustfs/console/`，以设置的 AK/SK 登录。通过配置文件中的 `RUSTFS_ADDRESS`、`RUSTFS_CONSOLE_ADDRESS`、`RUSTFS_ACCESS_KEY`、`RUSTFS_SECRET_KEY` 调整设置后，重启套件即可同步入口端口；若 DSM 仍显示旧入口，刷新页面或重新登录即可。
6. 从套件中心启停服务。启动脚本在套件 `var` 目录运行进程，默认观察 5 秒持续存活；这不是 HTTP 就绪保证。启动前错误和程序输出均写入 `/var/packages/rustfs/var/logs/rustfs.log`（日志目录本身不可写时，错误写入 DSM 套件日志）。

DSM 应用注册按 [Synology Desktop Application](https://help.synology.com/developer-guide/integrate_dsm/desktopapp.html) 和 [Application Config](https://help.synology.com/developer-guide/integrate_dsm/config.html) 提供 `dsmuidir`、`dsmappname` 与 `.url` 应用配置；部署时按实际 Web 端口和 NAS 地址生成指向 `…/rustfs/console/` 的 `.url`，包内 `3rdparty/rustfs/index.html` 启动页仅作兜底（浏览器按当前连接主机名解析，端口读取自动生成的 `console-settings.js`）。公开 UI 只包含端口和协议，不包含 AK/SK；私有 `rustfs.env` 不放入 Web 目录。注册会创建主菜单入口，用户的桌面快捷方式按 DSM 的个人桌面设置添加。入口要求浏览器能直接访问对应端口；通过 QuickConnect 或反向代理连接 DSM 时，仍需为 RustFS 另行配置可达的地址。

部署配置更新与启停共用 `flock` 串行执行，避免并发配置覆盖、重复启动或在启动途中交错停止；取得锁后重新读取、校验并提交配置，进程身份按系统报告的可执行文件路径核验。DSM 的 `flock` 依赖可参照 [Synology 官方套件脚本示例](https://help.synology.com/developer-guide/synology_package/script_env_var.html)，缺少该命令时脚本会明确报错。macOS 本地回归支持系统自带的 `shlock`。

启动期间的 HUP/INT/TERM 会在进程创建与 PID 登记之间延迟处理，避免留下无法由 `stop` 管理的进程。`SIGKILL` 不会执行 shell 的退出处理；在创建进程与写入 PID 的极短窗口强杀启动脚本，仍可能留下未登记进程。当前实现不提供这个不可捕获信号窗口的原子性保证。

AK 的 `/` 限制见 [RustFS 凭据说明](https://docs.rustfs.com/en/operations/credentials)；`keystone:` 保留前缀由 [RustFS 1.0.7 的查钥逻辑](https://github.com/rustfs/rustfs/blob/1.0.7/rustfs/src/auth.rs#L194) 决定。空格、逗号和引号在该版本的服务端 SigV4 解析中会保留，但各第三方客户端的输入和签名行为仍需分别确认。

```bash
sudo cat /var/packages/rustfs/var/rustfs.env
```

升级向导也可以修改端口和 AK/SK：端口分别留空则保留原值，AK/SK 同时留空则保留原凭据，填写新凭据时必须成对填写。修改端口会保留原绑定地址（如 `127.0.0.1` / `[::1]`）；数据目录和其他自定义配置保持不变。部署脚本会在写配置前检查端口范围、API/Web 端口重复以及凭据格式，拒绝配置路径误建为目录等非普通文件目标，错误信息不包含凭据值。配置采用同目录临时文件和原子替换，升级设置追加在文件末尾以覆盖旧赋值；手动改配置时请修改最后生效的赋值，旧赋值可能仍保留在这个私有文件内。

只有旧版配置中两个凭据都为空时，升级才自动生成初始凭据。若旧配置只填写了一项，留空升级不会擅自替换，启动会明确提示补全；可在升级向导中填写完整的新 AK/SK。

## 启动失败诊断

`0001` 在首装时写入两个空凭据，随后启动脚本主动拒绝启动。这是未手动配置时确定会触发的阻断；仅凭 DSM 的 `System failed to start [RustFS]` 通知，不能判定 NAS 上那次失败是否只有这个原因。

升级 `0004` 后若仍无法启动，通过 SSH 运行：

```bash
sudo /var/packages/rustfs/scripts/start-stop-status diagnose
sudo tail -n 80 /var/log/packages/rustfs.log
```

第一条命令输出运行身份、系统架构、文件权限、二进制版本、进程状态及末尾服务日志，不输出配置文件内容。分享日志前仍应检查程序输出中是否有敏感信息。请同时提供 NAS 型号和 DSM 版本；需要据此区分配置权限、数据路径权限、端口冲突与 CPU/内核兼容性。不要直接修改为 root 运行或将目录权限设为 `777`。

## 验证

```bash
node --test scripts/test-launcher.js
python3 scripts/test-elf.py
python3 scripts/test-package.py
# 仅在 CPU 匹配的 Linux 主机运行真实二进制测试：
python3 scripts/smoke-test.py dist/rustfs-1.0.7-0004-synology-x86_64.spk
```

回归测试覆盖安装/升级向导参数、端口边界和前导零冲突、凭据特殊字符转义及保留格式拒绝、无效输入不改配置、首次凭据生成、旧版双空配置迁移、既有凭据保留、实际子进程收到自定义端口及 AK/SK、延迟崩溃、启动前失败日志、无关 PID/参数保护、并发启停/部署、锁恢复、PID 登记期间的可捕获信号、非普通配置目标拒绝、带空格的符号链接路径，以及两种架构 SPK 中的向导、DSM 应用注册和完整尺寸图标。跳转测试直接执行真实页面脚本，验证 IPv4/IPv6/域名、HTTPS DSM、TLS 控制台、端口升级同步、缓存和错误状态；另验证安装/升级/重启后生成的 DSM 入口 `.url` 直接指向实际 Web 控制台端口和 NAS 地址、不含凭据，且非法端口不会发布或残留临时文件。ELF 专项回归还覆盖截断、越界、架构和入口、PIE/共享库区分、复制期间输入变化、归档失败与发布竞态。生命周期测试需要 C 编译器，用于构建原生 daemon 和缺少 `flock` 时的锁测试夹具；页面脚本测试需要 Node.js 18+，无需 npm 依赖。

GitHub Actions 分别在原生 x86_64 / ARM64 Linux runner 上构建，然后从生成的 SPK 解包，通过向导环境变量设置自定义端口及含空格、逗号、引号和 `$` 的 AK/SK，验证启动、S3 HTTP 就绪端点、控制台健康及页面端点、真实 SigV4 ListBuckets 认证、Web 控制台 STS 登录（两者均含错误 SK 拒绝）、留空升级保留配置、升级后修改端口/凭据及入口同步；通过后才上传产物。macOS 本地回归使用测试夹具，真实 smoke 可在匹配架构的 Linux 主机或 Linux 容器中运行。Linux 测试仍不能替代真实 DSM 的向导渲染、主菜单展示和权限验证。

该套件将 RustFS 服务限制为 DSM 套件专用用户运行。安装和运行仍需在实际 NAS 上验证，特别是目标机 CPU 架构、DSM 版本、目录权限、端口占用和网络访问策略。不要把管理端口直接暴露到公网。
