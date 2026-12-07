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
    "step_title": "RustFS 数据目录与迁移",
    "invalid_next_disabled": true,
    "items": [
      {
        "type": "textfield",
        "desc": "默认数据目录：@DATA_DIR@。可填写已创建的空白专用目录（例如 /volume2/RustFS/data），并授予 rustfs 套件用户读写权限。",
        "subitems": [
          {
            "key": "wizard_data_dir",
            "desc": "数据保存目录（可选）",
            "defaultValue": "",
            "validator": {
              "allowBlank": true,
              "fn": "{var v = String(arguments[0]); return !v || (v.length > 1 && v.charAt(0) === '/' && !/[\\s{}]/.test(v)) ? true : '请输入不含空白字符或花括号的绝对目录路径';}"
            }
          }
        ]
      },
      {
        "type": "textfield",
        "desc": "填写后迁移旧版单盘 RustFS 数据。请先停止旧服务。安装会复制并校验对象及系统元数据，保留源目录。",
        "subitems": [
          {
            "key": "wizard_migrate_from",
            "desc": "旧数据目录（可选）",
            "defaultValue": "",
            "validator": {
              "allowBlank": true,
              "fn": "{var v = String(arguments[0]); return !v || (v.length > 1 && v.charAt(0) === '/') ? true : '请输入旧数据目录的绝对路径';}"
            }
          }
        ]
      }
    ]
  },
  {
    "step_title": "RustFS 端口与登录凭据",
    "invalid_next_disabled": true,
    "items": [
      {
        "type": "textfield",
        "desc": "请选择两个不同且未被占用的端口（1024–65535）。",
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
