# RustFS Synology SPK

从 RustFS 官方 Linux 二进制生成 DSM 7 原生 `.spk`，目前输出两种独立架构包：

- `x86_64`：Synology x86-64 平台系列。
- `armv8`：Synology ARMv8 平台系列（如 rtd1296、armada37xx、rtd1619、rtd1619b）。不包含 32 位 ARM 设备。

官方平台映射见 [Synology Developer Guide](https://help.synology.com/developer-guide/appendix/platarchs.html)。RustFS 上游 1.0.7 发布页提供 x86_64 与 aarch64 的 Linux musl 压缩包；CI 对压缩包校验 SHA-256 后再打包。

## GitHub Actions

`.github/workflows/build-spk.yml` 在 `dev` 分支有推送时构建，并将两个 `.spk` 分别作为 Actions artifact 上传（保留 14 天）。也可在 Actions 页面手动运行，指定 RustFS 稳定版版本号（默认 `1.0.7`）。

输出文件名：

```text
rustfs-1.0.7-0002-synology-x86_64.spk
rustfs-1.0.7-0002-synology-armv8.spk
```

## 本地打包已有二进制

二进制必须是 Linux ELF 且与目标 CPU 架构匹配；建议使用 RustFS 官方 musl 构建。

```bash
chmod +x ./rustfs
./scripts/build-spk.sh \
  --binary ./rustfs \
  --synology-arch x86_64 \
  --version 1.0.7 \
  --revision 0002 \
  --output-dir dist
```

ARM64 版本使用 `--synology-arch armv8`。打包前检查 ELF 类型、位数、字节序和 CPU 架构，拒绝 macOS 可执行文件、脚本和架构错配；这不等同于目标 NAS 的 CPU/内核兼容性验证。CI 会自动下载并校验上游 release binary。套件修订号默认 `0002`，与上游版本分别管理，可直接升级已安装的 `1.0.7-0001`。

## 安装与首次配置

1. 在 DSM「套件中心」中手动安装对应架构的 `.spk`。已有 `0001` 时直接手动安装 `0002` 升级，不要先卸载。
2. 首次安装自动生成独立随机的 `RUSTFS_ACCESS_KEY`（20 位十六进制）和 `RUSTFS_SECRET_KEY`（40 位十六进制），保存在 `/var/packages/rustfs/var/rustfs.env`，权限为 `0600`。不再要求先填凭据才能启动；通过 SSH 运行下面的命令可读取自己的登录凭据，不要将输出发到公开渠道。
3. 默认数据目录是套件持久目录 `/var/packages/rustfs/var/data`。如需自定义 `RUSTFS_VOLUMES`，确保该目录已创建并且 `rustfs` 套件用户可写。重要数据请放到有备份策略的共享目录，并在卸载或升级前备份。
4. 默认 S3 API 端口为 `9000`，控制台地址为 `http://NAS地址:9001/rustfs/console/`；可在配置文件中调整 `RUSTFS_ADDRESS`、`RUSTFS_CONSOLE_ADDRESS`。修改后重启套件。
5. 从套件中心启停服务。启动脚本在套件 `var` 目录运行进程，默认观察 5 秒持续存活；这不是 HTTP 就绪保证。启动前错误和程序输出均写入 `/var/packages/rustfs/var/logs/rustfs.log`（日志目录本身不可写时，错误写入 DSM 套件日志）。

```bash
sudo cat /var/packages/rustfs/var/rustfs.env
```

升级时保留已有凭据、端口和数据设置。只有旧版配置中两个凭据都为空时，安装脚本才在文件末尾追加生成的初始凭据；这些末尾赋值覆盖上面的空值。若只填写了一项，不会擅自替换另一项，启动会明确提示补全。

## 启动失败诊断

`0001` 在首装时写入两个空凭据，随后启动脚本主动拒绝启动。这是未手动配置时确定会触发的阻断；仅凭 DSM 的 `System failed to start [RustFS]` 通知，不能判定 NAS 上那次失败是否只有这个原因。

升级 `0002` 后若仍无法启动，通过 SSH 运行：

```bash
sudo /var/packages/rustfs/scripts/start-stop-status diagnose
sudo tail -n 80 /var/log/packages/rustfs.log
```

第一条命令输出运行身份、系统架构、文件权限、二进制版本、进程状态及末尾服务日志，不输出配置文件内容。分享日志前仍应检查程序输出中是否有敏感信息。请同时提供 NAS 型号和 DSM 版本；需要据此区分配置权限、数据路径权限、端口冲突与 CPU/内核兼容性。不要直接修改为 root 运行或将目录权限设为 `777`。

## 验证

```bash
python3 scripts/test-package.py
# 仅在 CPU 匹配的 Linux 主机运行真实二进制测试：
python3 scripts/smoke-test.py dist/rustfs-1.0.7-0002-synology-x86_64.spk
```

回归测试覆盖首次凭据生成、旧版双空配置迁移、既有凭据保留、延迟崩溃、启动前失败日志、无关 PID 保护及 DSM 启停返回码。GitHub Actions 分别在原生 x86_64 / ARM64 Linux runner 上构建，然后从生成的 SPK 解包并验证启动、S3 HTTP 就绪端点、控制台健康端点和重新启动；通过后才上传产物。Linux runner 的测试仍不能替代真实 DSM 的安装和权限验证。

该套件将 RustFS 服务限制为 DSM 套件专用用户运行。安装和运行仍需在实际 NAS 上验证，特别是目标机 CPU 架构、DSM 版本、目录权限、端口占用和网络访问策略。不要把管理端口直接暴露到公网。
