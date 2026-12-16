"""独立日志库：把结构化日志异步批量写入单独的数据库（默认 ``qa_agent_logs``）。

只存日志，不存 trace/metric。写入走后台线程与有界队列，数据库慢或不可用
不会阻塞业务请求，也不会影响 stdout 的 JSON 日志。
"""

from __future__ import annotations

import json
import logging
import queue
import sys
import threading
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.logging import build_log_payload
from app.db.bootstrap import ensure_postgres_database

_BATCH_SIZE = 100
_FLUSH_INTERVAL_SECONDS = 1.0
_QUEUE_MAX_SIZE = 10_000

log_metadata = MetaData()
app_logs = Table(
    "app_logs",
    log_metadata,
    Column(
        "id",
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    ),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("level", String(16), nullable=False),
    Column("logger", String(128), nullable=False),
    Column("message", Text, nullable=False),
    Column("request_id", String(64)),
    Column("user_id", String(64)),
    Column("trace_id", String(32)),
    Column("span_id", String(16)),
    Column("extra", JSON),
    Column("exc", Text),
    Index("ix_app_logs_ts", "ts"),
    Index("ix_app_logs_trace_id", "trace_id"),
    Index("ix_app_logs_request_id", "request_id"),
)

_BASE_KEYS = {
    "ts",
    "level",
    "logger",
    "message",
    "request_id",
    "user_id",
    "trace_id",
    "span_id",
    "exc",
}

_lock = threading.Lock()
_handler: DatabaseLogHandler | None = None
_writer: _LogWriter | None = None
_log_engine: Engine | None = None


def _json_safe(value: Any) -> Any:
    """把 extra_fields 转成可写入 JSON 列的基础类型。"""
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _to_row(payload: dict[str, Any]) -> dict[str, Any]:
    extra = {key: value for key, value in payload.items() if key not in _BASE_KEYS}
    return {
        "ts": payload["ts"],
        "level": payload["level"],
        "logger": payload["logger"],
        "message": payload["message"],
        "request_id": payload.get("request_id"),
        "user_id": payload.get("user_id"),
        "trace_id": payload.get("trace_id"),
        "span_id": payload.get("span_id"),
        "exc": payload.get("exc"),
        "extra": _json_safe(extra) if extra else None,
    }


class _LogWriter:
    """后台批量写库线程，队列满时丢弃并提示，避免拖慢业务。"""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._queue: queue.Queue[dict[str, Any] | None] = queue.Queue(
            maxsize=_QUEUE_MAX_SIZE
        )
        self._thread = threading.Thread(
            target=self._run, name="log-db-writer", daemon=True
        )
        self._thread.start()

    def enqueue(self, payload: dict[str, Any]) -> None:
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            print("[log-store] 日志队列已满，丢弃一条日志", file=sys.stderr)

    def stop(self, timeout: float = 5.0) -> None:
        try:
            self._queue.put(None, timeout=1.0)
        except queue.Full:
            print("[log-store] 日志队列已满，未能优雅停止", file=sys.stderr)
        self._thread.join(timeout=timeout)

    def _run(self) -> None:
        batch: list[dict[str, Any]] = []
        while True:
            try:
                item = self._queue.get(timeout=_FLUSH_INTERVAL_SECONDS)
            except queue.Empty:
                self._flush(batch)
                batch = []
                continue
            if item is None:
                self._flush(batch)
                return
            batch.append(item)
            while len(batch) < _BATCH_SIZE:
                try:
                    nxt = self._queue.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    self._flush(batch)
                    return
                batch.append(nxt)
            if len(batch) >= _BATCH_SIZE:
                self._flush(batch)
                batch = []

    def _flush(self, batch: list[dict[str, Any]]) -> None:
        if not batch:
            return
        rows = [_to_row(payload) for payload in batch]
        try:
            with self._engine.begin() as conn:
                conn.execute(app_logs.insert(), rows)
        except SQLAlchemyError as exc:
            message = (
                f"[log-store] 写入日志库失败，丢弃 {len(rows)} 条: "
                f"{type(exc).__name__}: {exc}"
            )
            print(message[:300], file=sys.stderr)


class DatabaseLogHandler(logging.Handler):
    """把日志投递到独立日志库的 handler。"""

    def __init__(self, writer: _LogWriter) -> None:
        super().__init__()
        self._writer = writer

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._writer.enqueue(build_log_payload(record))
        except Exception:
            self.handleError(record)


def init_log_store(settings: Settings) -> bool:
    """初始化独立日志库并挂载 root logger handler。

    返回是否启用成功；数据库不可用时只打印告警，不影响主服务启动。
    """
    global _handler, _writer, _log_engine
    if not settings.log_db_enabled:
        return False
    with _lock:
        if _handler is not None:
            return True

    engine: Engine | None = None
    try:
        ensure_postgres_database(settings.log_database_url)
        engine = create_engine(settings.log_database_url, pool_pre_ping=True)
        log_metadata.create_all(bind=engine)
        writer = _LogWriter(engine)
    except Exception as exc:
        if engine is not None:
            engine.dispose()
        message = f"[log-store] 日志库不可用，已跳过日志入库: {type(exc).__name__}: {exc}"
        print(message[:300], file=sys.stderr)
        return False

    handler = DatabaseLogHandler(writer)
    logging.getLogger().addHandler(handler)
    with _lock:
        _handler = handler
        _writer = writer
        _log_engine = engine
    return True


def shutdown_log_store() -> None:
    """摘除 handler、冲刷队列并释放日志库连接池。"""
    global _handler, _writer, _log_engine
    with _lock:
        handler, writer, engine = _handler, _writer, _log_engine
        _handler = None
        _writer = None
        _log_engine = None

    if handler is not None:
        logging.getLogger().removeHandler(handler)
        handler.close()
    if writer is not None:
        writer.stop()
    if engine is not None:
        engine.dispose()
