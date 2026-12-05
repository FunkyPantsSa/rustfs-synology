# RustFS Synology SPK

从 RustFS 官方 Linux 二进制生成 DSM 7 原生 `.spk`，目前输出两种独立架构包：

- `x86_64`：Synology x86-64 平台系列。
- `armv8`：Synology ARMv8 平台系列（如 rtd1296、armada37xx、rtd1619、rtd1619b）。不包含 32 位 ARM 设备。

官方平台映射见 [Synology Developer Guide](https://help.synology.com/developer-guide/appendix/platarchs.html)。RustFS 上游 1.0.7 发布页提供 x86_64 与 aarch64 的 Linux musl 压缩包；CI 对压缩包校验 SHA-256 后再打包。

## GitHub Actions

`.github/workflows/build-spk.yml` 在 `dev` 分支有推送时构建，并将两个 `.spk` 分别作为 Actions artifact 上传（保留 14 天）。也可在 Actions 页面手动运行，指定 RustFS 稳定版版本号（默认 `1.0.7`）。

输出文件名：

```text
rustfs-1.0.7-synology-x86_64.spk
rustfs-1.0.7-synology-armv8.spk
```

## 本地打包已有二进制

二进制必须是 Linux ELF 且与目标 CPU 架构匹配；建议使用 RustFS 官方 musl 构建。

```bash
chmod +x ./rustfs
./scripts/build-spk.sh \
  --binary ./rustfs \
  --synology-arch x86_64 \
  --version 1.0.7 \
  --output-dir dist
```

ARM64 版本使用 `--synology-arch armv8`。本地打包只负责把传入的二进制装入 SPK；CI 会自动下载并校验上游 release binary。

## 安装与首次配置

1. 在 DSM「套件中心」中手动安装对应架构的 `.spk`。
2. 首次启动前，通过 SSH 编辑 `/var/packages/rustfs/var/rustfs.env`，设置非空且唯一的 `RUSTFS_ACCESS_KEY`、`RUSTFS_SECRET_KEY`。配置文件权限为 `0600`；未配置凭据时服务会拒绝启动，避免使用 RustFS 内置默认凭据。
3. 默认数据目录是套件持久目录 `/var/packages/rustfs/var/data`。如需自定义 `RUSTFS_VOLUMES`，确保该目录已创建并且 `rustfs` 套件用户可写。重要数据请放到有备份策略的共享目录，并在卸载或升级前备份。
4. 默认 S3 API 端口为 `9000`，控制台端口为 `9001`；可在配置文件中调整 `RUSTFS_ADDRESS`、`RUSTFS_CONSOLE_ADDRESS`。
5. 之后可从套件中心启停服务。日志位于 `/var/packages/rustfs/var/logs/rustfs.log`。

该套件将 RustFS 服务限制为 DSM 套件专用用户运行。安装和运行仍需在实际 NAS 上验证，特别是目标机 CPU 架构、DSM 版本、目录权限、端口占用和网络访问策略。不要把管理端口直接暴露到公网。
