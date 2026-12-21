"""Validate private form data and patch the pinned RustDesk source without logging it."""

import base64
import json
import re
import sys
from pathlib import Path

DEFAULTS = {
    "app_name": "RustDesk",
    "id_server": "",
    "public_key": "",
    "api_server": "",
    "relay_server": "",
    "direction": "both",
    "language": "keep",
    "theme": "keep",
    "image_quality": "keep",
    "view_style": "keep",
    "lan_discovery": "keep",
    "idle_minutes": "",
    "keyboard": "keep",
    "clipboard": "keep",
    "file_transfer": "keep",
    "audio": "keep",
    "default_settings": "",
    "override_settings": "",
}


OPTIONS = {}


def _allow(group, names, values="Y N"):
    for name in names.split():
        OPTIONS[name.replace("_", "-")] = (group, name, values.split())


_allow("LOCAL_", "theme", "system light dark")
_allow("LOCAL_", "lang", "zh-cn zh-tw en ja ko")
_allow(
    "LOCAL_",
    "enable-open-new-connections-in-tabs enable-confirm-closing-tabs "
    "keep-awake-during-outgoing-sessions allow-sync-clipboard-between-sessions",
)
_allow("DISPLAY_", "image_quality", "best balanced low")
_allow("DISPLAY_", "view_style", "original adaptive")
_allow("DISPLAY_", "codec-preference", "auto vp8 vp9 av1 h264 h265")
_allow(
    "DISPLAY_",
    "show_remote_cursor show_quality_monitor disable_audio disable_clipboard "
    "follow_remote_cursor follow_remote_window enable-file-copy-paste",
)
_allow(
    "",
    "enable-lan-discovery allow-auto-disconnect keep-awake-during-incoming-sessions "
    "enable-abr enable-hwcodec enable-keyboard enable-clipboard enable-file-transfer "
    "enable-audio enable-record-session enable-camera enable-remote-restart "
    "enable-terminal enable-tunnel allow-only-conn-window-open",
)
_allow("", "access-mode", "custom view")
_allow("", "auto-disconnect-timeout", "minutes")


