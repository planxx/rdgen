"""Administrator-only, typed client profiles."""

from django import forms

from .catalog import REFERENCE_SWITCHES
from .client import (
    BASIC,
    CATALOG,
    COLORS,
    DEFAULTS,
    LANGUAGES,
    PERMISSIONS,
    PINS,
    PLATFORMS,
    SECURITY,
    UNAVAILABLE,
    validate,
)
from .packages import OUTPUTS, SUMMARY

# These are suggestions for a new form only. Keep the runner's fallback and
# imported profiles neutral so that deleting a line really removes the setting.
DEFAULT_RULES = {
    "enable-udp-punch": "Y",
    "enable-webrtc": "Y",
    "allow-websocket": "N",
    "show-quality-monitor": "Y",
    "temporary-password-length": "8",
}


def choice(label, choices, **kwargs):
    return forms.ChoiceField(label=label, choices=choices, **kwargs)


def permission(label, *, inverse=False):
    allow, deny = ("N", "Y") if inverse else ("Y", "N")
    return choice(label, [(allow, "允许"), (deny, "禁止")])


def select(label, *pairs):
    return choice(label, pairs)


def string(label, hint="", size=320):
    return forms.CharField(
        label=label,
        required=False,
        max_length=size,
        widget=forms.TextInput(attrs={"placeholder": hint, "spellcheck": "false"}),
    )


def manual(label, hint):
    return forms.CharField(
        label=label,
        required=False,
        max_length=4096,
        widget=forms.Textarea(attrs={"rows": 6, "placeholder": hint, "spellcheck": "false"}),
    )


class IntelForm(forms.Form):
    platform = choice(
        "目标平台",
        [(k, f"{label} · {kind}") for k, (label, kind) in SUMMARY.items()],
    )
    version = choice(
        "RustDesk 版本",
        [(v, v if v != "master" else "开发版 · " + PINS[v][:7]) for v in PINS],
    )
    config_name = string("配置名称", "文件名前缀，留空沿用应用名称", 48)
    app_name = string("应用名称", "留空使用 RustDesk", 40)
    direction = choice(
        "连接方向",
        [("both", "双向连接"), ("incoming", "仅接受连接"), ("outgoing", "仅发起连接")],
    )
    android_id = string("安卓应用 ID", "com.carriez.flutter_hbb", 120)
    disable_installation = permission("安装客户端", inverse=True)
    disable_settings = permission("本机修改客户端设置", inverse=True)
    id_server = string("ID 服务器", "域名或 IPv4 地址", 260)
    server_port = string("ID 端口", "21116", 5)
    relay_server = string("中继服务器", "留空由 ID 服务器下发")
    api_server = string("API 地址", "https://console.example.com")
    public_key = string("服务器公钥", "粘贴 id_ed25519.pub 内容，切勿填写私钥", 44)
    site_url = string("官网链接", "https://example.com")
    download_url = string("更新下载页面", "https://example.com/download")
    company = string("公司名称", "版权信息中显示的名称", 80)
    language = choice("客户端语言", LANGUAGES.items())
    approve = select(
        "接入审批方式",
        ("click", "本机点击确认"),
        ("password", "验证密码"),
        ("password-click", "密码或点击确认"),
    )
    verification = select(
        "密码验证方式",
        ("use-temporary-password", "仅一次性密码"),
        ("use-permanent-password", "仅设备上设置的永久密码"),
        ("use-both-passwords", "两种密码均可"),
    )
    lan_discovery = permission("局域网发现")
    direct_ip = permission("通过 IP 直接连接")
    auto_close = permission("空闲时自动断开")
    idle_minutes = string("断开前等待时间（分钟）", "1 至 65535", 5)
    wallpaper = permission("接入时移除壁纸")
    permission_mode = choice(
        "会话权限模式",
        [
            ("custom", "自定义"),
            ("view", "仅共享屏幕"),
            ("full", "完全访问"),
        ],
    )
    for field, key in PERMISSIONS.items():
        locals()[field] = permission(CATALOG[key][2])
    del field, key
    x_offline = permission("用红叉标记离线设备")
    no_update = permission("显示新版通知", inverse=True)
    theme = select("主题", ("light", "浅色"), ("dark", "深色"), ("system", "跟随系统"))
    theme_mode = choice("主题应用方式", [("default", "默认值，可调整"), ("override", "强制值，锁定")])
    themeColor = string("强调色", "#0071FF", 7)
    themeSurfaceLight = string("浅色背景", "#EFEFF2", 7)
    themeSurfaceDark = string("深色背景", "#18191E", 7)
    themeMeColor = string("本机 ID 颜色", "#21790B", 7)
    image_quality = select(
        "默认画质",
        ("balanced", "均衡"),
        ("best", "最佳画质"),
        ("low", "优先响应"),
        ("custom", "自定义"),
    )
    view_style = select("画面缩放", ("adaptive", "自适应"), ("original", "原始大小"))
    default_settings = manual("默认设置", "例如 show-remote-cursor=Y")
    override_settings = manual("强制设置", "例如 enable-clipboard=N")

    def __init__(self, data=None, **kwargs):
        if data is not None:
            data = {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}
            if data["auto_close"] == "N":
                data["idle_minutes"] = DEFAULTS["idle_minutes"]
            if data["permission_mode"] in ("full", "view"):
                for key in PERMISSIONS:
                    data[key] = "Y" if data["permission_mode"] == "full" else "N"
        initial = DEFAULTS.copy()
        initial["default_settings"] = "\n".join(f"{k}={v}" for k, v in DEFAULT_RULES.items())
        super().__init__(data, initial=initial, label_suffix="", **kwargs)

    def clean(self):
        data = super().clean()
        if any(
            self.data.get(k) == "keep" for k in self.fields if isinstance(self.fields[k], forms.ChoiceField)
        ):
            raise forms.ValidationError("这是旧版表单，请刷新页面或导入配置文件，再核对会话权限。")
        if not self.errors:
            data["app_name"] = data["app_name"] or "RustDesk"
            try:
                validate(data)
            except ValueError as err:
                raise forms.ValidationError(str(err)) from None
        return data


