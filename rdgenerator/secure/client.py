"""Shared form and CI validation for explicitly authorized RustDesk packages."""

import base64
import ipaddress
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

if __package__:
    from .catalog import CATALOG, PINS
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from catalog import CATALOG, PINS

# Target ID, user-facing label, output suffix and checks performed on the runner.
TARGETS = {
    "macos": ("macOS · Intel x86_64", "dmg"),
    "macos-arm64": ("macOS · Apple 芯片", "dmg"),
    "windows": ("Windows · 64 位", "exe"),
    "windows-x86": ("Windows · 32 位", "exe"),
    "linux": ("Linux · x86_64", "deb"),
    "android": ("Android · ARM64", "apk"),
}
CHOICES = {k: TARGETS[k] for k in ("windows", "windows-x86", "linux", "android")}
CHOICES["macos"] = ("macOS", "dmg")
WIN = ("windows", "windows-x86")
MAC = ("macos", "macos-arm64")
PERMISSIONS = {
    "keyboard": "enable-keyboard",
    "clipboard": "enable-clipboard",
    "file_transfer": "enable-file-transfer",
    "audio": "enable-audio",
    "tunnel": "enable-tunnel",
    "restart": "enable-remote-restart",
    "record": "enable-record-session",
    "block_input": "enable-block-input",
    "remote_config": "allow-remote-config-modification",
    "printer": "enable-remote-printer",
    "camera": "enable-camera",
    "terminal": "enable-terminal",
}
COLORS = {
    "themeColor": "0071FF",
    "themeSurfaceLight": "EFEFF2",
    "themeSurfaceDark": "18191E",
    "themeMeColor": "21790B",
}
LANGUAGES = {
    "zh-cn": "简体中文",
    "zh-tw": "繁体中文",
    "en": "英语",
    "ja": "日语",
    "ko": "韩语",
    "de": "德语",
    "fr": "法语",
    "ru": "俄语",
    "es": "西班牙语",
    "ptbr": "葡萄牙语（巴西）",
    "it": "意大利语",
    "nl": "荷兰语",
    "default": "跟随系统",
}
FLAGS = ["disable_installation", "disable_settings", "x_offline", "no_update"]
BASIC = {
    "theme": "theme",
    "language": "lang",
    "view_style": "view-style",
    "image_quality": "image-quality",
}
SECURITY = {
    "lan_discovery": "enable-lan-discovery",
    "direct_ip": "direct-server",
    "approve": "approve-mode",
    "verification": "verification-method",
    "wallpaper": "allow-remove-wallpaper",
    "auto_close": "allow-auto-disconnect",
}
DEFAULTS = {
    "platform": "windows",
    "version": "1.5.5",
    "config_name": "",
    "app_name": "",
    "direction": "both",
    "id_server": "",
    "server_port": "",
    "relay_server": "",
    "public_key": "",
    "api_server": "",
    "site_url": "",
    "download_url": "",
    "company": "",
    "android_id": "",
    "default_settings": "",
    "override_settings": "",
    "auto_close": "N",
    "idle_minutes": "10",
    "theme_mode": "default",
    "permission_mode": "custom",
    "approve": "password-click",
    "verification": "use-both-passwords",
    "lan_discovery": "Y",
    "direct_ip": "N",
    "wallpaper": "Y",
    "theme": "system",
    "language": "default",
    "image_quality": "balanced",
    "view_style": "original",
    **dict.fromkeys(FLAGS, "N"),
    **dict.fromkeys(COLORS, ""),
    **{k: "N" if k == "remote_config" else "Y" for k in PERMISSIONS},
}

