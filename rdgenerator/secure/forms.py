from django import forms

from .client import DEFAULTS, validate


def choice(label, *pairs):
    return forms.ChoiceField(label=label, choices=[("keep", "沿用原设置"), *pairs])


def permission(label):
    return choice(label, ("Y", "允许"), ("N", "禁止"))


class IntelForm(forms.Form):
    app_name = forms.CharField(
        label="应用名称", max_length=40, help_text="英文字母开头，只使用英文字母和数字。"
    )
    id_server = forms.CharField(
        label="ID 服务器", required=False, max_length=260, help_text="域名或 IPv4，可带端口。默认 21116。"
    )
    public_key = forms.CharField(
        label="服务器公钥", required=False, max_length=44, help_text="只使用 id_ed25519.pub 的内容。"
    )
    api_server = forms.CharField(
        label="HTTPS API", required=False, max_length=270, help_text="例如 https://console.example.com"
    )
    relay_server = forms.CharField(
        label="中继服务器",
        required=False,
        max_length=260,
        help_text="默认端口 21117。留空时使用 ID 服务器下发的地址。",
    )
    direction = forms.ChoiceField(
        label="连接方向", choices=[("both", "双向"), ("incoming", "仅被控"), ("outgoing", "仅主控")]
    )
    language = choice(
        "默认语言",
        ("zh-cn", "简体中文"),
        ("zh-tw", "繁體中文"),
        ("en", "English"),
        ("ja", "日本語"),
        ("ko", "한국어"),
    )
    theme = choice("主题", ("system", "跟随系统"), ("light", "浅色"), ("dark", "深色"))
    image_quality = choice("默认画质", ("balanced", "均衡"), ("best", "高清"), ("low", "优先响应"))
    view_style = choice("默认缩放", ("adaptive", "自适应"), ("original", "原始大小"))
    lan_discovery = permission("局域网发现")
    idle_minutes = forms.CharField(
        label="空闲断开（分钟）",
        required=False,
        max_length=5,
        help_text="留空沿用原设置，0 关闭，1 至 65535 分钟启用。",
    )
    keyboard = permission("键盘和鼠标")
    clipboard = permission("剪贴板")
    file_transfer = permission("文件传输")
    audio = permission("音频")
    default_settings = forms.CharField(
        label="默认设置",
        required=False,
        max_length=4096,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "enable-abr=Y;show-remote-cursor=Y"}),
    )
    override_settings = forms.CharField(
        label="强制设置",
        required=False,
        max_length=4096,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "enable-lan-discovery=N;theme=dark"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, initial=DEFAULTS.copy(), **kwargs)

    def clean(self):
        data = super().clean()
        if not self.errors:
            try:
                validate(data)
            except ValueError as exc:
                raise forms.ValidationError(str(exc)) from None
        return data