PANELS = [
    (
        "basic",
        "基础配置",
        [
            (
                "构建目标",
                "platform version config_name app_name direction language android_id disable_installation disable_settings",
                "",
            ),
            (
                "服务器设置",
                "id_server server_port relay_server api_server public_key",
                "使用自建服务器时填写 ID 主机和公钥。中继端口默认为 21117，API 用于登录管理平台。",
            ),
        ],
    ),
    (
        "security",
        "连接与安全",
        [
            (
                "接入验证",
                "approve verification lan_discovery direct_ip wallpaper auto_close idle_minutes",
                "审批与直连策略会覆盖同名的本机设置。永久密码只在设备上设置。接入时移除壁纸仅用于 Windows 和支持该功能的 Linux 桌面。",
            ),
            (
                "客户端行为",
                "x_offline no_update image_quality view_style",
                "选择画质和缩放方式，仅影响作为控制端的显示效果。",
            ),
        ],
    ),
    (
        "permissions",
        "会话权限",
        [
            (
                "被控端权限",
                "permission_mode " + " ".join(PERMISSIONS),
                "自定义模式会锁定下列权限，已有客户端设置也会被覆盖。仅共享屏幕会禁止所有操作，完全访问会允许平台支持的所有操作。",
            )
        ],
    ),
    (
        "visual",
        "品牌与外观",
        [
            (
                "品牌信息",
                "company site_url download_url",
                "链接使用 HTTPS。自定义链接只修改客户端中的页面入口。",
            ),
            (
                "主题与配色",
                "theme theme_mode " + " ".join(COLORS),
                "颜色留空使用原版配色，选择颜色后可在右侧预览。",
            ),
        ],
    ),
    (
        "advanced",
        "高级设置",
        [
            (
                "配置规则",
                "default_settings override_settings",
                "每行写一项 key=value。默认值允许用户调整，强制值优先。「补齐默认项」只添加缺少的规则，保留已填的默认值和强制值。",
            )
        ],
    ),
]


def ui(form):
    panels = [
        (
            name,
            title,
            [(h, [form[k] for k in keys.split()], note) for h, keys, note in groups],
        )
        for name, title, groups in PANELS
    ]
    controls = {
        **{v: k for k, v in {**BASIC, **SECURITY, **PERMISSIONS}.items()},
        "access-mode": "permission_mode",
        "auto-disconnect-timeout": "idle_minutes",
        "conn-type": "direction",
        "disable-settings": "disable_settings",
        "disable-installation": "disable_installation",
        "app-name": "app_name",
    }
    catalog = []
    for key, (
        g,
        _,
        label,
        group,
        kind,
        sample,
        useful,
        owned,
        pro,
        missing,
    ) in CATALOG.items():
        reason = UNAVAILABLE.get(key, "")
        catalog.append(
            {
                "key": key,
                "label": label,
                "group": group,
                "kind": kind,
                "sample": sample if not reason else "",
                "useful": useful,
                "owned": owned or key in controls,
                "control": controls.get(key),
                "switch": REFERENCE_SWITCHES.get(key) if not reason and key not in controls else None,
                "pro": pro,
                "missing": missing,
                "reason": reason,
                "targets": PLATFORMS.get(key, []),
                "fixed": g in ("HARD_", "BUILTIN_"),
            }
        )
    return {
        "panels": panels,
        "ui": {
            "keys": catalog,
            "defaults": DEFAULTS,
            "default_rules": DEFAULT_RULES,
            "permissions": PERMISSIONS,
            "platforms": PLATFORMS,
            "colors": COLORS,
            "download_suffixes": {key: list(files.values()) for key, files in OUTPUTS.items()},
            "summaries": SUMMARY,
            "versions": PINS,
        },
    }
