"""管理台接口：用户管理列表、trace 管理列表与调用链详情。"""

from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select

from app.api.deps import DbSession
from app.core.exceptions import NotFoundError
from app.core.telemetry import force_flush_telemetry
from app.db import trace_store
from app.models import User
from app.schemas.admin import (
    AdminUserListOut,
    AdminUserOut,
    TraceDetailOut,
    TraceListOut,
)

router = APIRouter(prefix="/admin")


@router.get("/users", response_model=AdminUserListOut, tags=["admin"])
def list_users(
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str | None = Query(None, max_length=64),
) -> AdminUserListOut:
    stmt = select(User)
    count_stmt = select(func.count()).select_from(User)
    if keyword:
        pattern = f"%{keyword}%"
        condition = or_(
            User.username.ilike(pattern),
            User.phone.ilike(pattern),
            User.id.ilike(pattern),
        )
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    stmt = (
        stmt.order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    total = db.scalar(count_stmt) or 0
    users = db.scalars(stmt).all()
    return AdminUserListOut(
        items=[AdminUserOut.model_validate(user) for user in users],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/traces", response_model=TraceListOut, tags=["admin"])
def list_traces(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str | None = Query(None, max_length=128),
) -> TraceListOut:
    data = trace_store.list_traces(page=page, page_size=page_size, keyword=keyword)
    return TraceListOut.model_validate(data)


@router.get("/traces/{trace_id}", response_model=TraceDetailOut, tags=["admin"])
def get_trace_detail(trace_id: str) -> TraceDetailOut:
    # 先把 OTel 缓冲区的 span 刷入 trace 库，保证刚结束的请求也能看到完整调用链
    force_flush_telemetry(timeout_millis=1500)
    detail = trace_store.get_trace_detail(trace_id)
    if detail is None:
        raise NotFoundError("trace 不存在")
    return TraceDetailOut.model_validate(detail)
