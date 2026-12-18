"""结构化 JSON 日志：统一带 trace_id / span_id / request_id。

业务日志只记元数据（会话 id、长度、耗时、命中数等），不记录用户正文、
token、手机号等敏感内容；需要附加字段时用 ``extra={"extra_fields": {...}}``。
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

request_id_var: ContextVar[str] = ContextVar("request_id", default="")
user_id_var: ContextVar[str] = ContextVar("user_id", default="")

_configured = False


def reset_context_var(var: ContextVar[str], token: Token[str]) -> None:
    """还原上下文变量。

    生成器（如 SSE 流）可能在线程池的不同上下文里恢复执行，此时 token
    与当前上下文不匹配，reset 会抛 ``ValueError: Token was created in a
    different Context``；这里退化为清空，避免在收尾阶段报错。
    """
    try:
        var.reset(token)
    except ValueError:
        var.set("")


def build_log_payload(record: logging.LogRecord) -> dict[str, Any]:
    """把 LogRecord 转成结构化字典；stdout JSON 与日志入库共用，保证字段一致。"""
    span_context = trace.get_current_span().get_span_context()
    payload: dict[str, Any] = {
        "ts": datetime.fromtimestamp(record.created, UTC),
        "level": record.levelname,
        "logger": record.name,
        "message": record.getMessage(),
        "request_id": request_id_var.get() or None,
        "user_id": user_id_var.get() or None,
        "trace_id": f"{span_context.trace_id:032x}" if span_context.is_valid else None,
        "span_id": f"{span_context.span_id:016x}" if span_context.is_valid else None,
    }
    extra = getattr(record, "extra_fields", None)
    if isinstance(extra, dict):
        payload.update(extra)
    if record.exc_info:
        payload["exc"] = logging.Formatter().formatException(record.exc_info)
    return payload


class JsonFormatter(logging.Formatter):
    """一行一条 JSON；trace/span 自动取当前 OpenTelemetry 上下文。"""

    def format(self, record: logging.LogRecord) -> str:
        payload = build_log_payload(record)
        payload["ts"] = payload["ts"].isoformat()
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(*, debug: bool = False) -> None:
    """幂等配置根 logger；接管 uvicorn 默认 handler，让访问日志也输出 JSON。"""
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    if not any(isinstance(item.formatter, JsonFormatter) for item in root.handlers):
        root.addHandler(handler)
    root.setLevel(logging.DEBUG if debug else logging.INFO)

    # uvicorn 自带 plain-text handler，清掉并交给 root 统一输出 JSON
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers = []
        uv_logger.propagate = True

    _configured = True
