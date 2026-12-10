# Render 在线部署

[一键部署到 Render](https://render.com/deploy?repo=https://github.com/cmy1126/kexu-agent-learning-system)

本项目通过 Docker 同时提供 Vue 前端和 FastAPI API，无需单独购买服务器。Render 负责域名、HTTPS 和服务运行。本配置使用付费 Starter 实例与 1 GB 持久磁盘；最终费用以 Render 创建服务时展示的报价为准。此链接只是打开部署表单，不代表服务已经创建。

## 创建服务

1. 打开上方链接，注册或登录 Render，可使用 GitHub 登录。如果提示授权仓库，选择 `cmy1126/kexu-agent-learning-system`。
2. 创建 Blueprint，检查服务计划、Singapore 区域与磁盘费用。
3. 填写 `KEXU_BOOTSTRAP_ADMIN_EMAIL`（你的管理员邮箱）和 `KEXU_BOOTSTRAP_ADMIN_PASSWORD`（12–128 个字符，使用新密码）。管理员用户名默认为 `admin`。这些信息填写在 Render 表单里，不要提交到 GitHub。
4. 确认创建。等待构建和服务状态变成 Live，打开 Render 服务页显示的 `https://…onrender.com` 地址。地址可能被平台添加后缀，请以实际显示的地址为准。
5. 用 `admin` 和第 3 步设置的密码登录。普通注册只会创建学生账号。

管理员初始化只在空数据库上执行。修改环境变量中的初始密码不会重置已有账号密码。不要在已有部署上随意替换数据库或加密密钥。

## 模型和语音转写

登录后在系统的“设置”里选择模型服务商，填写模型名和 API Key，测试连接后即可生成学习成果及使用助手。云端无法访问你电脑上的 Ollama 或 `localhost` 服务，需要公网可达的模型 API。未配置模型时，笔记生成仍可使用本地抽取模式，助手会提示配置模型。

小规格实例默认不加载 Whisper 本地模型。需要语音转写时，在 Render 服务的 Environment 添加：

```text
KEXU_WHISPER_API_KEY=你的语音转写服务密钥
KEXU_WHISPER_BASE_URL=https://api.openai.com/v1
KEXU_WHISPER_MODEL=whisper-1
```

也可使用支持 Whisper 接口、`verbose_json` 和分段时间戳的兼容服务。对话模型 Key 不一定支持语音转写，两者需分别确认权限和费用。未设置语音 Key 时，其余页面仍能运行，转写会明确提示尚未配置。

## 验证与数据保存

- 打开 `https://你的域名/api/health`，应返回 `ok: true`。
- 登录后上传一段文本，生成学习成果并刷新页面，确认资料和记录保留。
- 在 Render 重启服务，再次登录确认资料还在。
- 数据库在 `/app/storage/kexu.sqlite3`，资料在 `/app/storage/uploads`，加密主密钥在 `/app/storage/llm_config.key`。三者应一起备份。删除服务或磁盘前先备份。

本方案只运行一个实例、一个 worker。异步生成任务在进程中执行，部署或重启会中断正在执行的任务，完成后的资料和成果保留。需要多人高并发时，再迁移到外部数据库、对象存储和任务队列。

仓库不包含你电脑的现有账号、数据库、录音、模型和 API Key，首次上线是独立的新环境。

## 在已有 Docker 主机运行

构建：`docker build -t kexu .`。创建本机私密环境文件（例如 `.env.deploy`）：

```text
KEXU_BOOTSTRAP_ADMIN_USERNAME=admin
KEXU_BOOTSTRAP_ADMIN_EMAIL=你的邮箱
KEXU_BOOTSTRAP_ADMIN_PASSWORD=填写12到128字符的新密码
```

启动：

```bash
docker run -d --name kexu --restart unless-stopped \
  --env-file .env.deploy -p 10000:10000 \
  -v kexu-data:/app/storage kexu
```

访问 `http://主机地址:10000`。Docker 命令本身不提供公网 HTTPS，Render 会自动提供 HTTPS。