# Never accept credentials in a distributable binary, or suppress connection notices or OS consent.
UNAVAILABLE = {
    **dict.fromkeys(
        [
            "password",
            "proxy-password",
            "preset-address-book-password",
            "default-connect-password",
        ],
        "请在设备上单独设置凭据",
    ),
    **dict.fromkeys(
        [
            "allow-hide-cm",
            "allow-remote-cm-modification",
            "allow-drm-capture",
            "hide-tray",
            "hide-stop-service",
            "remove-preset-password-warning",
            "hide-recording-button",
            "disable-floating-window",
            "hide-security-settings",
            "pre-elevate-service",
            "allow-insecure-tls-fallback",
            "allow-command-line-settings-when-settings-disabled",
        ],
        "保留连接提示、权限确认和安全检查",
    ),
    "enable-privacy-mode": "当前未打包隐私屏组件",
    "privacy-mode": "当前未打包隐私屏组件",
    "app-name": "在基础配置中修改应用名称",
    "floating-window-svg": "不接收脚本或自定义标记",
}
PLATFORMS = {
    **dict.fromkeys(
        [
            "enable-remote-printer",
            "enable-block-input",
            "enable-directx-capture",
            "allow-d3d-render",
            "windows-service-video-save-directory",
        ],
        WIN,
    ),
    **{k: ("android",) for k, v in CATALOG.items() if v[3] == "Android" and not k.startswith("keep-awake")},
    "allow-remove-wallpaper": (*WIN, "linux"),
    "use-texture-render": ("windows", "linux", *MAC),
}
OPTIONS = {k: v for k, v in CATALOG.items() if k not in UNAVAILABLE}


def need(ok, message):
    if not ok:
        raise ValueError(message)


def integer(v, lo, hi):
    return bool(re.fullmatch("[0-9]{1,6}", v) and lo <= int(v) <= hi)


def endpoint(v, port=None):
    host, sep, num = v.partition(":")
    need(
        len(host) <= 253
        and all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", p) for p in host.split(".")),
        "主机只能填写域名或 IPv4 地址。",
    )
    if re.fullmatch("[0-9.]+", host):
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            raise ValueError("IPv4 地址格式错误。") from None
    need(not sep or integer(num, 1, 65535), "端口必须在 1 到 65535 之间。")
    return v if sep or port is None else host + ":" + str(port)


def check_value(k, v):
    kind = CATALOG[k][4]
    if kind in ("端口", "分钟"):
        return integer(v, 1, 65535)
    if re.fullmatch(r"\d+-\d+", kind):
        return integer(v, *map(int, kind.split("-")))
    if kind == "语言":
        return v in LANGUAGES
    if kind == "秒":
        return re.fullmatch(r"\d{1,2}(?:\.\d{1,3})?", v) and 0 <= float(v) <= 60
    if kind == "IP 或 CIDR":
        try:
            return v == "," or all(ipaddress.ip_network(a.strip(), strict=False) for a in v.split(","))
        except ValueError:
            return False
    if kind == "ID 列表":
        return v == "," or re.fullmatch(r"[\w?*-]+(?:,[\w?*-]+)*", v, re.ASCII)
    if kind == "代理地址":
        return re.fullmatch(r"(?:https?|socks5)://[A-Za-z0-9.:-]+", v) and endpoint(v.split("//")[1])
    if kind == "主机及端口":
        return endpoint(v)
    if kind in ("文本", "路径", "绝对路径"):
        return re.fullmatch(r"[\w ./@（）、，。:()\\+-]{1,200}", v) and (
            kind != "绝对路径" or re.match(r"[A-Za-z]:\\", v)
        )
    return v in kind.split(", ")


def applicable(target, key):
    return target in PLATFORMS.get(key, TARGETS)


class Servers(NamedTuple):
    host: str
    port: int
    key: str
    api: str
    relay: str


def validate(fields):
    app, maps, _ = _profile(fields)
    return app, maps


