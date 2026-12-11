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


class SettingsUpdate(BaseModel):
    memory_mode: MemoryMode
    memory_window_messages: int = Field(default=10, ge=1, le=50)
    memory_max_tokens: int = Field(default=2000, ge=200, le=32000)
