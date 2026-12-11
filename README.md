# agent-dev

Agent 开发工作区（Python 3.11 + VS Code）。

## 快速开始

```powershell
cd D:\agent-dev
.\.venv\Scripts\Activate.ps1

# 打开 VS Code（已配置好解释器与 Ruff）
code .
```

> 若 PowerShell 提示禁止运行脚本：
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## 目录结构

```
agent-dev/
├── .venv/                 # 虚拟环境（不提交）
├── .vscode/               # 编辑器配置：解释器 / Ruff / pytest / 调试
├── app/                   # FastAPI 应用包
│   ├── main.py            # create_app、lifespan、/health
│   ├── core/              # 配置 / JWT / 异常
│   ├── api/               # deps + v1 路由（chat / conversations / files）
│   ├── models/            # SQLAlchemy ORM
│   ├── schemas/           # Pydantic 契约
│   ├── services/          # 编排、检索、PDF；rag/ 为原 RAG 实现
│   ├── tools/             # 工具：search_docs（知识库）、web_search（联网）
│   └── db/                # engine/session + alembic 迁移
├── tests/                 # pytest 测试
├── scripts/               # 运维/入口脚本（gradio_app.py 等）
├── examples/              # 独立示例
├── notebooks/             # Jupyter 实验
├── .env.example           # 环境变量模板（复制成 .env 使用）
├── pyproject.toml         # 项目元数据 + Ruff / pytest 配置
├── alembic.ini            # 数据库迁移配置
├── Dockerfile
└── .editorconfig
```

## 常用命令

| 目的 | 命令 |
|---|---|
| 启动 API | `uvicorn app.main:app --reload`（文档 `/docs`，探活 `/health`） |
| 启动问答页 | `python scripts\gradio_app.py` |
| 跑测试 | `pytest` |
| 跑测试（带覆盖率） | `pytest --cov=app --cov-report=term-missing` |
| 检查代码 | `ruff check .` |
| 自动修复 | `ruff check . --fix` |
| 格式化 | `ruff format .` |
| 数据库迁移 | `alembic revision --autogenerate -m "msg"` / `alembic upgrade head` |

VS Code 里：保存时自动格式化 + 自动整理 import；左侧「测试」面板可点击运行。

## FastAPI 服务

```powershell
pip install -e ".[rag,gradio,dev]"
uvicorn app.main:app --reload
```

- 会话/消息存 PostgreSQL，默认 `postgresql+psycopg://postgres:postgres@127.0.0.1:5432/qa_agent`
  （启动时会自动建表；正式环境改用 alembic 迁移）
- 知识库分块与向量存同一库的 `rag_chunks` 表（pgvector），检索走 `app/services/rag/pg_search.py`
- 接口：
  - `POST /api/v1/chat` 提问（不传 `conversation_id` 则自动建会话）
  - `GET/POST /api/v1/conversations`，`GET/DELETE /api/v1/conversations/{id}`
  - `GET/PUT /api/v1/settings` 读取/更新会话记忆模式
  - `POST /api/v1/files/upload`（pdf/txt/md）
- 当前未启用登录，`app/api/deps.py` 的 `get_current_user` 为认证预留位。

## agent 编排

对话入口在 `app/services/agent.py`，用 **LangGraph** 实现 ReAct 循环
（`langgraph`、`langchain`、`langchain-openai` 均已列入基础依赖）：

```
agent（模型决策） ──调用工具──> tools（search_docs / get_weather / web_search） ──> agent
        │直接回答 / 达到轮数上限
        v
      END / finalize（不带工具，兜底作答）
```

- **模型自主决定是否用工具**：常识、写作、推理类问题直接回答；事实类问题（法规、
  业务制度、文档内容等）由模型先调用 `search_docs`，提示词要求「不要凭记忆回答
  知识库里可能有的内容」
- **知识库优先，联网兜底**：`search_docs` 内部按阈值过滤（向量分
  ≥ `RETRIEVAL_MIN_VECTOR_SCORE` 或 BM25 分 ≥ `RETRIEVAL_MIN_BM25_SCORE`），
  无匹配时工具返回提示，模型再决定改用 `web_search` 或基于通用知识作答
- **最多 5 轮**：`AGENT_MAX_LOOPS` 控制模型决策轮数，达到上限仍在调工具时进入
  `finalize`，不再提供工具、强制基于已有信息作答
- 工具结果以 `ToolMessage` 回填，来源按「知识库优先、其次外部工具」写进 `sources`；
  知识库来源标注原分类，联网来源标为「联网搜索」，天气来源标为「天气 API」
- 联网搜索用**博查 Web Search API**（`BOCHA_API_KEY`），结果条数由 `WEB_SEARCH_MAX_RESULTS` 控制
- 实时天气用**和风天气 QWeather**（`QWEATHER_API_KEY` + `QWEATHER_API_HOST`）：城市名先经
  Open-Meteo 地理编码（免 key）换成经纬度，再查 `/weather/v1/current/{lat}/{lon}`（请求头
  `X-QW-Api-Key`，API Host 是账号专属域名），来源标为「天气 API」
- 新增工具只需在 `app/tools/` 定义并加入 `TOOLS` 列表，模型即可自主调用

流式接口仍是 `stream_answer`，通过 LangGraph 的 `stream_mode=["values", "messages"]`
只透出 `agent` / `finalize` 节点的正文 token，工具调用参数和中间决策不会发给前端。

## 会话记忆设置

前端左下角「设置」入口打开设置面板，可切换会话记忆模式，配置存在后端
`app_settings` 表（单用户应用，固定一行），接口为 `GET/PUT /api/v1/settings`。
每次提问时 `app/services/memory.py` 按模式把历史整理成模型上下文：

