"""公共依赖：数据库会话与当前用户。"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from sqlalchemy.orm import Session

from app.core.exceptions import UnauthorizedError
from app.core.logging import user_id_var
from app.core.security import decode_access_token
from app.core.telemetry import annotate_current_span
from app.db.session import get_session
from app.models.user import User

_bearer = HTTPBearer(auto_error=False)


def get_db() -> Iterator[Session]:
    yield from get_session()


def resolve_user(db: Session, token: str | None) -> User:
    """把 JWT 换成用户；SSE / WebSocket 拿不到请求头时直接传查询参数里的 token。"""
    if not token:
        raise UnauthorizedError("请先登录")
    try:
        payload = decode_access_token(token)
    except PyJWTError as exc:
        raise UnauthorizedError("登录已失效，请重新登录") from exc
    user = db.get(User, str(payload.get("sub") or ""))
    if user is None or not user.is_active:
        raise UnauthorizedError("账号不存在或已停用")
    user_id_var.set(user.id)
    annotate_current_span({"enduser.id": user.id})
    return user


def get_current_user(
    db: Annotated[Session, Depends(get_db)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    return resolve_user(db, credentials.credentials if credentials is not None else None)


DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
