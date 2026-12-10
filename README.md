# 课序：Agent Skill 课堂笔记生成系统

这是一个可直接运行的课堂学习工作台。界面覆盖登录注册、课程总览、课堂资料、Agent Skills、生成记录和学习成果，后端使用 FastAPI + SQLAlchemy，默认数据保存在 SQLite，也支持切换到 MySQL。

## 在线部署

[一键部署到 Render](https://render.com/deploy?repo=https://github.com/cmy1126/kexu-agent-learning-system) · [部署与模型配置说明](deploy/README.md)

Docker 将前后端一起部署，Render 自动提供 HTTPS 地址。配置包含付费实例和持久磁盘，费用由平台在创建时显示；需要你注册 Render 并确认。首次部署时填写管理员邮箱和初始密码，账号在服务对外开放前创建。

## 本地运行

需要 Python 3.12 和 Node.js 20.19+ 或 22.12+。克隆仓库后，在项目目录执行：

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
npm ci
npm run build
.\start.ps1
```

然后打开 <http://localhost:4181>。

FastAPI 自动接口文档：<http://localhost:4181/docs>

开发前端时可另开终端运行 `npm run dev`（`http://localhost:5173`），并保持 FastAPI 服务运行以提供 `/api` 接口。

首次运行时请在登录页面创建账号。密码使用 PBKDF2-SHA256 加盐哈希保存，业务接口需要 Bearer Token，课程、资料和生成记录按照用户隔离。启动脚本会读取项目根目录的 `.env`；也可以在 PowerShell 中直接设置 `KEXU_DATABASE_URL`。

源码仓库不包含本地数据库、已上传资料、密钥和语音模型。启动后自动创建数据库和表；本地语音转写首次使用时会下载模型，也可将模型权重放入 `storage/models/faster-whisper-large-v3/`。已有 `.env` 时请保留，不要重复复制覆盖。

GitHub 用于托管源码；完整应用需要运行 FastAPI 后端，不能仅通过 GitHub Pages 承载登录、数据库和转写功能。

## 配置大语言模型

登录后打开左侧“设置”，在“大语言模型”区域选择 OpenAI、DeepSeek、通义千问、Moonshot/Kimi 或其他 OpenAI 兼容接口，然后填写模型名和 API Key。保存后可以点击“测试连接”，下一次生成会自动使用当前账号的模型配置。

每位用户拥有独立配置。API Key 使用 Fernet 加密后保存在 MySQL 的 `user_llm_configs` 表中，页面和 API 不会回显密钥；加密主密钥默认保存在被 Git 忽略的 `storage/llm_config.key`。

服务器管理员仍可使用 `.env` 设置全局默认模型，供未配置个人模型的用户使用：

```text
KEXU_LLM_API_KEY=你的 API Key
KEXU_LLM_BASE_URL=https://api.openai.com/v1
KEXU_LLM_MODEL=你的账号实际可用且支持结构化输出的模型名
KEXU_LLM_TIMEOUT=60
KEXU_LLM_MAX_INPUT_CHARS=60000
```

重新运行 `start.ps1` 后访问 `/api/health`，可以查看全局模型是否加载。登录用户自己的配置通过 `/api/llm/config` 读取，接口只返回是否配置、服务商和模型名。

生成流程会先过滤重复资料；存在真实上传资料时，不再混入新账号自带的演示资料。资料页可以勾选本次生成范围，新上传或粘贴的资料会自动选中，避免工程伦理、程序设计等不同主题混在同一份笔记中。模型只能引用系统提供的 `S0001` 等来源编号，输出经过 Pydantic 校验并转换为真实文件名、PDF 页码、PPT 页码或 Word 段落。没有配置模型或模型请求失败时，系统会返回基于资料原文的抽取式结果，并在页面明确标记“本地抽取模式”。

## 切换到 MySQL

1. 确认 MySQL 服务已启动，并使用有权限的账号执行 `mysql_init.sql` 创建 `kexu` 数据库。
2. 复制 `.env.example` 为 `.env`，将 `KEXU_DATABASE_URL` 改为：

   ```text
   mysql+pymysql://root:你的密码@127.0.0.1:3306/kexu?charset=utf8mb4
   ```

3. 在项目目录执行迁移，脚本会保留原始主键、外键关联和资料内容：

   ```powershell
   $env:KEXU_DATABASE_URL = "mysql+pymysql://root:你的密码@127.0.0.1:3306/kexu?charset=utf8mb4"
   .\.venv\Scripts\python.exe .\migrate_sqlite_to_mysql.py
   ```

4. 重新运行 `.\start.ps1`。启动日志和 `/api/health` 会显示当前数据库类型为 `mysql`。

迁移脚本默认不会覆盖目标库已有数据；确认需要重新导入时才使用 `--replace`。密码只通过环境变量提供，不要提交到代码仓库。

## 已实现能力

- 课程工作区总览：课堂数量、学习时长、知识点和待复习内容统计
- 课堂资料：上传 MP3/WAV/PDF/PPTX/DOCX/TXT、粘贴文本、搜索过滤、删除资料
- 文档解析：PyMuPDF 按页提取 PDF，python-pptx 按幻灯片提取文字和表格，python-docx 按段落和表格提取 Word
- 来源定位：解析文本保留 `[PDF 第 N 页]`、`[PPT 第 N 页]`、`[Word 段落 N]` 等标记，生成结果可引用原文位置
- Agent Skills：课堂笔记、知识点、重点难点、习题、录音转写和文档解析 Skill 的配置视图
- 生成工作流：展示 Agent 编排过程、质量检查状态和多标签学习成果
- 学习成果：结构化笔记、知识点总结、重点难点、复习提纲和课后习题
- 大语言模型：OpenAI Python SDK、Responses API、Pydantic 结构化输出、失败重试和有来源约束的本地降级
- 模型接入设置：按用户选择服务商、加密保存 API Key、测试连接和移除配置
- 资料选择：支持生成接口传入可选 `material_ids`，默认自动去重并优先使用真实上传资料
- 结果操作：编辑、重新生成、导出 Markdown
- 本地持久化：课程资料和生成记录写入浏览器 `localStorage`
- 后端持久化：资料、任务、Skill 执行记录通过 SQLAlchemy 写入 SQLite 或 MySQL
- 文件归档：上传文件保存到 `storage\uploads`，数据库仅记录随机归档文件名
- API：`/api/health`、`/api/bootstrap`、`/api/materials`、`/api/tasks/generate`、`/api/history`、`/api/skills`、`/api/rag/search`
- 第七步能力：生成请求传入 `async_mode: true` 后返回 `queued`，通过 `GET /api/tasks/{id}` 轮询；`POST /api/rag/index` 重建课程索引，`GET /api/rag/search?q=...` 检索来源片段，`POST /api/tasks/{id}/quality` 获取引用覆盖率、完整度、扎根度和综合评分。
- 认证 API：`/api/auth/register`、`/api/auth/login`、`/api/auth/me`、`/api/auth/logout`
- 角色权限：课程成员可上传资料，学生只能删除自己上传的资料；课程教师可发布习题并通过 `/api/courses/{id}/quiz/analysis` 查看提交情况、客观题正确率、错题和薄弱知识点；管理员可以为课程添加或移除学生、设置账号角色。
- 课后习题：学生可作答并查看错题；选择题由系统自动评分，简答题需教师复核且不计入客观题正确率。
- 生成质量检查：检查引用覆盖、栏目完整度、内容细节和重复度；模型连接失败时明确标注原文抽取结果为“待改进”，不会误报语义整理已通过。
- Vue 3 前端：工作区迁移到 Vue 单文件组件和 Vite，按登录、课程、资料、学习成果、设置、习题、班级和助手组件拆分；异步任务通过状态接口轮询，资料上传和模型配置继续走现有权限保护的 FastAPI。
- 智能助手：登录后可在页面右下角打开对话助手，使用当前账号模型结合当前课程资料、RAG 检索片段、本人练习与生成记录进行答疑和学习分析；教师或管理员还可分析有权限课程的班级学情及学生薄弱点。后端按课程成员权限和用户身份筛选数据，只向模型提供分析所需摘要，不包含学生原始作答文本；助手只读数据，不修改课程内容。
- FastAPI 应用入口：`app\main.py`
- SQLAlchemy 数据模型与连接：`app\database.py`
- SQLite 到 MySQL 迁移：`migrate_sqlite_to_mysql.py`
- 文档解析入口：`app\document_parser.py`
- 大语言模型服务：`app\llm_service.py`
- 启动入口：`run.py` 和 `start.ps1`

## 后续接入点

当前版本已经完成 FastAPI、MySQL、登录注册、用户数据隔离、PDF/PPTX/DOCX 解析、大语言模型接入、录音转写，以及第七步的 RAG、异步任务和质量评估。RAG 使用 SQL 持久化的句子窗口和无外部依赖的词法排序，后续可替换为向量嵌入后端。扫描版 PDF 暂不包含 OCR。

## Vue 前端与回归测试

安装 Node.js 后执行 `npm ci`。本地开发时执行 `npm run dev`，再启动 FastAPI；发布静态版本前执行 `npm run build`，FastAPI 会自动提供 `dist/` 中的页面和资源。真实 Chrome 回归需安装 Chrome 或 Edge：

```powershell
npm run test:frontend
npm run build
```

前端回归会临时启动隔离 SQLite FastAPI 实例，通过浏览器验证注册、资料上传、异步生成和模型设置。后端冒烟测试和业务测试仍通过项目 Python 环境运行。

## 文档解析测试

```powershell
.\.venv\Scripts\python.exe -B .\tests\document_parsers.py
```

成功时输出 `DOCUMENT_PARSERS_OK`。上传接口还会返回 `parsing` 字段，其中包含解析器名称、总页数、成功提取页数、字符数和警告列表。
为兼容现有 MySQL `TEXT` 字段，原始解析文本仍会安全截断并返回警告；RAG 索引会将可用内容拆分为句子窗口存入 `rag_chunks` 表。

大语言模型管道测试不会发起真实 API 请求：

```powershell
.\.venv\Scripts\python.exe -B .\tests\llm_pipeline.py
```

成功时输出 `LLM_PIPELINE_OK`。
