#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE'
Build a Synology SPK containing a prebuilt RustFS binary.

Usage:
  scripts/build-spk.sh --binary PATH --synology-arch x86_64|armv8 [--version X.Y.Z] [--build-date YYYYMMDD] [--build-sequence NN] [--output-dir DIR]
USAGE
}

BINARY=""
SYN_ARCH=""
VERSION="1.0.7"
BUILD_DATE="$(TZ=Asia/Shanghai date +%Y%m%d)"
BUILD_SEQUENCE="01"
OUTPUT_DIR="dist"

while (($#)); do
  case "$1" in
    --binary)
      (($# >= 2)) || { usage >&2; exit 2; }
      BINARY="$2"
      shift 2
      ;;
    --synology-arch)
      (($# >= 2)) || { usage >&2; exit 2; }
      SYN_ARCH="$2"
      shift 2
      ;;
    --version)
      (($# >= 2)) || { usage >&2; exit 2; }
      VERSION="${2#v}"
      shift 2
      ;;
    --build-date)
      (($# >= 2)) || { usage >&2; exit 2; }
      BUILD_DATE="$2"
      shift 2
      ;;
    --build-sequence)
      (($# >= 2)) || { usage >&2; exit 2; }
      BUILD_SEQUENCE="$2"
      shift 2
      ;;
    --output-dir)
      (($# >= 2)) || { usage >&2; exit 2; }
      OUTPUT_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'Unknown option: %s\n' "$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

[[ -n "$BINARY" && -n "$SYN_ARCH" ]] || { usage >&2; exit 2; }
[[ -f "$BINARY" ]] || { printf 'Binary not found: %s\n' "$BINARY" >&2; exit 1; }
[[ -x "$BINARY" ]] || { printf 'Binary is not executable: %s\n' "$BINARY" >&2; exit 1; }
case "$SYN_ARCH" in
  x86_64|armv8) ;;
  *) printf 'Unsupported Synology architecture: %s (choose x86_64 or armv8)\n' "$SYN_ARCH" >&2; exit 2 ;;
esac
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || {
  printf 'Version must be a stable numeric version such as 1.0.7; got: %s\n' "$VERSION" >&2
  exit 2
}

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
command -v python3 >/dev/null 2>&1 || { printf 'Python 3 is required to validate ELF binaries.\n' >&2; exit 1; }
if ! [[ "$BUILD_DATE" =~ ^[0-9]{8}$ ]] ||
   ! python3 -c 'import datetime, sys; datetime.datetime.strptime(sys.argv[1], "%Y%m%d")' "$BUILD_DATE" 2>/dev/null; then
  printf 'Build date must be a valid date in YYYYMMDD format; got: %s\n' "$BUILD_DATE" >&2
  exit 2
fi
PACKAGE_BUILD="${BUILD_DATE}${BUILD_SEQUENCE}"
if ! [[ "$BUILD_SEQUENCE" =~ ^[0-9]{2}$ && "$BUILD_SEQUENCE" != 00 ]] ||
   ((10#$PACKAGE_BUILD > 2147483647)); then
  printf 'Use a build sequence from 01 to 99 and a DSM build number within the 32-bit signed range.\n' >&2
  exit 2
fi
python3 "$SCRIPT_DIR/validate-elf.py" --binary="$BINARY" --synology-arch="$SYN_ARCH"
OUTPUT_DIR="$(mkdir -p -- "$OUTPUT_DIR" && cd -- "$OUTPUT_DIR" && pwd -P)"
SPK_NAME="rustfs-${VERSION}-${BUILD_DATE}-r${BUILD_SEQUENCE}-synology-${SYN_ARCH}.spk"
OUTPUT_FILE="$OUTPUT_DIR/$SPK_NAME"
[[ ! -e "$OUTPUT_FILE" && ! -L "$OUTPUT_FILE" ]] || { printf 'Refusing to overwrite existing package: %s\n' "$OUTPUT_FILE" >&2; exit 1; }

TMP_ROOT="${TMPDIR:-/tmp}"
TMP_ROOT="$(cd -- "$TMP_ROOT" && pwd -P)"
TMP_DIR="$(mktemp -d "${TMP_ROOT%/}/rustfs-spk.XXXXXX")"
OUTPUT_TMP=""
cleanup() {
  case "$TMP_DIR" in
    "${TMP_ROOT%/}"/rustfs-spk.*) rm -rf -- "$TMP_DIR" ;;
    *) printf 'Refusing to remove unexpected temporary path: %s\n' "$TMP_DIR" >&2 ;;
  esac
  case "$OUTPUT_TMP" in
    "") ;;
    "$OUTPUT_DIR"/.rustfs-spk.*) rm -rf -- "$OUTPUT_TMP" ;;
    *) printf 'Refusing to remove unexpected output staging path: %s\n' "$OUTPUT_TMP" >&2 ;;
  esac
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

STAGE="$TMP_DIR/spk"
PAYLOAD="$TMP_DIR/payload"
mkdir -p "$STAGE/scripts" "$STAGE/conf" "$STAGE/WIZARD_UIFILES" "$PAYLOAD/bin" "$PAYLOAD/ui/images"
chmod 0755 "$STAGE" "$STAGE/scripts" "$STAGE/conf" "$STAGE/WIZARD_UIFILES" "$PAYLOAD" "$PAYLOAD/bin" "$PAYLOAD/ui" "$PAYLOAD/ui/images"
for ui_file in config index.html launcher.js launcher.css; do
  cp "$PROJECT_DIR/templates/ui/$ui_file" "$PAYLOAD/ui/$ui_file"
  chmod 0644 "$PAYLOAD/ui/$ui_file"
done
# A first-start fallback, replaced atomically by install/upgrade and every start.
printf 'window.RUSTFS_CONSOLE_PORT = 30901;\nwindow.RUSTFS_CONSOLE_PROTOCOL = "http";\n' > "$PAYLOAD/ui/console-settings.js"
chmod 0644 "$PAYLOAD/ui/console-settings.js"
for size in 16 24 32 48 64 72 256; do
  icon="$PROJECT_DIR/assets/dsm/rustfs_${size}.png"
  [[ -f "$icon" ]] || { printf 'Required DSM icon is missing: %s\n' "$icon" >&2; exit 1; }
  cp "$icon" "$PAYLOAD/ui/images/rustfs_${size}.png"
  chmod 0644 "$PAYLOAD/ui/images/rustfs_${size}.png"
done
cp -- "$BINARY" "$PAYLOAD/bin/rustfs"
chmod 0755 "$PAYLOAD/bin/rustfs"
# Validate the bytes actually packaged as well as the source, which may change
# between the initial check and the copy. The private copy is never executed.
python3 "$SCRIPT_DIR/validate-elf.py" --binary="$PAYLOAD/bin/rustfs" --synology-arch="$SYN_ARCH"
for hook in start-stop-status preinst postinst preupgrade postupgrade postuninst; do
  cp "$PROJECT_DIR/templates/$hook" "$STAGE/scripts/$hook"
  chmod 0755 "$STAGE/scripts/$hook"
done
for helper in deploy-config package-lock sync-console-link migrate-data; do
  cp "$PROJECT_DIR/templates/$helper" "$STAGE/scripts/$helper"
  chmod 0644 "$STAGE/scripts/$helper"
done
cp "$PROJECT_DIR/templates/privilege" "$STAGE/conf/privilege"
cp "$PROJECT_DIR/templates/install_uifile.sh" "$STAGE/WIZARD_UIFILES/install_uifile.sh"
chmod 0755 "$STAGE/WIZARD_UIFILES/install_uifile.sh"
SPK_ITEMS=(INFO package.tgz scripts conf WIZARD_UIFILES)
# Never publish a package that silently omits the bundled RustFS icons.
for icon in PACKAGE_ICON.PNG PACKAGE_ICON_256.PNG; do
  [[ -f "$PROJECT_DIR/assets/$icon" ]] || { printf 'Required package icon is missing: %s\n' "$icon" >&2; exit 1; }
  cp "$PROJECT_DIR/assets/$icon" "$STAGE/$icon"
  chmod 0644 "$STAGE/$icon"
  SPK_ITEMS+=("$icon")
done

cat > "$STAGE/INFO" <<INFO
package="rustfs"
version="${VERSION}-${PACKAGE_BUILD}"
displayname="RustFS"
arch="${SYN_ARCH}"
description="S3-compatible object storage server. RustFS ${BUILD_DATE}. Upstream: rustfs/rustfs (https://github.com/rustfs/rustfs). Synology package: https://github.com/FunkyPantsSa/rustfs-synology. Default data: /var/packages/rustfs/var/data."
description_chs="S3 兼容对象存储。RustFS ${BUILD_DATE}。上游项目 rustfs/rustfs (https://github.com/rustfs/rustfs)。套件仓库 https://github.com/FunkyPantsSa/rustfs-synology。默认数据目录 /var/packages/rustfs/var/data。"
maintainer="rustfs"
maintainer_url="https://github.com/FunkyPantsSa/rustfs-synology"
distributor="FunkyPantsSa/rustfs-synology"
distributor_url="https://github.com/FunkyPantsSa/rustfs-synology"
helpurl="https://github.com/rustfs/rustfs"
support_url="https://github.com/FunkyPantsSa/rustfs-synology/issues"
os_min_ver="7.0-40000"
ctl_stop="yes"
silent_install="no"
silent_upgrade="yes"
dsmuidir="ui"
dsmappname="com.rustfs.console"
INFO

chmod 0644 "$STAGE/INFO" "$STAGE/conf/privilege"
# Avoid AppleDouble metadata when building on macOS.
export COPYFILE_DISABLE=1 COPY_EXTENDED_ATTRIBUTES_DISABLE=1
# Synology SPK includes deployment wizards and both Package Center / DSM UI icons.
tar -czf "$STAGE/package.tgz" -C "$PAYLOAD" bin ui
chmod 0644 "$STAGE/package.tgz"
# Keep incomplete archives private and publish without an overwrite race. The
# staging directory is on the output filesystem so link(2) is atomic there.
OUTPUT_TMP="$(mktemp -d "$OUTPUT_DIR/.rustfs-spk.XXXXXX")"
tar -cf "$OUTPUT_TMP/$SPK_NAME" -C "$STAGE" "${SPK_ITEMS[@]}"
python3 - "$OUTPUT_TMP/$SPK_NAME" "$OUTPUT_FILE" <<'PY'
import os
import sys

try:
    os.link(sys.argv[1], sys.argv[2])
except FileExistsError:
    sys.exit('Refusing to overwrite existing package: ' + sys.argv[2])
except OSError as error:
    sys.exit('Cannot publish package: ' + str(error))
PY
printf 'Created %s\n' "$OUTPUT_FILE"
