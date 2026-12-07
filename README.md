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
├── src/agent_dev/         # 项目代码
├── tests/                 # pytest 测试
├── notebooks/             # Jupyter 实验
├── .env.example           # 环境变量模板（复制成 .env 使用）
├── pyproject.toml         # 项目元数据 + Ruff / pytest 配置
├── requirements-dev.txt   # 开发依赖
└── .editorconfig
```

## 常用命令

| 目的 | 命令 |
|---|---|
| 跑测试 | `pytest` |
| 跑测试（带覆盖率） | `pytest --cov=agent_dev --cov-report=term-missing` |
| 检查代码 | `ruff check .` |
| 自动修复 | `ruff check . --fix` |
| 格式化 | `ruff format .` |
| 查看已装包 | `pip list` |

VS Code 里：保存时自动格式化 + 自动整理 import；左侧「测试」面板可点击运行。

## 安装 agent 框架

框架没有预装，按需选一个（可共存）：

```powershell
pip install -e ".[langgraph]"                  # LangGraph + LangChain 核心
pip install -e ".[langchain]"                  # LangChain + OpenAI 接入
pip install -e ".[crewai]"                     # CrewAI
pip install langchain-openai langchain-deepseek # 具体模型接入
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

## RAG 入库：语料分块 → 向量化 → Chroma

代码在 `src/agent_dev/rag/`，两套分块实现并存，写入不同集合，便于对比：

| 版本 | 分块实现 | 入口 | 集合 |
|---|---|---|---|
| 自写版 | `chunker.py`（段落→句子→硬切→装箱） | `python -m agent_dev.rag.ingest` | `rag_corpus` |
| 库版 | `chunker_lib.py`（`RecursiveCharacterTextSplitter`） | `python -m agent_dev.rag.ingest_lib` | `rag_corpus_lib` |

```powershell
# 试跑 3 篇
python -m agent_dev.rag.ingest     --limit 3 --reset
python -m agent_dev.rag.ingest_lib --limit 3 --reset

# 全量（100 篇，约 1.8 万块，CPU 约 20 分钟）
python -m agent_dev.rag.ingest --reset

# 检索（两个集合都能查）
python -m agent_dev.rag.search "离家在外思念故乡的诗" --top-k 3
python -m agent_dev.rag.search "离家在外思念故乡的诗" --collection rag_corpus_lib
```

分块参数：`chunk_size=500`（最终块长度上限，含重叠）、`overlap=80`、`min_chunk=60`，均可用 `--chunk-size/--overlap` 覆盖。




## 下一步

- [ ] 在 `notebooks/` 建一个 `hello.ipynb`，选 `.venv` 内核试跑
- [ ] 装框架，写第一个 `create_agent` / `StateGraph`
- [ ] `git init` 已有仓库后提交初始版本
