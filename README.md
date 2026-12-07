# 🚀 RustFS Synology SPK

> 在 Synology NAS 上以 **原生 DSM 7 套件**方式运行 [RustFS](https://github.com/rustfs/rustfs) —— 一款轻量、高性能的 **S3 兼容对象存储**，开箱即用。

[![Release](https://img.shields.io/github/v/release/FunkyPantsSa/rustfs-synology?label=Release&color=2ea44f)](https://github.com/FunkyPantsSa/rustfs-synology/releases/latest)
[![CI](https://img.shields.io/github/actions/workflow/status/FunkyPantsSa/rustfs-synology/build-spk.yml?branch=dev&label=CI%20Build)](https://github.com/FunkyPantsSa/rustfs-synology/actions)
[![RustFS](https://img.shields.io/badge/RustFS-1.0.7-orange)](https://github.com/rustfs/rustfs/releases)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](assets/LICENSE.apache-2.0)
[![Platform](https://img.shields.io/badge/platform-DSM%207.0%2B-important)](https://www.synology.com)
[![Arch](https://img.shields.io/badge/arch-x86__64%20%7C%20ARMv8-6f42c1)](https://help.synology.com/developer-guide/appendix/platarchs.html)

---

## ✨ 特性一览

| | 特性 | 说明 |
| --- | --- | --- |
| 🖥️ | 原生 DSM 7 套件 | 按架构独立打包，通过套件中心安装，无需 Docker |
| 🚀 | 单文件静态二进制 | RustFS 官方 musl 构建，启动快、内存占用低 |
| ⚙️ | 首装配置 | 可指定数据目录、迁移旧版单盘数据，预填 S3 API `30900`、Web 控制台 `30901` |
| 🔗 | 入口直达控制台 | 点击 DSM 图标直接打开 `http://NAS:Web端口/rustfs/console/`，不经过中间页 |
| 🔐 | 凭据安全 | AK/SK 自动随机生成，私有配置 `0600` 存放，公开 UI 零凭据泄露 |
| 🧪 | 全链路质量保障 | 安装/升级/启停/并发/ELF 校验/真实 SigV4 认证，CI 全自动验证 |
| 📦 | 双架构产物 | `x86_64` 与 `armv8` 两个 `.spk`，覆盖主流 Synology 平台 |

---

## 🗺️ 快速开始

```text
1. 获取 SPK ──► 2. 套件中心安装 ──► 3. 点击图标进入控制台
```

1. **获取 SPK**：从 [Releases](https://github.com/FunkyPantsSa/rustfs-synology/releases) 下载对应架构的 `rustfs-<上游版本>-<YYYYMMDD>-rNN-synology-<架构>.spk`（或见 [从源码构建](#-从源码构建)）。较早的发布没有 `rNN` 后缀。
2. **安装**：DSM「套件中心」→ 手动安装，在向导中查看数据目录并确认端口。AK/SK 成对留空时自动生成，见 [凭据管理](#-凭据管理)。
3. **打开**：**DSM 主菜单 → RustFS**，浏览器直接进入 Web 控制台，登录即用。

> 已有 `0001`–`0004` 旧版时，直接用新版 SPK 覆盖升级即可。

---

## 📥 下载与安装

### 下载

| 架构 | 产物 | 说明 |
| --- | --- | --- |
| x86_64 | `rustfs-<上游版本>-<YYYYMMDD>-rNN-synology-x86_64.spk` | Synology x86-64 平台系列 |
| armv8 | `rustfs-<上游版本>-<YYYYMMDD>-rNN-synology-armv8.spk` | ARMv8 平台系列（rtd1296 / armada37xx / rtd1619 / rtd1619b 等） |

> 不含 32 位 ARM 设备；官方平台映射见 [Synology Developer Guide](https://help.synology.com/developer-guide/appendix/platarchs.html)。

### 安装向导

首次安装显示配置向导。升级沿用现有配置，跳过端口和 AK/SK 输入。

| 设置项 | 默认值 | 规则 |
| --- | --- | --- |
| 数据保存目录 | 套件持久目录 | 可填写 NAS 上已创建的空目录，如 `/volume2/RustFS/data`。给 `rustfs` 套件用户读写权限。目标路径不能含空白字符和花括号 |
| 旧数据目录 | 留空 | 填写后迁移已停止的旧版单盘 RustFS 数据，详见 [重装时迁移数据](#重装时迁移数据) |
| S3 API 端口 | `30900` | `1024–65535`，两端口必须不同，未被其他服务占用 |
| Web 控制台端口 | `30901` | 同上 |
| Access Key (AK) | 留空 | 与 SK 成对填写或同时留空；至少 3 位 |
| Secret Key (SK) | 留空 | 密码框输入；至少 8 位 |

向导会显示默认数据目录。DSM 已提供所选卷时，显示完整路径（例如 `/volume1/@appdata/rustfs/data`）。其他情况下显示同一目录的固定入口 `/var/packages/rustfs/var/data`。

套件中心将开发者显示为 `rustfs`，开发者链接指向 [本套件仓库](https://github.com/FunkyPantsSa/rustfs-synology)。套件说明显示 `RustFS YYYYMMDD`、上游 `rustfs/rustfs` 及两个项目的仓库地址。DSM 的安装版本使用 `上游版本-YYYYMMDDNN`，末尾两位区分当天的多次构建。例如 `1.0.7-2026120701` 可以覆盖升级 `1.0.7-20261207`。安装位置栏显示 DSM 为套件分配的存储空间，RustFS 的对象保存目录以安装向导或 `rustfs.env` 为准。 [DSM INFO 版本规范](https://help.synology.com/developer-guide/synology_package/INFO_necessary_fields.html)

---

## 🔐 凭据管理

| 规则 | 说明 |
| --- | --- |
| 成对填写 | AK/SK 必须同时填写或同时留空 |
| AK | ≥ 3 位，可打印 ASCII，不含 `/`，不以 `keystone:` 开头，不可为 `rustfsadmin` |
| SK | ≥ 8 位，可打印 ASCII，不可为 `rustfsadmin` |
| 自动生成 | 均留空时首次安装自动生成随机 AK（20 位 hex）/ SK（40 位 hex） |

配置保存在 `/var/packages/rustfs/var/rustfs.env`（权限 `0600`）。SSH 查看自己的凭据：

```bash
sudo cat /var/packages/rustfs/var/rustfs.env
```

> ⚠️ 不要将输出发到公开渠道。

- AK 的 `/` 限制见 [RustFS 凭据说明](https://docs.rustfs.com/en/operations/credentials)；`keystone:` 保留前缀由 [RustFS 1.0.7 查钥逻辑](https://github.com/rustfs/rustfs/blob/1.0.7/rustfs/src/auth.rs#L194) 决定。
- 空格、逗号和引号在该版本服务端 SigV4 解析中会保留；各第三方客户端的输入与签名行为需分别确认。

---

## 🖥️ 访问控制台

### DSM 入口（直达）

安装后从 **DSM 主菜单 → RustFS** 或 **套件中心 → RustFS → 打开** 进入；需要桌面图标时把 RustFS 拖到桌面即可。

DSM 入口**直接打开**控制台，不经过 DSM 5000 端口的中间页面：

```text
http://NAS地址:你设置的Web端口/rustfs/console/
```

- 安装、升级和启动时，套件从 `rustfs.env` 读取 Web 端口并生成入口。NAS 地址优先使用默认路由的源 IP（IPv4 优先），再回退到主机名。
- 通过 QuickConnect 或反向代理连接 DSM 时，可在 `rustfs.env` 设置 `RUSTFS_DSM_CONSOLE_HOST` 为浏览器可访问的主机名或 IP。反向代理的证书和端口按对应代理配置管理。

### 手动访问

首装默认访问 `http://NAS地址:30901/rustfs/console/`，用 AK/SK 登录。现有安装使用已经配置的 Web 端口。

### 修改配置后

调整 `rustfs.env` 中的 `RUSTFS_ADDRESS` / `RUSTFS_CONSOLE_ADDRESS` / `RUSTFS_ACCESS_KEY` / `RUSTFS_SECRET_KEY` 后**重启套件**即可同步入口端口；若 DSM 仍显示旧入口，刷新页面或重新登录。

> 技术细节：DSM 应用注册按 [Desktop Application](https://help.synology.com/developer-guide/integrate_dsm/desktopapp.html) / [Application Config](https://help.synology.com/developer-guide/integrate_dsm/config.html) 规范提供 `dsmuidir`、`dsmappname` 与 `.url`。包内 `3rdparty/rustfs/index.html` 启动页用于兜底，发布的入口信息仅包含协议、端口和主机地址。

### 安装后启用 RustFS 自带 HTTPS

首次安装默认使用 HTTP。TLS 在安装后手动配置，RustFS 会把 TLS 同时用于 S3 API 和 Web 控制台。 [RustFS TLS 配置](https://docs.rustfs.com/en/integration/tls-configured)

1. 准备 PEM 格式的服务器证书和匹配的私钥，分别命名为 `rustfs_cert.pem` 和 `rustfs_key.pem`。放在同一持久目录，确保 `rustfs` 套件用户可以读取，私钥只向需要访问的账户开放。
2. 通过 SSH 编辑 `/var/packages/rustfs/var/rustfs.env`，例如填入下列配置。把路径和主机名换成 NAS 上的实际值，主机名需要能解析到 NAS 并被证书的 SAN 覆盖。

   ```sh
   RUSTFS_TLS_PATH='/var/packages/rustfs/var/certs'
   RUSTFS_DSM_CONSOLE_HOST='nas.example.com'
   ```

3. 在套件中心重启 RustFS。入口会使用 `https://`，例如 `https://nas.example.com:30901/rustfs/console/`。使用自签证书时，访问设备需要信任相应证书。

---

## 💾 数据与配置

- **数据目录**：默认 `/var/packages/rustfs/var/data`，通常指向 `/volumeN/@appdata/rustfs/data`。安装后可用 `sudo readlink -f /var/packages/rustfs/var/data` 查看实际路径。 [DSM 套件文件系统](https://help.synology.com/developer-guide/integrate_dsm/fhs.html)
- **自定义 `RUSTFS_VOLUMES`**：确保目标目录已创建且 `rustfs` 套件用户可写。
- 重要数据请放在有备份策略的共享目录，卸载/升级前先备份。
- **服务与日志**：套件中心启停；启动观察 5 秒存活（非 HTTP 就绪保证）；日志写入 `/var/packages/rustfs/var/logs/rustfs.log`（不可写时写入 DSM 套件日志）。

---

## 🛠️ 从源码构建

### 前置条件

| 要求 | 说明 |
| --- | --- |
| 二进制 | Linux ELF 且与目标 CPU 架构匹配；推荐 RustFS 官方 musl 构建 |
| 工具 | Bash、Python 3、tar（Python 仅用于构建与测试，NAS 运行不需要） |

### 本地打包

```bash
chmod +x ./rustfs
./scripts/build-spk.sh \
  --binary ./rustfs \
  --synology-arch x86_64 \
  --version 1.0.7 \
  --output-dir dist
```

ARMv8 平台使用 `--synology-arch armv8`。默认按北京时间生成打包日期，构建序号默认为 `01`。复现指定版本时可传入 `--build-date YYYYMMDD --build-sequence NN`。

**质量保证**：构建前与复制后均校验完整 ELF64 头、program headers、文件边界、CPU 与可执行入口，拒绝截断文件、普通共享库、macOS 可执行文件、脚本与架构错配；支持 `ET_EXEC`、带解释器 PIE 与 `DF_1_PIE` 静态 PIE（不验证指令集/动态依赖/内核兼容性）。归档完整生成后以**同文件系统硬链接原子发布**，不覆盖既有文件，失败不留半成品。

### CI/CD 流水线

[GitHub Actions](https://github.com/FunkyPantsSa/rustfs-synology/actions) 自动完成构建 → 校验 → 真实 smoke 测试 → 发布：

- `dev` 分支推送：构建双架构 SPK 并上传 artifact（保留 14 天）；
- **`vX.Y.Z-YYYYMMDD-rNN` tag 推送**：以 `X.Y.Z` 下载上游二进制，以日期和序号生成 DSM 版本和文件名。双架构验证通过后发布 GitHub 预发行版，附带 SPK 与 SHA256SUMS；
- 支持 `workflow_dispatch` 手动指定上游版本。

---

## ⬆️ 升级

将新 SPK 直接安装到已有的 RustFS 套件。升级沿用已保存的端口、AK/SK、数据目录和 TLS 配置。修改这些设置时，编辑 `rustfs.env` 中最后生效的赋值并重启套件。

旧版 AK 和 SK 都为空时，升级会补齐一组随机初始凭据。已有其中一项时，启动会提示补齐另一项。

### 重装时迁移数据

原地升级直接读取原目录。迁移适用于在新安装或重装时，把已停止的旧版单盘 RustFS 数据复制到另一个目录。

1. 停止旧 RustFS 服务。确认源目录是旧配置 `RUSTFS_VOLUMES` 指向的单盘目录，并包含 `.rustfs.sys/format.json`。旧配置留空时，默认源目录为 `/var/packages/rustfs/var/data`。如果重装会替换旧目录，先将完整数据备份到一个独立目录，再用备份作为源。
2. 准备一个空间充足的空目标目录，给 `rustfs` 套件用户源目录读取权限和目标目录读写权限。源目录和目标目录须分开，且不能互相包含。
3. 在首装向导填写「数据保存目录」和「旧数据目录」。套件会复制对象文件和系统元数据、校验目标内容，再启用目标目录。源数据会保留。传输中断时可继续用同一对目录重试。

迁移的是数据目录。重装的端口和根 AK/SK 按向导或保留的套件配置生效。依赖外部 KMS 或其他外部配置的对象，重装时需要保留相应设置。多盘、分布式及跨产品迁移需要按其对应流程处理。

---

## 🔧 故障排查

**无法启动时**，SSH 执行：

```bash
sudo /var/packages/rustfs/scripts/start-stop-status diagnose
sudo tail -n 80 /var/log/packages/rustfs.log
```

- `diagnose` 输出运行身份、系统架构、文件权限、二进制版本、进程状态与末尾服务日志（**不含配置内容**）；
- 分享日志前检查敏感信息；请同时提供 **NAS 型号与 DSM 版本**；
- ⚠️ 不要改为 root 运行，也不要把目录权限设为 `777`。

> `0001` 曾写入空凭据，直接覆盖升级即可触发凭据补齐。

---

## 🧪 质量保证

### 本地回归

```bash
node --test scripts/test-launcher.js      # DSM 入口跳转（真实页面脚本）
python3 scripts/test-elf.py               # ELF 结构校验
python3 scripts/test-package.py           # 套件生命周期
# 仅在 CPU 匹配的 Linux 主机运行真实二进制测试：
python3 scripts/smoke-test.py dist/*-synology-x86_64.spk
```

### 覆盖范围

- 首装向导的目录选择、端口默认值和凭据验证，以及 DSM 升级中的配置与数据保留
- 旧数据迁移的文件校验、失败恢复、源目录保留以及非空目标保护
- 首次凭据生成、旧版双空配置迁移、既有凭据保留
- 子进程收到自定义端口与 AK/SK、延迟崩溃、启动前失败日志、无关 PID/参数保护
- 并发启停/部署、锁恢复、PID 登记期间可捕获信号、非普通配置目标拒绝、带空格符号链接路径
- 双架构 SPK 的向导、DSM 应用注册与完整尺寸图标
- DSM 入口跳转：IPv4/IPv6/域名、HTTPS DSM、TLS 控制台、端口升级同步、缓存与错误状态
- 部署后入口 `.url` 直达实际控制台端口与 NAS 地址、不含凭据；非法端口不发布、无临时文件残留
- ELF 专项：截断、越界、架构与入口、PIE/共享库区分、复制期间输入变化、归档失败与发布竞态

> 生命周期测试需要 C 编译器（构建 daemon 与 `flock` 夹具）；页面脚本测试需要 Node.js 18+。

### CI 真实环境验证

GitHub Actions 在原生 x86_64 / ARM64 Linux runner 上构建并解包 SPK，验证启动、S3 和控制台健康、**真实 SigV4 认证**、**Web 控制台 STS 登录**（含错误 SK 拒绝），并读取同一个 S3 对象来验证原地升级和重装迁移。全部通过后才发布产物。

---

## 🛡️ 安全说明

- 服务以 DSM 套件专用用户 `rustfs` 运行，最小权限原则；
- 凭据存放于 `0600` 私有配置，公开 Web UI 零凭据；
- 安装与运行需在实际 NAS 上验证（CPU 架构、DSM 版本、目录权限、端口占用、网络策略）；
- ⚠️ **不要把管理端口直接暴露到公网。**

---

## 📄 许可证

本项目基于 [Apache License 2.0](assets/LICENSE.apache-2.0) 发布。

## 🙏 致谢

- [rustfs/rustfs](https://github.com/rustfs/rustfs) —— 上游项目与官方二进制
- [FunkyPantsSa/rustfs-synology](https://github.com/FunkyPantsSa/rustfs-synology) —— DSM 套件仓库
- [Synology Developer Guide](https://help.synology.com/developer-guide/) —— DSM 套件与桌面应用集成规范
- 所有贡献者与测试者 ❤️
