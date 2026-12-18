"""独立 Trace 库：保存请求元数据与 OTel span，供管理台查询调用链。"""

from __future__ import annotations

import json
import sys
import threading
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    func,
    or_,
    select,
)
from sqlalchemy.engine import Engine

from app.core.config import Settings, get_settings
from app.db.bootstrap import ensure_postgres_database

trace_metadata = MetaData()
trace_records = Table(
    "trace_records",
    trace_metadata,
    Column("trace_id", String(32), primary_key=True),
    Column("query", Text, nullable=False, default=""),
    Column("answer", Text, nullable=False, default=""),
    Column("info_type", String(64), nullable=False, default="通用问答"),
    Column("request_time", DateTime(timezone=True), nullable=False),
    Column("user_id", String(64), nullable=True),
    Column("outcome", String(32), nullable=True),
    Column("duration_ms", Float, nullable=True),
    Index("ix_trace_records_request_time", "request_time"),
)
trace_spans = Table(
    "trace_spans",
    trace_metadata,
    Column(
        "id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    ),
    Column("trace_id", String(32), nullable=False),
    Column("span_id", String(16), nullable=False),
    Column("parent_span_id", String(16), nullable=True),
    Column("name", String(128), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("start_time", DateTime(timezone=True), nullable=False),
    Column("end_time", DateTime(timezone=True), nullable=False),
    Column("duration_ms", Float, nullable=False),
    Column("attributes", JSON),
    Column("status_code", String(16), nullable=False, default="UNSET"),
    Column("status_message", Text, nullable=True),
    Index("ix_trace_spans_trace_id", "trace_id"),
)

_lock = threading.Lock()
_engine: Engine | None = None


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def init_trace_store(settings: Settings) -> bool:
    """初始化独立 trace 库并建表；不可用时只打印告警，不影响主服务。"""
    global _engine
    if not settings.trace_db_enabled:
        return False
    with _lock:
        if _engine is not None:
            return True

    engine: Engine | None = None
    try:
        ensure_postgres_database(settings.trace_database_url)
        engine = create_engine(settings.trace_database_url, pool_pre_ping=True)
        trace_metadata.create_all(bind=engine)
    except Exception as exc:
        if engine is not None:
            engine.dispose()
        message = f"[trace-store] trace 库不可用，已跳过链路入库: {type(exc).__name__}: {exc}"
        print(message[:300], file=sys.stderr)
        return False

    with _lock:
        if _engine is None:
            _engine = engine
        else:
            engine.dispose()
    return True


def shutdown_trace_store() -> None:
    global _engine
    with _lock:
        engine = _engine
        _engine = None
    if engine is not None:
        engine.dispose()


def _get_engine() -> Engine | None:
    if _engine is not None:
        return _engine
    if init_trace_store(get_settings()):
        return _engine
    return None


def record_trace_turn(
    *,
    trace_id: str,
    query: str,
    answer: str,
    info_type: str,
    request_time: datetime,
    user_id: str | None = None,
    outcome: str | None = None,
    duration_ms: float | None = None,
) -> None:
    """写入/更新一条对话 trace 的列表元数据。"""
    engine = _get_engine()
    if engine is None:
        return
    values = {
        "query": query,
        "answer": answer,
        "info_type": info_type,
        "request_time": request_time,
        "user_id": user_id,
        "outcome": outcome,
        "duration_ms": duration_ms,
    }
    try:
        with engine.begin() as conn:
            exists = conn.execute(
                select(trace_records.c.trace_id).where(trace_records.c.trace_id == trace_id)
            ).scalar()
            if exists:
                conn.execute(
                    trace_records.update()
                    .where(trace_records.c.trace_id == trace_id)
                    .values(**values)
                )
            else:
                conn.execute(trace_records.insert().values(trace_id=trace_id, **values))
    except Exception as exc:
        message = f"[trace-store] 写入 trace 记录失败: {type(exc).__name__}: {exc}"
        print(message[:300], file=sys.stderr)


def _record_item(row: Any) -> dict[str, Any]:
    return {
        "trace_id": row["trace_id"],
        "query": row["query"],
        "answer": row["answer"],
        "info_type": row["info_type"],
        "request_time": row["request_time"],
        "user_id": row["user_id"],
        "outcome": row["outcome"],
        "duration_ms": row["duration_ms"],
    }


def _pick_error_summary(spans: list[dict[str, Any]]) -> str | None:
    """优先取最靠近根因的 ERROR span 描述（llm/tool 先于外层 chat.turn）。"""
    errors = [span for span in spans if span.get("status_code") == "ERROR"]
    if not errors:
        return None
    priority = {"llm.call": 0, "tool.call": 0, "memory.extract": 1, "chat.turn": 3}
    errors.sort(key=lambda span: priority.get(span.get("name") or "", 2))
    for span in errors:
        attrs = span.get("attributes") or {}
        message = attrs.get("error.message") or span.get("status_message")
        if message:
            return str(message)
    return "调用失败（未记录原因）"


def _aggregate_spans(spans: list[dict[str, Any]]) -> dict[str, Any]:
    """从 span 聚合整轮 trace：token、模型、工具、重试次数与失败摘要。"""
    models: list[str] = []
    tools: list[str] = []
    retry_count = 0
    for span in spans:
        attrs = span.get("attributes") or {}
        model = attrs.get("llm.model")
        if isinstance(model, str) and model and model not in models:
            models.append(model)
        tool = attrs.get("tool.name")
        if isinstance(tool, str) and tool and tool not in tools:
            tools.append(tool)
        retry_count += _as_int(attrs.get("llm.retry_count"))
        if attrs.get("tool.is_retry") is True:
            retry_count += 1
    input_tokens = sum(_as_int(span.get("input_tokens")) for span in spans)
    output_tokens = sum(_as_int(span.get("output_tokens")) for span in spans)
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "models": models,
        "tools": tools,
        "retry_count": retry_count,
        "error_summary": _pick_error_summary(spans),
    }


def list_traces(
    *, page: int = 1, page_size: int = 20, keyword: str | None = None
) -> dict[str, Any]:
    engine = _get_engine()
    if engine is None:
        return {"items": [], "total": 0, "page": page, "page_size": page_size}
    stmt = select(trace_records)
    count_stmt = select(func.count()).select_from(trace_records)
    if keyword:
        pattern = f"%{keyword}%"
        condition = or_(
            trace_records.c.trace_id.ilike(pattern),
            trace_records.c.query.ilike(pattern),
            trace_records.c.answer.ilike(pattern),
            trace_records.c.info_type.ilike(pattern),
        )
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)
    stmt = (
        stmt.order_by(trace_records.c.request_time.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    with engine.connect() as conn:
        total = conn.execute(count_stmt).scalar() or 0
        rows = conn.execute(stmt).mappings().all()
        trace_ids = [row["trace_id"] for row in rows]
        spans_by_trace: dict[str, list[dict[str, Any]]] = {tid: [] for tid in trace_ids}
        if trace_ids:
            span_rows = (
                conn.execute(
                    select(trace_spans).where(trace_spans.c.trace_id.in_(trace_ids))
                )
                .mappings()
                .all()
            )
            for span_row in span_rows:
                spans_by_trace[span_row["trace_id"]].append(_span_item(span_row))
    items = []
    for row in rows:
        item = _record_item(row)
        item.update(_aggregate_spans(spans_by_trace.get(item["trace_id"], [])))
        if item.get("outcome") == "error" and not item.get("error_summary"):
            item["error_summary"] = "生成失败（未记录错误详情）"
        items.append(item)
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


_HIDDEN_SPAN_SUFFIXES = (
    " http send",
    " http receive",
    " websocket send",
    " websocket receive",
)


def _is_internal_span(name: str, attributes: Mapping[str, Any] | None) -> bool:
    """低层数据库操作与 ASGI 收发 span 属于实现细节，不进入管理台调用链。"""
    attrs = attributes or {}
    if any(key in attrs for key in ("db.system", "db.statement", "db.system.name")):
        return True
    if name.endswith(_HIDDEN_SPAN_SUFFIXES):
        return True
    event_type = attrs.get("asgi.event.type")
    return isinstance(event_type, str) and event_type.startswith(("http.", "websocket."))


def _visible_spans(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """过滤历史数据里的内部 span，并把被隐藏父节点的子节点挂回最近的可见祖先。"""
    if not spans:
        return []
    hidden_ids = {
        span["span_id"]
        for span in spans
        if _is_internal_span(span["name"], span.get("attributes"))
    }
    if not hidden_ids:
        return spans
    parents = {span["span_id"]: span.get("parent_span_id") for span in spans}
    visible: list[dict[str, Any]] = []
    for span in spans:
        if span["span_id"] in hidden_ids:
            continue
        parent_id = span.get("parent_span_id")
        visited = {span["span_id"]}
        while parent_id in hidden_ids and parent_id not in visited:
            visited.add(parent_id)
            parent_id = parents.get(parent_id)
        if parent_id in hidden_ids or parent_id not in parents:
            parent_id = None
        visible.append({**span, "parent_span_id": parent_id})
    return visible


def _span_item(row: Any) -> dict[str, Any]:
    attrs = dict(row["attributes"]) if isinstance(row["attributes"], dict) else {}
    input_text = attrs.pop("span.input", "")
    output_text = attrs.pop("span.output", "")
    raw_output_text = attrs.pop("span.raw_output", "")
    input_tokens = _as_int(attrs.get("llm.usage.input_tokens"))
    output_tokens = _as_int(attrs.get("llm.usage.output_tokens"))
    return {
        "span_id": row["span_id"],
        "parent_span_id": row["parent_span_id"],
        "name": row["name"],
        "kind": row["kind"],
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "duration_ms": row["duration_ms"],
        "attributes": attrs,
        "input": input_text if isinstance(input_text, str) else "",
        "output": output_text if isinstance(output_text, str) else "",
        "raw_output": raw_output_text if isinstance(raw_output_text, str) else "",
        "status_code": row["status_code"],
        "status_message": row["status_message"],
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
    }


def get_trace_detail(trace_id: str) -> dict[str, Any] | None:
    engine = _get_engine()
    if engine is None:
        return None
    with engine.connect() as conn:
        record = (
            conn.execute(
                select(trace_records).where(trace_records.c.trace_id == trace_id)
            )
            .mappings()
            .first()
        )
        if record is None:
            return None
        rows = (
            conn.execute(
                select(trace_spans)
                .where(trace_spans.c.trace_id == trace_id)
                .order_by(trace_spans.c.start_time.asc(), trace_spans.c.id.asc())
            )
            .mappings()
            .all()
        )
    detail = _record_item(record)
    spans = _visible_spans([_span_item(row) for row in rows])
    detail.update(_aggregate_spans(spans))
    if detail.get("outcome") == "error" and not detail.get("error_summary"):
        detail["error_summary"] = "生成失败（未记录错误详情）"
    detail["spans"] = spans
    return detail


def _ns_to_datetime(ns: int) -> datetime:
    return datetime.fromtimestamp(ns / 1_000_000_000, UTC)


def _span_to_row(span: ReadableSpan) -> dict[str, Any]:
    context = span.context
    parent = span.parent
    parent_span_id = (
        f"{parent.span_id:016x}" if parent is not None and parent.is_valid else None
    )
    start_ns = span.start_time or 0
    end_ns = span.end_time or start_ns
    attributes = dict(span.attributes or {})
    return {
        "trace_id": f"{context.trace_id:032x}",
        "span_id": f"{context.span_id:016x}",
        "parent_span_id": parent_span_id,
        "name": span.name,
        "kind": span.kind.name if span.kind is not None else "INTERNAL",
        "start_time": _ns_to_datetime(start_ns),
        "end_time": _ns_to_datetime(end_ns),
        "duration_ms": round((end_ns - start_ns) / 1_000_000, 3),
        "attributes": _json_safe(attributes) if attributes else None,
        "status_code": span.status.status_code.name if span.status else "UNSET",
        "status_message": span.status.description if span.status else None,
    }


class TraceStoreExporter(SpanExporter):
    """OTel span 导出器：把 span 批量写入独立 trace 库。"""

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if not spans:
            return SpanExportResult.SUCCESS
        engine = _get_engine()
        if engine is None:
            return SpanExportResult.SUCCESS
        rows = [
            _span_to_row(span)
            for span in spans
            if not _is_internal_span(span.name, span.attributes)
        ]
        if not rows:
            return SpanExportResult.SUCCESS
        try:
            with engine.begin() as conn:
                conn.execute(trace_spans.insert(), rows)
        except Exception as exc:
            message = (
                f"[trace-store] 写入 span 失败，丢弃 {len(rows)} 条: "
                f"{type(exc).__name__}: {exc}"
            )
            print(message[:300], file=sys.stderr)
            return SpanExportResult.FAILURE
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        return None
