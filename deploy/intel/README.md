# RDGen 中文加密构建

使用 Django 管理员登录独立的 HTTPS 站点。保留既有的 `rdgen-intel` 环境、`rdgen.intel_settings`、数据库和 `intel-mac-dmg.yml` 工作流路径。升级后通过站点提交，不能将明文参数填入 Actions。

| 站点选项 | 单次提交的预期输出 | 下载文件名示例 |
|---|---|---|
| Windows 64 位 | EXE、MSI，未签名 | `Example.exe`、`Example.msi` |
| Windows 32 位 | Sciter EXE，未签名 | `Example.exe` |
| Linux | x86_64、aarch64 各有 DEB、RPM、SUSE RPM、AppImage、Flatpak，另有一份 x86_64 Arch Linux 包 | `Example-suse-aarch64.rpm`、`Example-x86_64.pkg.tar.zst` 等共 11 份 |
| Android | ARM64、x86_64 和 ARMv7，APK 临时测试签名 | `Example-aarch64.apk`、`Example-x86_64.apk`、`Example-armv7.apk` |
| macOS | Intel 和 Apple 芯片，DMG 临时签名，未公证 | `Example-x86_64.dmg`、`Example-aarch64.dmg` |

下载前缀取配置名称。留空时取应用名称，两项都留空时取 `RustDesk`。确认提交时可以预览文件名。任务编号用于区分记录和校验加密包，不写入下载文件名。历史任务重新下载也使用新命名。两个 Windows 版本的 EXE 同名，请分目录保存。

`rdgenerator/secure/outputs.json` 对应上游 `bryangerlach/rdgen@41780733740e` 的文件清单。每个键关联独立的加密安装包。不要把明文文件、应用名或配置名放入公开的工件或日志。每种格式都应通过对应的打包工具生成。

Linux 使用原生 x86_64 和 ARM64 两台构建机，先生成两份 DEB。后续九个任务分别验证和解密同次构建中对应架构的 DEB，使用 RustDesk 的 RPM、SUSE、PKGBUILD、AppImage 或 Flatpak 配方打包。AppImage 由 x86_64 构建机按目标架构生成。此工作流使用 Ubuntu 22.04 编译，未保证兼容更旧的 glibc。Android 的临时测试签名不适合跨构建覆盖更新。

任务页只允许下载本次选择的平台和实际存在的加密包。未生成或过期的格式没有下载链接。部分任务失败时可以下载剩下的文件。新工作流与网站端需同步部署。旧记录沿用当时的交付范围。只改文件名无需重新编译，补充旧任务没有生成的格式需要新建构建。

## 使用说明

- 通过本站提交的新构建共用 `rdgenerator/secure/client.py`。ID 主机、端口、公钥和填写的 HTTPS API 写入 RustDesk 的内置服务器配置。新配置下解锁「ID/中继服务器」时，输入框只显示本机或策略设置的值，允许手动修改。旧配置可能继续生效。构建参数全部留空时保留 RustDesk 原有服务器。
- 中继建议留空，由 ID 服务器在连接时提供客户端可达的中继地址。若在基础表单明确指定中继，则它优先于自动下发，手动设置仍可覆盖。高级规则中的 `relay-server` 仍作为普通配置项处理。内置地址和公钥可从客户端读取，不适合存放凭据。更新构建逻辑不会改动已有安装包。
- 新建配置按 RDGen 1.5.5 页面预选 Windows 64 位、双向连接、自定义权限和跟随系统的主题。macOS 仍只有一个入口。二值权限仅显示允许和禁止，本机安装与设置默认允许，远程修改配置默认禁止。支持的平台默认允许接入时移除壁纸。
- Windows 64 位的 12 项会话权限默认允许 11 项，包括摄像头、终端、文件传输和远程重启。这些权限会写入强制设置，覆盖设备已保存的同名选项。请按现场需求调整后再提交。其他平台只写入适用项。
- 可以导入参考站和上版 JSON。旧版未指定的选项会转换为本版明确的默认值，导入后请核对。高级设置与表单权限冲突时会阻止提交。参考站的第三方 API 延迟补丁不导入，客户端保留与 ID 服务器的安全握手。
- 选择平台和版本。版本对应 `catalog.py` 和 `runner.mjs` 中的固定提交，开发版也使用固定快照。更新时要同步修改两个文件并验证桥接及编译工具版本。
- 高级设置有 150 项中文索引，按键名、中文名称或分组查找。130 项允许按值类型录入，其他条目列明限制。可写入不代表所有版本或服务端都实现该功能，专业版选项需要相应后端。仅 Windows 和受支持的 Linux 桌面提供接入时移除壁纸。保留客户端提示和系统授权，不内置访问凭据，不使用替换加密握手的旧补丁。
- 导入旧版 JSON 时核对跳过的字段。导出文件在浏览器本地生成，包含地址、公钥和所选的客户端品牌图，按敏感配置保管。站点标识独立存放在 `STATIC_ROOT/studio/mark.webp` 和 `wordmark.webp`，未提供时仅显示文字，不会自动加入客户端。
- 上传图标或标志请使用 PNG，每张最多 2 MiB。服务器以独立随机密钥加密图片，在数据库同级目录 `sealed-art` 暂存。构建机通过 HTTPS 的 `/build-assets/` 及临时授权头获取密文。授权有效期 6 小时，过期文件在请求或下次访问构建页时清理。需要允许 GitHub 托管构建机访问此路径，保留 Authorization 请求头，不记录请求体和敏感头。
- 提交只发送填充至固定长度的 AES-256-GCM 密文。HKDF 派生用途独立的配置和安装包密钥。调度阶段校验请求并选择可信的构建矩阵。架构、源码提交、运行时间和文件大小等元数据公开，应用名称、服务器参数不写入作业名称和日志。网站的数据库记录配置名或应用名、平台、版本、请求标识和运行编号。
- macOS 两个架构分别校验、封装和加密，其中一个失败不取消另一个。生成通用桥接代码的任务不接触配置。加密安装包在 Actions 保留 7 天，网站检查任务来源并完整解密校验后提供下载。升级前的 Intel 记录保留原下载流程。
- 构建机和最终客户端均会接触明文，请限制仓库的写入权限并审核依赖。不要在站点输入服务器私钥、Token 或密码。不要开启调试日志。密钥轮换后旧安装包将无法通过新密钥解密。

