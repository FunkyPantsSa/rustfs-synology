#!/bin/sh
set -eu

data_dir=/var/packages/rustfs/var/data
volume="${SYNOPKG_PKGDEST_VOL:-}"
case "$volume" in
  /volume*)
    case "${volume#/volume}" in
      ''|*[!0-9]*) ;;
      *) data_dir="$volume/@appdata/rustfs/data" ;;
    esac
    ;;
esac
if [ -n "${SYNOPKG_TEMP_LOGFILE:-}" ]; then
  exec > "$SYNOPKG_TEMP_LOGFILE"
fi

sed "s|@DATA_DIR@|$data_dir|g" <<'WIZARD'
[
  {
    "step_title": "RustFS 端口与登录凭据",
    "invalid_next_disabled": true,
    "items": [
      {
        "type": "textfield",
        "desc": "默认数据目录：@DATA_DIR@。请选择两个不同且未被占用的端口（1024–65535）。",
        "subitems": [
          {
            "key": "wizard_api_port",
            "desc": "S3 API 端口",
            "defaultValue": "30900",
            "validator": {
              "allowBlank": false,
              "fn": "{var v = String(arguments[0]); return /^[1-9][0-9]{3,4}$/.test(v) && Number(v) >= 1024 && Number(v) <= 65535 ? true : '请输入 1024–65535 的十进制端口';}"
            }
          },
          {
            "key": "wizard_web_port",
            "desc": "Web 控制台端口",
            "defaultValue": "30901",
            "validator": {
              "allowBlank": false,
              "fn": "{var v = String(arguments[0]); return /^[1-9][0-9]{3,4}$/.test(v) && Number(v) >= 1024 && Number(v) <= 65535 ? true : '请输入 1024–65535 的十进制端口';}"
            }
          }
        ]
      },
      {
        "type": "textfield",
        "desc": "AK 和 SK 请同时填写；均留空则生成独立随机凭据。仅支持可打印 ASCII 字符，不可使用 rustfsadmin。",
        "subitems": [
          {
            "key": "wizard_access_key",
            "desc": "Access Key (AK，至少 3 位)",
            "defaultValue": "",
            "validator": {
              "allowBlank": true,
              "regex": {"expr": "/^(?!keystone:)[ -.0-~]{3,}$/", "errorText": "AK 至少 3 位，仅支持可打印 ASCII 字符，不能包含 / 或以 keystone: 开头"}
            }
          }
        ]
      },
      {
        "type": "password",
        "subitems": [
          {
            "key": "wizard_secret_key",
            "desc": "Secret Key (SK，至少 8 位)",
            "defaultValue": "",
            "validator": {
              "allowBlank": true,
              "regex": {"expr": "/^[ -~]{8,}$/", "errorText": "SK 至少 8 位，仅支持可打印 ASCII 字符"}
            }
          }
        ]
      }
    ]
  }
]
WIZARD
