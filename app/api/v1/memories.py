"""长期记忆管理接口：让用户能看到并删除被记住的内容。"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import DbSession
from app.models.long_term_memory import UserMemory
from app.schemas.memory import MemoryOut
from app.services import long_term_memory

router = APIRouter()


@router.get("", response_model=list[MemoryOut])
def list_memories(
    db: DbSession,
    include_superseded: bool = Query(default=False, description="是否包含已被替代的旧记忆"),
) -> list[UserMemory]:
    return long_term_memory.list_memories(db, include_superseded=include_superseded)


@router.delete("", status_code=204)
def clear_memories(db: DbSession) -> None:
    long_term_memory.clear_memories(db)


@router.delete("/{memory_id}", status_code=204)
def delete_memory(memory_id: int, db: DbSession) -> None:
    long_term_memory.delete_memory(db, memory_id)