| 模式 | 行为 |
| --- | --- |
| `window` 滑动窗口 | 只保留最近 `MEMORY_WINDOW_MESSAGES` 条 |
| `token` Token 截断 | 从最新往前累加，超过 `MEMORY_MAX_TOKENS` 即停止（按字符数粗略估算） |
| `summary` 摘要 | 全部历史压缩成一段摘要，不再带原始消息 |
| `summary_buffer` 摘要 + 窗口 | 最近 N 条保留原文，更早的压缩成摘要 |

摘要结果落在 `conversation_memories` 表，按 `upto_message_id` 增量更新，不会每轮重算
整段对话；摘要调用失败时自动退化为只带最近窗口，问答不受影响。

如需其他框架可再额外安装：

```powershell
pip install -e ".[crewai]"                     # CrewAI
```

## 配置密钥

环境变量统一放在项目根目录的 **`.env`** 里（已被 `.gitignore` 排除，不会进版本库）：

```powershell
notepad .env      # 填入 DEEPSEEK_API_KEY 等
```

VS Code 会自动加载 `.env`（`python.envFile` 默认指向它），调试配置里也显式指定了 `envFile`。
在纯命令行脚本里用 `python-dotenv` 读取：

```python
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")
```

## 本地向量检索（完全离线，不依赖 API）

已装 `chromadb` + `sentence-transformers`，嵌入模型用 `BAAI/bge-small-zh-v1.5`（中文优化，512 维）。

```powershell
python examples\quickstart_chroma.py
```

输出示例（首次索引 5 条演示文档）：

```
集合 demo 共 5 条文档，落盘于 D:\agent-dev\data\chroma

查询：本地怎么把文本变成向量？

  1. [doc4] 距离=0.3363  sentence-transformers 可以在本地把文本转成向量，不需要调用 API。
  2. [doc2] 距离=0.5842  pgvector 让 PostgreSQL 直接支持向量检索，中小规模首选。
```

要点：

- **模型已下载到 `models/bge-small-zh-v1.5/`**（约 92 MB，已 gitignore），脚本优先用本地目录，所以**断网也能跑**
- 若要重新下载/换模型，删掉 `models/` 目录或改脚本里的 `MODEL_DIR`
- 向量库落盘在 `data/chroma/`（已 gitignore）
- 想换模型：改 `examples/quickstart_chroma.py` 的 `MODEL_DIR`；英文轻量可用 `sentence-transformers/all-MiniLM-L6-v2`（384 维）

### 踩过的两个坑（已修好，留档备查）

1. **HuggingFace 下载被墙/断流**：`.env` 里的 `HF_ENDPOINT=https://hf-mirror.com` 生效，但镜像会 302 到 xethub CDN，`huggingface_hub` 拉到一半会假死。解决办法是用 `curl` 断点续传直接下到本地 `models/` 目录。
2. **sentence-transformers 6.x 不认旧版 pooling 配置**：bge 系列的 `1_Pooling/config.json` 用的是旧字段 `word_embedding_dimension`，ST 6 改成了 `embedding_dimension` 且为必填，会报
   `TypeError: Pooling.__init__() missing 1 required positional argument`。
   已在 `models/bge-small-zh-v1.5/1_Pooling/config.json` 里按新格式写好（`{"embedding_dimension": 512, "pooling_mode": "mean"}`）。

## RAG 入库：语料分块 → 向量化 → PostgreSQL / Chroma

代码在 `app/services/rag/`，两套分块实现并存，便于对比：

| 版本 | 分块实现 | 入口 | 集合 |
|---|---|---|---|
| 自写版 | `chunker.py`（段落→句子→硬切→装箱） | `python -m app.services.rag.ingest_pg` | `rag_corpus` |
| 库版 | `chunker_lib.py`（`RecursiveCharacterTextSplitter`） | `python -m app.services.rag.ingest_lib` | `rag_corpus_lib` |

### PostgreSQL + pgvector（默认，API 检索走这里）

分块结果写入 `qa_agent` 库的 `rag_chunks` 表（一行一块，`embedding vector(512)` + HNSW 余弦索引），
按批向量化、按批 upsert，重复执行不会产生重复数据：

```powershell
# 试跑 3 篇
python -m app.services.rag.ingest_pg --limit 3 --reset

# 某个类别（--reset 只清该类别）
python -m app.services.rag.ingest_pg --category 04_法律法规 --reset

# 全量重建（100 篇，约 1.8 万块，CPU 耗时视机器而定）
python -m app.services.rag.ingest_pg --reset

# 检索（向量 + BM25 双路召回）
python -m app.services.rag.pg_search "诉讼时效是多久" --top-k 5
python -m app.services.rag.pg_search "诉讼时效是多久" --vector-only
```

### Chroma（保留用于对比）

```powershell
# 全量（100 篇，约 1.8 万块，CPU 耗时视机器而定）
python -m app.services.rag.ingest --reset
python -m app.services.rag.ingest_lib --reset

# 检索（两个集合都能查）
python -m app.services.rag.search "离家在外思念故乡的诗" --top-k 3
python -m app.services.rag.search "离家在外思念故乡的诗" --collection rag_corpus_lib
```

分块参数：`chunk_size=500`（最终块长度上限，含重叠）、`overlap=80`、`min_chunk=60`，均可用 `--chunk-size/--overlap` 覆盖。




## 下一步

- [ ] 在 `notebooks/` 建一个 `hello.ipynb`，选 `.venv` 内核试跑
- [ ] 装框架，写第一个 `create_agent` / `StateGraph`
- [ ] 接入 JWT 登录，按用户隔离会话
- [ ] `git init` 已有仓库后提交初始版本