def _profile(fields):
    need(
        isinstance(fields, dict) and not (fields.keys() - DEFAULTS.keys()),
        "配置中有未知参数。",
    )
    need(
        all(isinstance(v, str) and len(v) <= 4096 for v in fields.values()),
        "参数格式错误或过长。",
    )
    d = {**DEFAULTS, **fields}
    target, ver = d["platform"], d["version"]
    need(target in TARGETS and ver in PINS, "平台或版本不在支持列表中。")
    app = d["app_name"] or "RustDesk"
    need(
        re.fullmatch(r"[a-zA-Z][a-zA-Z0-9]{0,39}", app),
        "应用名应为英文字母开头的字母和数字组合，最多 40 位。",
    )
    need(
        re.fullmatch(r"[a-zA-Z0-9_-]{0,48}", d["config_name"]),
        "配置名只允许英文字母、数字、下划线和短横线。",
    )
    need(
        not d["company"] or re.fullmatch(r"[\w ().,，。（）·-]{1,80}", d["company"]),
        "请检查公司名，允许中文、字母、数字和常用公司名标点。",
    )
    need(
        not d["android_id"]
        or (
            target == "android"
            and len(d["android_id"]) <= 120
            and re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", d["android_id"])
        ),
        "安卓应用 ID 应为小写反向域名，如 com.example.remote。",
    )
    need(
        d["theme_mode"] in ("default", "override") and all(d[f] in ("Y", "N") for f in FLAGS),
        "选项值不正确。",
    )
    need(
        all(not d[k] or re.fullmatch("#?[a-fA-F0-9]{6}", d[k]) for k in COLORS),
        "请填写六位十六进制颜色，例如 #0071FF。",
    )
    if target == "windows-x86":
        need(
            not any(d[k] for k in COLORS) and d["x_offline"] == "N",
            "Windows 32 位使用 Sciter，不支持 Flutter 配色及离线标记。",
        )
    if target == "android":
        need(d["disable_installation"] == "N", "安卓没有桌面安装按钮。")
    for name in ("api_server", "site_url", "download_url"):
        u = d[name].rstrip("/")
        if not u:
            need(not d[name], "网址应以 https:// 开头。")
            continue
        need(
            len(u) <= 320 and re.fullmatch(r"https://[a-zA-Z0-9.:-]+(?:/[A-Za-z0-9_./~-]*)?", u),
            "网址必须使用 HTTPS，不能带凭据、查询参数或片段。",
        )
        endpoint(u[8:].split("/")[0])
        if name == "api_server":
            need("/" not in u[8:], "API 只填写 HTTPS 域名和可选端口。")
    host, port, key, api, relay = (
        d[k].strip()
        for k in (
            "id_server",
            "server_port",
            "public_key",
            "api_server",
            "relay_server",
        )
    )
    # Match RDGen. Flutter and Sciter both read this link's visibility from get_builtin_option.
    maps = {"DEFAULT_SETTINGS": {}, "BUILTIN_SETTINGS": {"hide-powered-by-me": "Y"}}
    servers = None
    if host or key or api or relay or port:
        need(host and key, "自建服务器请同时填写 ID 主机和公钥。全部留空可使用原版。")
        need(
            not port or (integer(port, 1, 65535) and (":" not in host or host.endswith(":" + port))),
            "ID 端口不合法或与主机中的端口不一致。",
        )
        need(
            re.fullmatch(r"[a-zA-Z0-9+/]{43}=", key) and len(base64.b64decode(key, validate=True)) == 32,
            "请输入 id_ed25519.pub 中的完整公钥。",
        )
        name, number = endpoint(host, port or 21116).split(":")
        # The default API uses ID-2. The two WebSocket ports end at ID+3.
        need(3 <= int(number) <= 65532, "ID 端口必须在 3 至 65532 之间。")
        servers = Servers(name, int(number), key, api.rstrip("/"), endpoint(relay, 21117) if relay else "")

    def put(mode, k, v):
        k = k.strip().replace("_", "-")
        v = v.strip()
        need(k in OPTIONS, UNAVAILABLE.get(k, "不支持这个高级选项，请从目录选择。"))
        group, name, label, _, kind, *_ = CATALOG[k]
        need(applicable(target, k), f"当前平台不支持「{label}」。")
        need(ver not in CATALOG[k][-1], f"所选版本不支持「{label}」。")
        need(check_value(k, v), f"「{label}」的取值不正确，允许 {kind}。")
        table = group + "SETTINGS" if group in ("HARD_", "BUILTIN_") else mode + "_" + group + "SETTINGS"
        dest = maps.setdefault(table, {})
        need(
            name not in dest or dest[name] == v,
            f"「{label}」重复且取值冲突，请清除其中一处。",
        )
        dest[name] = v

    need(d["direction"] in ("both", "incoming", "outgoing"), "连接方向无效。")
    if d["direction"] != "both":
        put("DEFAULT", "conn-type", d["direction"])
    for f in FLAGS[:2]:
        if d[f] == "Y":
            put("DEFAULT", f, "Y")
    for field, key in BASIC.items():
        value = d[field]
        # The reference form leaves optional stock display settings unset.
        # An explicit locked theme still needs to be written.
        locked = field == "theme" and d["theme_mode"] == "override"
        if value != DEFAULTS[field] or locked:
            put("OVERWRITE" if locked else "DEFAULT", key, value)
    for field, key in SECURITY.items():
        need(check_value(key, d[field]), f"「{CATALOG[key][2]}」取值不正确。")
        if applicable(target, key):
            put("DEFAULT" if field == "verification" else "OVERWRITE", key, d[field])
    idle = d["idle_minutes"].strip()
    if d["auto_close"] == "Y":
        put("OVERWRITE", "auto-disconnect-timeout", idle)
    else:
        need(not idle or integer(idle, 1, 65535), "空闲时间要求 1 至 65535 分钟。")
    preset = d["permission_mode"]
    need(preset in ("custom", "full", "view"), "权限模式无效。")
    put("OVERWRITE", "access-mode", preset)
    for field, key in PERMISSIONS.items():
        need(d[field] in ("Y", "N"), "会话权限值不正确。")
        if not applicable(target, key):
            continue
        value = {"full": "Y", "view": "N"}.get(preset, d[field])
        put("OVERWRITE", key, value)
    # Never silently turn an old manual deny into an allow by filling in a new default.
    policy = {**maps["OVERWRITE_SETTINGS"], "verification-method": d["verification"]}
    for mode, field in [
        ("DEFAULT", "default_settings"),
        ("OVERWRITE", "override_settings"),
    ]:
        for row in re.split(r"[;\r\n]+", d[field]):
            if row.strip():
                k, eq, v = row.partition("=")
                need(eq, "高级设置每行写一项 key=value。")
                option = k.strip().replace("_", "-")
                if option in policy and policy[option] != v.strip():
                    raise ValueError(f"高级设置「{option}」与表单不一致，请在对应的权限或连接选项中设置。")
                put(mode, k, v)
    # A manually entered advanced relay policy remains an ordinary RustDesk option.
    if servers and servers.relay:
        need(
            maps["DEFAULT_SETTINGS"].get("relay-server", servers.relay) == servers.relay,
            "中继服务器重复且取值冲突，请清除其中一处。",
        )
    return app, maps, servers


