"""设置相关契约。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MemoryMode = Literal["window", "token", "summary", "summary_buffer"]


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    memory_mode: MemoryMode
    memory_window_messages: int
    memory_max_tokens: int
    long_term_memory_enabled: bool
    memory_recall_top_k: int
    memory_min_score: float


class SettingsUpdate(BaseModel):
    memory_mode: MemoryMode
    memory_window_messages: int = Field(default=10, ge=1, le=50)
    memory_max_tokens: int = Field(default=2000, ge=200, le=32000)
    long_term_memory_enabled: bool = True
    memory_recall_top_k: int = Field(default=5, ge=1, le=20)
    memory_min_score: float = Field(default=0.6, ge=0, le=1)