## 配置 GitHub

1. 仓库 Settings → Environments → New environment，名称为 `rdgen-intel`。在 Deployment branches and tags 下选择 Selected branches and tags，只允许 Branch `master`。可额外启用审批。
2. 在本地用密码管理器生成 32 字节随机数（64 位十六进制），保存在密码管理器及服务器的受限配置中。在该环境的 Environment secrets 添加同值 `RDGEN_BUILD_KEY`。不要放到 Variables、表单、Git 历史、聊天或日志中。不要与其他项目共用。轮换前先下载仍需保留的文件，旧密钥和站点任务记录丢失会使旧包无法通过站点解密。
3. 长期运行的站点推荐安装私有 GitHub App。只为目标仓库授权 Actions 读写和默认的 Metadata 读取，关闭 Webhook 和用户 OAuth。原有站点可继续使用单仓库、相同权限的 fine-grained personal access token。两种认证方式只能启用一种，认证材料均只在服务器上配置。

### 使用 GitHub App

在应用设置中生成 PEM 私钥，用安全通道传到服务器的 /etc/rdgen/github-app.pem，目录和文件归 root 所有，分别为 0700 和 0600。不得放进仓库、网站或 Actions。记录应用的 Client ID（也可使用数字 App ID）和目标仓库的安装 ID。私钥是长期凭据，需要单独保护和定期轮换。保留原来的 RDGEN_BUILD_KEY 和任务数据库。

从 intel.env 移除 GHBEARER，填入 RDGEN_APP_ID 和 RDGEN_APP_INSTALLATION。使用 systemd 的 LoadCredential 为 rdgen-intel.service 和 rdgen-archive.service 各增加以下独立配置。Web 的 RDGEN_APP_ACCESS 设为 write，归档服务改为 read。两个进程使用同一 App，权限区分作用于各自申请的短期令牌。

```ini
[Service]
LoadCredential=rdgen-app.pem:/etc/rdgen/github-app.pem
Environment=RDGEN_APP_ACCESS=write
```

重新加载 systemd 并重启 Web。在下一次归档任务启动时新设置生效。通过服务管理器启动在线管理命令时同样需要传入凭据。应用只对当前仓库申请指定 Actions 权限的令牌，保存在进程内存中。有效期剩余五分钟以内时，下一个请求会主动换取新令牌。读取遇到 401 会重试一次，提交构建不会重试。访问本地归档不触发令牌申请。失败时不回退到个人令牌。先验证新构建的提交和加密归档，再撤销旧令牌。

用 `.venv/bin/python manage.py test rdgenerator.secure.app_checks` 运行离线签名、权限、刷新及异常测试。

## 部署参考

使用独立域名、独立系统用户 rdgen 和 Python 3.12 虚拟环境。示例路径为 /opt/rdgen，程序代码不应允许服务用户写入。现有站点和 PHP 配置无需修改。

用管理员权限创建 /etc/rdgen/intel.env，仅 root 可读（0600）。以下为字段说明，不能直接用占位值启动。systemd 服务会自动选择 rdgen.intel_settings，管理命令也要选择同一设置。用独立随机数生成 SECRET_KEY。