def embed_servers(servers):
    """Use native RustDesk fallbacks. Never put customer values in the workflow or edit the settings UI."""
    cfg = Path("libs/hbb_common/src/config.rs")
    common = Path("src/common.rs")
    edits = {}

    def edit(path, before, after):
        if path not in edits:
            edits[path] = path.read_text(encoding="utf-8")
        need(edits[path].count(before) == 1, "服务器常量与固定版本不匹配。")
        edits[path] = edits[path].replace(before, after, 1)

    address = json.dumps(f"{servers.host}:{servers.port}")
    edit(cfg, 'pub const RENDEZVOUS_SERVERS: &[&str] = &["rs-ny.rustdesk.com"];',
         f'pub const RENDEZVOUS_SERVERS: &[&str] = &[{json.dumps(servers.host)}];')
    edit(cfg, 'pub const RS_PUB_KEY: &str = "OeVuKk5nlHiXp+APNn0Y3pC1Iwpwn44JGqrQCsWqmBw=";',
         f'pub const RS_PUB_KEY: &str = {json.dumps(servers.key)};')
    for offset, label in enumerate(("RENDEZVOUS", "RELAY", "WS_RENDEZVOUS", "WS_RELAY")):
        start = f"pub const {label}_PORT: i32 = "
        edit(cfg, f"{start}{21116 + offset};", f"{start}{servers.port + offset};")

    # Keep using_public_server() accurate when no local ID override is configured.
    # Explicit local settings retain priority over PROD_RENDEZVOUS_SERVER.
    prod = 'pub static ref PROD_RENDEZVOUS_SERVER: RwLock<String> = RwLock::new('
    edit(cfg, prod + '"".to_owned());', prod + address + '.to_owned());')
    if servers.api:
        # The explicit API already wins. Derive the API for another, manually chosen ID
        # server, but use the configured HTTPS origin for the embedded ID server.
        guard = 'let s0 = get_custom_rendezvous_server(custom);\n    if !s0.is_empty()'
        edit(common, guard + ' {', guard + f' && s0 != {address} {{')
        edit(common, '"https://admin.rustdesk.com".to_owned()', json.dumps(servers.api) + '.to_owned()')
    if servers.relay:
        # No patch for an empty relay: accept hbbs announcements and normal fallback.
        # A local relay override or an explicitly different ID takes precedence.
        start = 'let mut relay_server = Config::get_option("relay-server");'
        edit(Path("src/rendezvous_mediator.rs"), start, start + (
            '\n        if relay_server.is_empty() && Config::get_option("custom-rendezvous-server").is_empty() {'
            f'\n            relay_server = {json.dumps(servers.relay)}.to_owned();'
            '\n        }'
        ))
    for path, source in edits.items():
        path.write_text(source, encoding="utf-8")


