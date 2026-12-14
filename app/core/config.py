"""应用配置：从项目根目录的 .env 读取，环境变量优先。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py 位于 app/core/，parents[2] 即项目根目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """集中管理配置，密钥全部来自环境变量。

    pydantic-settings 会自动把字段名映射成同名环境变量（大小写不敏感）：
    ``deepseek_api_key`` ← ``DEEPSEEK_API_KEY``。
    取值优先级：真实环境变量 > 项目根目录 ``.env`` > 这里的默认值。
    因此下面出现的字面量只是本地开发兜底，不是密钥来源。
    """

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "qa-agent"
    debug: bool = False

    # 会话/消息存储：本地 Docker 的默认值，生产用 DATABASE_URL 覆盖
    database_url: str = "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/qa_agent"

    # DeepSeek：密钥只从环境变量读取，代码里不留真实值
    deepseek_api_key: SecretStr = SecretStr("")
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"

    # 检索
    retrieval_top_k: int = 5
    # 知识库“命中”判定：向量分低于 min_vector_score 会被检索层丢弃，
    # 这里再补一道向量 / BM25 分门槛，避免无关块被当成命中而跳过联网搜索
    retrieval_min_vector_score: float = 0.6
    retrieval_min_bm25_score: float = 25.0
    # 精排：交叉编码器对 RRF 融合后的候选重打分，只改排序，不放松上面两道门槛
    retrieval_rerank_enabled: bool = True
    # 送精排的候选条数，交叉编码器逐对推理；实测 8 条约 0.9s，4 条约 0.44s
    retrieval_rerank_candidates: int = 8

    # 会话记忆的默认值；设置页面保存后会覆盖这里的默认值
    memory_window_messages: int = 10
    memory_max_tokens: int = 2000

    # 长期记忆：跨会话保存用户事实与偏好，默认开启
    long_term_memory_enabled: bool = True
    # 每次提问最多注入多少条长期记忆
    memory_recall_top_k: int = 5
    # 召回相似度门槛（0-1），低于该值的记忆不注入
    memory_min_score: float = 0.3

    # Agent 编排：知识库优先，未命中时联网搜索，最多循环轮数
    agent_max_loops: int = 5
    web_search_max_results: int = 5

    # 网络搜索：博查（Bocha）Web Search API
    bocha_api_key: SecretStr = SecretStr("")
    bocha_base_url: str = "https://api.bocha.cn"

    # 天气：和风天气（QWeather），API Host 在控制台「设置」中查看
    qweather_api_key: SecretStr = SecretStr("")
    qweather_api_host: str = ""

    # 上传
    upload_dir: Path = PROJECT_ROOT / "data" / "uploads"

    # 认证（当前未启用登录，字段预留给后续接入）
    # 必填：从环境变量 JWT_SECRET 读取，缺失时启动即报错，避免误用弱默认值
    jwt_secret: SecretStr
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60


@lru_cache
def get_settings() -> Settings:
    return Settings()
