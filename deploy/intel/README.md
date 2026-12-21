# RDGen 的 Intel Mac 加密构建

适用于独立的公开仓库和自建 HTTPS 站点。入口由 Django 管理员登录保护。只提供 RustDesk 1.5.5 Intel Mac 构建，沿用 18 个字段及 33 个高级设置。原版其他平台工作流、原版服务器 URL 和 Docker 镜像没有这些保护。请勿用它们提交私密配置。

## 运行方式

- 在自建站点填写参数。站点校验配置并将其填充到固定长度，使用 AES-256-GCM 加密，调用 master 分支的 intel-mac-dmg.yml。GitHub 表单只保留 encrypted_request，勿在该框粘贴明文。站点只保存随机盐和任务编号等索引，GitHub Token 只在服务器使用。
- GitHub 环境密钥只交给解封步骤。HKDF-SHA256 根据随机盐和不同用途派生独立的配置密钥、安装包密钥。请求最长有效 6 小时。安装包同时绑定仓库和 GitHub 运行编号。已过期的任务需要在网站重新提交。
- 只有 Intel 作业在构建时使用真实参数。它检查 x86_64 架构、临时签名并验证 DMG，然后上传 intel-dmg-sealed，ZIP 里只有 installer.dmg.enc，保留 7 天。通用 bridge-artifact 只含上游桥接代码。公开日志只提供定制构建阶段的固定错误信息。请勿开启调试日志。
- 管理员在网站下载时，站点通过 GitHub API 获取指定运行的加密文件，完整校验后才向浏览器返回 DMG。网站无需接收外部上传或 GitHub 回调。单包上限 512 MiB，确保临时目录有足够空间。
- 加密保护公开输入和公开下载，无法防范恶意的仓库写入者、被入侵的构建机或依赖。保护 master 和工作流修改权限，限制网站管理员，勿写入永久密码、访问令牌或私钥。运行时间、发起人、任务状态、密文及大致包大小仍可能公开。安装后用户能够读取客户端内嵌的服务器信息。临时签名未经 Apple 公证。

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
