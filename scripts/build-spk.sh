#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'USAGE'
Build a Synology SPK containing a prebuilt RustFS binary.

Usage:
  scripts/build-spk.sh --binary PATH --synology-arch x86_64|armv8 [--version X.Y.Z] [--revision NNNN] [--output-dir DIR]
USAGE
}

BINARY=""
SYN_ARCH=""
VERSION="1.0.7"
REVISION="0002"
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
    --revision)
      (($# >= 2)) || { usage >&2; exit 2; }
      REVISION="$2"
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

[[ "$REVISION" =~ ^[0-9]{4}$ && "$REVISION" != 0000 ]] || {
  printf 'Revision must be four digits greater than 0000; got: %s\n' "$REVISION" >&2
  exit 2
}

# Reject macOS executables, scripts, truncated ELF files, and the wrong CPU.
ELF_HEADER="$(od -An -N 20 -tx1 "$BINARY" | tr -d ' \n')"
[[ ${#ELF_HEADER} -eq 40 && "$ELF_HEADER" == 7f454c46020101* ]] || {
  printf 'Binary must be a 64-bit little-endian Linux ELF executable: %s\n' "$BINARY" >&2
  exit 1
}
case "${ELF_HEADER:32:4}" in
  0200|0300) ;;
  *) printf 'ELF input must be an executable or PIE binary.\n' >&2; exit 1 ;;
esac
case "$SYN_ARCH:${ELF_HEADER:36:4}" in
  x86_64:3e00|armv8:b700) ;;
  *) printf 'ELF CPU does not match Synology architecture %s.\n' "$SYN_ARCH" >&2; exit 1 ;;
esac

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd -P)"
OUTPUT_DIR="$(mkdir -p -- "$OUTPUT_DIR" && cd -- "$OUTPUT_DIR" && pwd -P)"
SPK_NAME="rustfs-${VERSION}-${REVISION}-synology-${SYN_ARCH}.spk"
OUTPUT_FILE="$OUTPUT_DIR/$SPK_NAME"
[[ ! -e "$OUTPUT_FILE" ]] || { printf 'Refusing to overwrite existing package: %s\n' "$OUTPUT_FILE" >&2; exit 1; }

TMP_ROOT="${TMPDIR:-/tmp}"
TMP_ROOT="$(cd -- "$TMP_ROOT" && pwd -P)"
TMP_DIR="$(mktemp -d "${TMP_ROOT%/}/rustfs-spk.XXXXXX")"
cleanup() {
  case "$TMP_DIR" in
    "${TMP_ROOT%/}"/rustfs-spk.*) rm -rf -- "$TMP_DIR" ;;
    *) printf 'Refusing to remove unexpected temporary path: %s\n' "$TMP_DIR" >&2 ;;
  esac
}
trap cleanup EXIT

STAGE="$TMP_DIR/spk"
PAYLOAD="$TMP_DIR/payload"
mkdir -p "$STAGE/scripts" "$STAGE/conf" "$PAYLOAD/bin"
chmod 0755 "$STAGE" "$STAGE/scripts" "$STAGE/conf" "$PAYLOAD" "$PAYLOAD/bin"
cp -- "$BINARY" "$PAYLOAD/bin/rustfs"
chmod 0755 "$PAYLOAD/bin/rustfs"
cp "$PROJECT_DIR/templates/start-stop-status" "$STAGE/scripts/start-stop-status"
cp "$PROJECT_DIR/templates/postinst" "$STAGE/scripts/postinst"
cp "$PROJECT_DIR/templates/postuninst" "$STAGE/scripts/postuninst"
cp "$PROJECT_DIR/templates/privilege" "$STAGE/conf/privilege"
chmod 0755 "$STAGE/scripts/start-stop-status" "$STAGE/scripts/postinst" "$STAGE/scripts/postuninst"

cat > "$STAGE/INFO" <<INFO
package="rustfs"
version="${VERSION}-${REVISION}"
displayname="RustFS"
arch="${SYN_ARCH}"
description="S3-compatible object storage server"
maintainer="RustFS"
maintainer_url="https://github.com/rustfs/rustfs"
support_url="https://github.com/rustfs/rustfs/issues"
os_min_ver="7.0-40000"
startable="yes"
ctl_stop="yes"
thirdparty="yes"
INFO

chmod 0644 "$STAGE/INFO" "$STAGE/conf/privilege"
# Avoid AppleDouble metadata when building on macOS.
export COPYFILE_DISABLE=1 COPY_EXTENDED_ATTRIBUTES_DISABLE=1
# Synology SPK is an outer tar archive containing INFO, package.tgz, scripts/, and conf/.
tar -czf "$STAGE/package.tgz" -C "$PAYLOAD" bin
chmod 0644 "$STAGE/package.tgz"
tar -cf "$OUTPUT_FILE" -C "$STAGE" INFO package.tgz scripts conf
printf 'Created %s\n' "$OUTPUT_FILE"
