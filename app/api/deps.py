"""公共依赖：数据库会话与当前用户。"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db.session import get_session


def get_db() -> Iterator[Session]:
    yield from get_session()


def get_current_user() -> None:
    """认证预留：当前为匿名访问，接入认证后改为解析 JWT 并返回用户。"""
    return None


DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[None, Depends(get_current_user)]
