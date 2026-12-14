"""长期记忆相关契约。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    content: str
    importance: int
    status: str
    source_conversation_id: int | None
    created_at: datetime
