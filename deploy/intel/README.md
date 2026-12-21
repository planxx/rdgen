# RDGen 中文加密构建

使用 Django 管理员登录独立的 HTTPS 站点。保留既有的 `rdgen-intel` 环境、`rdgen.intel_settings`、数据库和 `intel-mac-dmg.yml` 工作流路径。升级后通过站点提交，不能将明文参数填入 Actions。

| 站点选项 | 构建目标 | 交付格式 |
|---|---|---|
| Windows 64 位 | x86_64，Flutter | EXE，未签名 |
| Windows 32 位 | x86，Sciter | EXE，未签名，不支持 Flutter 配色和标志 |
| Linux | x86_64 | DEB |
| Android | ARM64 | APK，临时测试签名，不适合跨版本覆盖更新 |
| macOS | Intel 和 Apple 芯片并行，单次提交 | 两份 DMG，临时签名，未公证 |

## 使用说明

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
3. 生成一个仅限此仓库的 fine-grained personal access token，Actions 设为 Read and write，保留自动的 Metadata 读取权限。令牌只放在网站服务器的 `GHBEARER` 中。不要将其放入构建环境。

## 部署参考

使用独立域名、独立系统用户 rdgen 和 Python 3.12 虚拟环境。示例路径为 /opt/rdgen，程序代码不应允许服务用户写入。现有站点和 PHP 配置无需修改。

用管理员权限创建 /etc/rdgen/intel.env，仅 root 可读（0600）。以下为字段说明，不能直接用占位值启动。systemd 服务会自动选择 rdgen.intel_settings，管理命令也要选择同一设置。用独立随机数生成 SECRET_KEY。

| 变量 | 内容 |
|---|---|
| RDGEN_HOST | 专用域名，不含协议、端口或路径 |
| RDGEN_REPO | GitHub 所有者/仓库名 |
| RDGEN_BUILD_KEY | 与 GitHub 环境密钥相同的 64 位十六进制值 |
| GHBEARER | 仅限该仓库的 GitHub 令牌 |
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

使用 Node.js 24 和测试环境变量运行 `.venv/bin/python manage.py test rdgenerator.secure.checks`。离线测试使用模拟 GitHub、编译器和磁盘镜像。在线首次构建先用测试参数，确认公开页面无明文信息，站点登录后可下载，在 Intel Mac 上执行 `hdiutil verify` 检查磁盘映像并验证客户端。原来的 Run workflow 明文表单不再用于此工作流。
