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
| ⚙️ | 安装/升级向导 | S3 API 端口、Web 控制台端口、AK/SK 一次配置，升级可保留原值 |
| 🔗 | 入口直达控制台 | 点击 DSM 图标直接打开 `http://NAS:Web端口/rustfs/console/`，不经过中间页 |
| 🔐 | 凭据安全 | AK/SK 自动随机生成，私有配置 `0600` 存放，公开 UI 零凭据泄露 |
| 🧪 | 全链路质量保障 | 安装/升级/启停/并发/ELF 校验/真实 SigV4 认证，CI 全自动验证 |
| 📦 | 双架构产物 | `x86_64` 与 `armv8` 两个 `.spk`，覆盖主流 Synology 平台 |

---

## 🗺️ 快速开始

```text
1. 获取 SPK ──► 2. 套件中心安装 ──► 3. 点击图标进入控制台
```

1. **获取 SPK**：从 [Releases](https://github.com/FunkyPantsSa/rustfs-synology/releases) 下载对应架构的 `rustfs-1.0.7-0004-synology-<架构>.spk`（或见 [从源码构建](#-从源码构建)）。
2. **安装**：DSM「套件中心」→ 手动安装，向导中设置端口与 AK/SK（留空则自动生成，见 [凭据管理](#-凭据管理)）。
3. **打开**：**DSM 主菜单 → RustFS**，浏览器直接进入 Web 控制台，登录即用。

> 💡 已有 `0001`–`0003` 旧版时直接安装新版本升级，**不要先卸载**。

---

## 📥 下载与安装

### 下载

| 架构 | 产物 | 说明 |
| --- | --- | --- |
| x86_64 | [`rustfs-1.0.7-0004-synology-x86_64.spk`](https://github.com/FunkyPantsSa/rustfs-synology/releases/download/v1.0.7/rustfs-1.0.7-0004-synology-x86_64.spk) | Synology x86-64 平台系列 |
| armv8 | [`rustfs-1.0.7-0004-synology-armv8.spk`](https://github.com/FunkyPantsSa/rustfs-synology/releases/download/v1.0.7/rustfs-1.0.7-0004-synology-armv8.spk) | ARMv8 平台系列（rtd1296 / armada37xx / rtd1619 / rtd1619b 等） |

> 不含 32 位 ARM 设备；官方平台映射见 [Synology Developer Guide](https://help.synology.com/developer-guide/appendix/platarchs.html)。

### 安装向导

安装与升级都会显示配置向导；升级时端口、AK/SK 留空即保留原值。

| 设置项 | 默认值 | 规则 |
| --- | --- | --- |
| S3 API 端口 | `9000` | `1024–65535`，两端口必须不同，未被其他服务占用 |
| Web 控制台端口 | `9001` | 同上 |
| Access Key (AK) | 留空 | 与 SK 成对填写或同时留空；至少 3 位 |
| Secret Key (SK) | 留空 | 密码框输入；至少 8 位 |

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

- 安装、升级和每次启动时，套件按**实际 Web 端口**与 **NAS 地址**（默认路由源 IP，其次主机名）自动重新生成入口配置；
- 设置 `RUSTFS_TLS_PATH` 后入口自动改用 `https://`；
- 通过 QuickConnect 或反向代理连接 DSM 时，需为 RustFS 另行配置可达的地址。

### 手动访问

浏览器直接访问 `http://NAS地址:你设置的Web端口/rustfs/console/`，用 AK/SK 登录。

### 修改配置后

调整 `rustfs.env` 中的 `RUSTFS_ADDRESS` / `RUSTFS_CONSOLE_ADDRESS` / `RUSTFS_ACCESS_KEY` / `RUSTFS_SECRET_KEY` 后**重启套件**即可同步入口端口；若 DSM 仍显示旧入口，刷新页面或重新登录。

> 技术细节：DSM 应用注册按 [Desktop Application](https://help.synology.com/developer-guide/integrate_dsm/desktopapp.html) / [Application Config](https://help.synology.com/developer-guide/integrate_dsm/config.html) 规范提供 `dsmuidir`、`dsmappname` 与 `.url`；部署时生成指向 `…/rustfs/console/` 的 `.url`，包内 `3rdparty/rustfs/index.html` 启动页仅作兜底。公开 UI 只含端口与协议，**不含 AK/SK**。

---

## 💾 数据与配置

- **数据目录**：默认 `/var/packages/rustfs/var/data`（套件持久目录）。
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
  --synology-arch x86_64 \    # ARMv8 平台用 armv8
  --version 1.0.7 \
  --revision 0004 \
  --output-dir dist
```

**质量保证**：构建前与复制后均校验完整 ELF64 头、program headers、文件边界、CPU 与可执行入口，拒绝截断文件、普通共享库、macOS 可执行文件、脚本与架构错配；支持 `ET_EXEC`、带解释器 PIE 与 `DF_1_PIE` 静态 PIE（不验证指令集/动态依赖/内核兼容性）。归档完整生成后以**同文件系统硬链接原子发布**，不覆盖既有文件，失败不留半成品。

### CI/CD 流水线

[GitHub Actions](https://github.com/FunkyPantsSa/rustfs-synology/actions) 自动完成构建 → 校验 → 真实 smoke 测试 → 发布：

- `dev` 分支推送：构建双架构 SPK 并上传 artifact（保留 14 天）；
- **`v*` tag 推送：构建、smoke 测试通过后自动发布 GitHub Release**，附带 SPK 与 SHA256SUMS；
- 支持 `workflow_dispatch` 手动指定上游版本。

---

## ⬆️ 升级

| 场景 | 行为 |
| --- | --- |
| 端口留空 | 保留原值 |
| AK/SK 同时留空 | 保留原凭据 |
| 填写新凭据 | 必须成对填写 |
| 修改端口 | 保留原绑定地址（如 `127.0.0.1` / `[::1]`） |

- 数据目录与其他自定义配置保持不变；
- 写配置前检查端口范围、两端口重复、凭据格式，拒绝非普通文件配置目标，错误信息不含凭据值；
- 采用同目录临时文件 + 原子替换；升级设置追加在文件末尾覆盖旧赋值（手动改配置请修改**最后生效**的赋值）；
- 仅当旧配置双空时才自动生成初始凭据；半配置不擅自替换，启动会提示补全。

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

> 📌 `0001` 首装写入空凭据会被启动脚本主动拒绝——这是未配置时的预期阻断，升级到 `0004` 即可。

---

## 🧪 质量保证

### 本地回归

```bash
node --test scripts/test-launcher.js      # DSM 入口跳转（真实页面脚本）
python3 scripts/test-elf.py               # ELF 结构校验
python3 scripts/test-package.py           # 套件生命周期
# 仅在 CPU 匹配的 Linux 主机运行真实二进制测试：
python3 scripts/smoke-test.py dist/rustfs-1.0.7-0004-synology-x86_64.spk
```

### 覆盖范围

- 安装/升级向导参数、端口边界与前导零冲突、凭据特殊字符转义及保留格式拒绝、无效输入不改配置
- 首次凭据生成、旧版双空配置迁移、既有凭据保留
- 子进程收到自定义端口与 AK/SK、延迟崩溃、启动前失败日志、无关 PID/参数保护
- 并发启停/部署、锁恢复、PID 登记期间可捕获信号、非普通配置目标拒绝、带空格符号链接路径
- 双架构 SPK 的向导、DSM 应用注册与完整尺寸图标
- DSM 入口跳转：IPv4/IPv6/域名、HTTPS DSM、TLS 控制台、端口升级同步、缓存与错误状态
- 部署后入口 `.url` 直达实际控制台端口与 NAS 地址、不含凭据；非法端口不发布、无临时文件残留
- ELF 专项：截断、越界、架构与入口、PIE/共享库区分、复制期间输入变化、归档失败与发布竞态

> 生命周期测试需要 C 编译器（构建 daemon 与 `flock` 夹具）；页面脚本测试需要 Node.js 18+。

### CI 真实环境验证

GitHub Actions 在原生 x86_64 / ARM64 Linux runner 上构建并解包 SPK，验证启动、S3 HTTP 就绪、控制台健康与页面端点、**真实 SigV4 ListBuckets 认证**、**Web 控制台 STS 登录**（含错误 SK 拒绝）、留空升级保留配置、升级后端口/凭据/入口同步；全部通过后才发布产物。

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

- [RustFS](https://github.com/rustfs/rustfs) —— 上游项目与官方二进制
- [Synology Developer Guide](https://help.synology.com/developer-guide/) —— DSM 套件与桌面应用集成规范
- 所有贡献者与测试者 ❤️