def apply_config(fields):
    app, maps, servers = _profile(fields)
    d = {**DEFAULTS, **fields}
    if servers:
        embed_servers(servers)

    def replace(path, before, after):
        path = Path(path)
        src = path.read_text(encoding="utf-8")
        need(before in src, "不匹配的源码布局")
        path.write_text(src.replace(before, after), encoding="utf-8")

    # Match the pinned upstream ARM64 build. Intel keeps its own deployment target.
    if d["platform"] == "macos-arm64":
        replace("build.py", "MACOSX_DEPLOYMENT_TARGET=10.14", "MACOSX_DEPLOYMENT_TARGET=12.3")
        replace("flutter/macos/Podfile", "platform :osx, '10.14'", "platform :osx, '12.3'")
        replace("Cargo.toml", 'osx_minimum_system_version = "10.14"', 'osx_minimum_system_version = "12.3"')
        replace(
            "flutter/macos/Runner.xcodeproj/project.pbxproj",
            "MACOSX_DEPLOYMENT_TARGET = 10.14;",
            "MACOSX_DEPLOYMENT_TARGET = 12.3;",
        )

    cfg = "libs/hbb_common/src/config.rs"
    for table, values in maps.items():
        if not values:
            continue
        entries = ", ".join(
            f'("{k}".to_owned(), {json.dumps(v, ensure_ascii=False)}.to_owned())' for k, v in values.items()
        )
        prefix = f"pub static ref {table}: RwLock<HashMap<String, String>> = "
        replace(
            cfg,
            prefix + "Default::default();",
            prefix + "RwLock::new(HashMap::from([" + entries + "]));",
        )
    if app != "RustDesk":
        replace(
            cfg,
            'APP_NAME: RwLock<String> = RwLock::new("RustDesk".to_owned());',
            f'APP_NAME: RwLock<String> = RwLock::new("{app}".to_owned());',
        )
        if d["platform"] in MAC:
            bundle = "com." + app.lower() + ".app"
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
    if __package__:
        from .branding import brand
    else:
        from branding import brand
    brand(d, app, replace)


if __name__ == "__main__":
    try:
        apply_config(json.load(sys.stdin.buffer))
    except Exception:  # noqa: BLE001 - never disclose user data in CI
        sys.exit("客户端配置与源码不匹配。")
