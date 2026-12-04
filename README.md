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

```powershell
copy .env.example .env
notepad .env      # 填入 DEEPSEEK_API_KEY 等
```

代码里用 `python-dotenv` 读取：

```python
from dotenv import load_dotenv

load_dotenv()  # 读取项目根目录 .env
```

## 下一步

- [ ] 在 `notebooks/` 建一个 `hello.ipynb`，选 `.venv` 内核试跑
- [ ] 装框架，写第一个 `create_agent` / `StateGraph`
- [ ] `git init` 已有仓库后提交初始版本