def validate(fields):
    if not isinstance(fields, dict) or fields.keys() - DEFAULTS.keys():
        raise ValueError("不支持的参数。")
    if not all(isinstance(v, str) and len(v) <= 4096 for v in fields.values()):
        raise ValueError("参数格式或长度不正确。")
    data = {**DEFAULTS, **fields}
    app = data["app_name"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,39}", app):
        raise ValueError("应用名以英文字母开头，限 40 个英文字母和数字。")

    def endpoint(value, port):
        host, sep, number = value.partition(":")
        if not re.fullmatch(r"[a-zA-Z0-9.-]+", host) or any(
            not part or part.startswith("-") or part.endswith("-") for part in host.split(".")
        ):
            raise ValueError("请填写域名或 IPv4 地址，请勿带路径或协议。")
        if sep and (not re.fullmatch(r"[0-9]{1,5}", number) or not 1 <= int(number) <= 65535):
            raise ValueError("端口应在 1 到 65535 之间。")
        return value if sep or port is None else f"{host}:{port}"

    defaults = {}
    host, key, api, relay = (
        data[k].strip() for k in ("id_server", "public_key", "api_server", "relay_server")
    )
    if any([host, key, api, relay]):
        if not host or not key or not api.startswith("https://"):
            raise ValueError("请同时提供 ID 服务器、公钥和 HTTPS API，或留空全部服务器字段。")
        if not re.fullmatch(r"[a-zA-Z0-9+/]{43}=", key) or len(base64.b64decode(key, validate=True)) != 32:
            raise ValueError("请填写 id_ed25519.pub 的完整 Base64 公钥。")
        api = api.rstrip("/")
        endpoint(api[len("https://") :], None)
        defaults = {"custom-rendezvous-server": endpoint(host, 21116), "key": key, "api-server": api}
        if relay:
            defaults["relay-server"] = endpoint(relay, 21117)

    # Match RustDesk 1.5.5 libs/base/src/config/keys.rs. The form
    # accepts only the enumerated settings below, never passwords or code.
    maps = {"DEFAULT_SETTINGS": defaults}
    direction = data.get("direction") or "both"
    if direction not in ("both", "incoming", "outgoing"):
        raise ValueError("连接方向无效。")
    if direction != "both":
        maps["HARD_SETTINGS"] = {"conn-type": direction}

    def put(mode, key, value):
        key = key.strip().replace("_", "-")
        value = value.strip()
        if key == "allow-remove-wallpaper" and value in ("Y", "N"):
            raise ValueError("RustDesk 1.5.5 不支持在 macOS 移除壁纸，请删除该项。")
        if key not in OPTIONS:
            raise ValueError("不支持这个选项，请对照下方可用设置。不要填入密码或令牌。")
        group, name, choices = OPTIONS[key]
        if choices == ["minutes"]:
            if not re.fullmatch(r"[1-9][0-9]{0,4}", value) or int(value) > 65535:
                raise ValueError("分钟数应在 1 到 65535 之间。")
        elif value not in choices:
            raise ValueError(f"{key} 的可选值为 {', '.join(choices)}.")
        target = maps.setdefault(f"{mode}_{group}SETTINGS", {})
        if name in target and target[name] != value:
            raise ValueError(f"{key} 出现冲突。使用文本框填写时，请将对应的下拉选项改为沿用原设置。")
        target[name] = value

    for field, key in {
        "language": "lang",
        "theme": "theme",
        "image_quality": "image-quality",
        "view_style": "view-style",
        "lan_discovery": "enable-lan-discovery",
        "keyboard": "enable-keyboard",
        "clipboard": "enable-clipboard",
        "file_transfer": "enable-file-transfer",
        "audio": "enable-audio",
    }.items():
        value = data.get(field, "")
        if value and value != "keep":
            put("DEFAULT", key, value)
    idle = data.get("idle_minutes", "").strip()
    if idle:
        put("DEFAULT", "allow-auto-disconnect", "N" if idle == "0" else "Y")
        if idle != "0":
            put("DEFAULT", "auto-disconnect-timeout", idle)

    for mode, field in [("DEFAULT", "default_settings"), ("OVERWRITE", "override_settings")]:
        for item in re.split(r"[;\r\n]+", data.get(field, "")):
            if item.strip():
                key, sep, value = item.partition("=")
                if not sep:
                    raise ValueError("请按 key=value 填写，多项用英文分号或换行分隔。")
                put(mode, key, value)

    return app, maps


def apply_config(fields):
    app, maps = validate(fields)

    def replace(path, before, after):
        path = Path(path)
        src = path.read_text()
        if before not in src:
            raise ValueError(f"Unexpected RustDesk source layout in {path}")
        path.write_text(src.replace(before, after))

    cfg = "libs/hbb_common/src/config.rs"

    for table, settings_map in maps.items():
        if not settings_map:
            continue
        entries = ", ".join(
            f'("{k}".to_owned(), {json.dumps(v)}.to_owned())' for k, v in settings_map.items()
        )
        prefix = f"pub static ref {table}: RwLock<HashMap<String, String>> = "
        replace(
            cfg, prefix + "Default::default();", prefix + "RwLock::new(HashMap::from([" + entries + "]));"
        )

    if app != "RustDesk":
        bundle = "com." + app.lower() + ".app"
        replace(
            cfg,
            'APP_NAME: RwLock<String> = RwLock::new("RustDesk".to_owned());',
            f'APP_NAME: RwLock<String> = RwLock::new("{app}".to_owned());',
        )
        settings = "flutter/macos/Runner/Configs/AppInfo.xcconfig"
        replace(settings, "PRODUCT_NAME = RustDesk", "PRODUCT_NAME = " + app)
        replace(settings, "com.carriez.flutterHbb", bundle)
        project = "flutter/macos/Runner.xcodeproj/"
        replace(project + "project.pbxproj", "com.carriez.rustdesk", bundle)
        for path in [
            project + "project.pbxproj",
            project + "xcshareddata/xcschemes/Runner.xcscheme",
            "build.py",
        ]:
            replace(path, "RustDesk.app", app + ".app")
        plist = "flutter/macos/Runner/Info.plist"
        replace(plist, "com.carriez.rustdesk", bundle)
        replace(plist, "<string>rustdesk</string>", f"<string>{app.lower()}</string>")


if __name__ == "__main__":
    try:
        apply_config(json.load(sys.stdin))
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit("Cannot apply Intel client settings.")
