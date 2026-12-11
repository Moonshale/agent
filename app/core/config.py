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
    max_context_messages: int = 10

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