| 变量 | 内容 |
|---|---|
| RDGEN_HOST | 专用域名，不含协议、端口或路径 |
| RDGEN_REPO | GitHub 所有者/仓库名 |
| RDGEN_BUILD_KEY | 与 GitHub 环境密钥相同的 64 位十六进制值 |
| GHBEARER | 仅限该仓库的 GitHub 个人令牌。App 模式下删除此项 |
| RDGEN_APP_ID | App 模式下的 Client ID 或数字 App ID |
| RDGEN_APP_INSTALLATION | App 模式下的数字安装 ID |
| SECRET_KEY | 独立生成的 Django 密钥，建议 80 位随机十六进制值 |

```bash
cd /opt/rdgen
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-intel.txt
install -d -m 0700 -o rdgen -g rdgen /var/lib/rdgen
```

管理命令在已加载受限环境变量的终端中运行。不要在共享终端显示配置或使用 shell 调试输出。让 rdgen 用户执行数据库迁移和创建管理员，静态文件由部署用户生成，并确保 Nginx 可读取 intel-static。备份数据库、Django 密钥和构建密钥时采用受限存储。

```bash
export DJANGO_SETTINGS_MODULE=rdgen.intel_settings
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py check --deploy
```

安装同目录中的 rdgen-intel.service。仅监听本机 127.0.0.1:8782。将 nginx-locations.conf 合并到独立的 HTTPS 虚拟主机，限制管理来源或配置登录限速。不要将仓库目录设为静态根目录，不记录请求正文、Cookie 或授权头。根据实际域名管理 HSTS，此配置不强制覆盖子域，也不申请浏览器预加载。

## 验收

使用 Node.js 24 和测试环境变量运行 `.venv/bin/python manage.py test rdgenerator.secure.checks`。离线测试使用模拟 GitHub、编译器和磁盘镜像。在线验收请依次提交各平台，核对任务页的架构、文件数、下载文件名及安装包内容，并在相应设备上试装。原来的 Run workflow 明文表单不再用于此工作流。

## 本地加密归档

仅供使用独立设置的站点启用。部署前备份数据库，用受限的独立位置保管原构建密钥。不要将密钥或站点的导入清单提交到仓库。

- 归档位于 SQLite 数据库同级的 `archive/`，目录权限 0700，归档文件 0600。必须置于 Web 根目录之外，禁止通过静态路径或 Nginx 别名直接提供。
- 服务只处理本机数据库中登记的任务。每份文件按任务编号和变体分开存放。写入前核对 GitHub 来源、压缩包和加密载荷，验证认证标签并计算明文 SHA-256。解密时沿用原任务标识及密钥，验证后才返回响应。
- 磁盘上长期保留的是 `installer.enc` 和校验记录。摘要是解密后安装包的 SHA-256。任务页和 `/archive/` 都要求登录且具备超级管理员权限。查看归档不依赖 GitHub。未归档的文件仍可按原方式从 GitHub 下载。
- 专用部署程序初始化历史清单并固定首次导入的包。对于仅从新任务开始归档的全新站点，配置环境变量后，由服务用户执行下方初始化命令一次。已有归档时保留原索引，禁止重新初始化。

```bash
.venv/bin/python manage.py shell -c 'from rdgenerator.models import GithubRun; from rdgenerator.secure.archive import initialize; initialize(GithubRun.objects.order_by("-pk").values_list("pk",flat=True).first() or 0, {})'
```

将同目录的 rdgen-archive.service 里的 /opt/rdgen 替换为实际站点目录。核对用户、环境文件与状态目录后安装两个单元。启动定时器，检查服务运行结果。

```bash
systemctl daemon-reload
systemctl enable --now rdgen-archive.timer
systemctl start rdgen-archive.service
systemctl list-timers rdgen-archive.timer
journalctl -u rdgen-archive.service -n 30 --no-pager
```

定时器在上次检查结束后约三分钟再运行，独占锁防止重复抓取。未完成的任务等待下一轮。成功归档的文件不会再次下载。首次导入中断后重新执行原部署程序。用服务用户和对应的受限环境运行 `.venv/bin/python -B -m rdgenerator.secure.archive_worker --verify`，可离线检查现有文件和首次导入清单。运行 `.venv/bin/python manage.py test rdgenerator.secure.archive_checks` 可执行独立的合成数据测试。

默认不自动删除。按天清理从归档时间计算，受保护的首次导入文件不参与自动清理。管理员手动移除时必须输入对应任务编号。移除仅影响本地文件，同时保留标记，阻止定时器再次下载。需要恢复时从可信备份还原。

备份时暂停归档任务和站点写入，将 archive 整个目录、SQLite 一致性快照和站点版本一同保存。原构建密钥另行安全备份，恢复时保持仓库标识和密钥相同。保留本机密文不能防止磁盘故障或密钥丢失。
