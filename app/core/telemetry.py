"""OpenTelemetry 接入骨架：Trace / Metric 初始化、自动埋点与上下文传播。

导出方式由 ``settings.otel_exporter`` 控制：

- ``console``：本地开发直接打印到 stdout（默认）；
- ``otlp``：通过 OTLP gRPC 发到 Collector（``otel_otlp_endpoint``）；
- ``none``：只保留埋点代码，不创建 provider / 不导出。

注意 SSE 生成器、线程池与后台记忆抽取线程不会自动继承 trace context，
跨线程处显式用 :func:`inject_trace_context` / :func:`use_trace_context` 传递。
"""

from __future__ import annotations

import atexit
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.context import Context, attach, detach
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.propagate import extract, inject
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import ConsoleMetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Span, Status, StatusCode, Tracer
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import __version__
from app.core.config import Settings
from app.core.logging import request_id_var, reset_context_var

_initialized = False
_tracer_provider: TracerProvider | None = None
_meter_provider: MeterProvider | None = None

SPAN_INPUT_ATTR = "span.input"
SPAN_OUTPUT_ATTR = "span.output"
SPAN_RAW_OUTPUT_ATTR = "span.raw_output"
# 节点输入/输出正文的上限，避免 span 体积过大
SPAN_IO_MAX_CHARS = 4000
SPAN_ERROR_TYPE_ATTR = "error.type"
SPAN_ERROR_MESSAGE_ATTR = "error.message"
ERROR_MESSAGE_MAX_CHARS = 1000


def _build_span_exporter(settings: Settings) -> Any:
    if settings.otel_exporter == "otlp":
        return OTLPSpanExporter(
            endpoint=settings.otel_otlp_endpoint,
            insecure=settings.otel_otlp_endpoint.startswith("http://"),
        )
    if settings.otel_exporter == "console":
        return ConsoleSpanExporter()
    return None


def _build_metric_exporter(settings: Settings) -> Any:
    if settings.otel_exporter == "otlp":
        return OTLPMetricExporter(
            endpoint=settings.otel_otlp_endpoint,
            insecure=settings.otel_otlp_endpoint.startswith("http://"),
        )
    if settings.otel_exporter == "console":
        return ConsoleMetricExporter()
    return None


def init_telemetry(app: FastAPI, settings: Settings) -> None:
    """初始化全局 Trace/Metric Provider 并自动埋点 FastAPI / SQLAlchemy / httpx。

    在 ``create_app`` 里调用一次；已初始化或 ``otel_enabled=False`` 时跳过。
    """
    global _initialized, _tracer_provider, _meter_provider
    if _initialized:
        return
    _initialized = True
    if not settings.otel_enabled:
        return

    resource = Resource.create(
        {
            "service.name": settings.otel_service_name,
            "service.version": __version__,
            "deployment.environment": settings.otel_environment,
        }
    )

    tracer_provider = TracerProvider(
        resource=resource,
        sampler=ParentBased(TraceIdRatioBased(settings.otel_sample_ratio)),
    )
    span_exporter = _build_span_exporter(settings)
    if span_exporter is not None:
        tracer_provider.add_span_processor(BatchSpanProcessor(span_exporter))
    if settings.trace_db_enabled:
        # 延迟导入，避免 telemetry 初始化时反向依赖 trace_store
        from app.db.trace_store import TraceStoreExporter

        tracer_provider.add_span_processor(
            BatchSpanProcessor(TraceStoreExporter(), schedule_delay_millis=1000)
        )
    trace.set_tracer_provider(tracer_provider)
    _tracer_provider = tracer_provider

    metric_exporter = _build_metric_exporter(settings)
    readers = (
        [PeriodicExportingMetricReader(metric_exporter)] if metric_exporter is not None else []
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=readers)
    metrics.set_meter_provider(meter_provider)
    _meter_provider = meter_provider

    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider)
    HTTPXClientInstrumentor().instrument(tracer_provider=tracer_provider)
    _instrument_sqlalchemy(tracer_provider, meter_provider)
    atexit.register(_shutdown_providers)


def _instrument_sqlalchemy(
    tracer_provider: TracerProvider, meter_provider: MeterProvider
) -> None:
    """只挂同步 Engine 的事件监听。

    官方 ``SQLAlchemyInstrumentor`` 会顺带 import ``sqlalchemy.ext.asyncio``，
    而它强依赖 greenlet；本项目只用同步 engine，直接复用 EngineTracer 避免多余依赖。
    """
    from opentelemetry.instrumentation.sqlalchemy.engine import EngineTracer
    from sqlalchemy.engine import Engine

    # 延迟导入，避免 telemetry 反向依赖数据库模块
    from app.db.session import get_engine

    engine = get_engine()
    if not isinstance(engine, Engine):
        return
    tracer = tracer_provider.get_tracer(__name__)
    connection_count = meter_provider.get_meter(__name__).create_up_down_counter(
        "db.client.connection.count",
        unit="{connection}",
        description="数据库连接池连接数变化",
    )
    EngineTracer(tracer, engine, connection_count)


def _shutdown_providers() -> None:
    if _tracer_provider is not None:
        _tracer_provider.shutdown()
    if _meter_provider is not None:
        _meter_provider.shutdown()


def force_flush_telemetry(timeout_millis: int = 3000) -> None:
    """进程退出前把缓冲区里的 span / metric 刷出去（不销毁全局 provider）。"""
    if _tracer_provider is not None:
        _tracer_provider.force_flush(timeout_millis)
    if _meter_provider is not None:
        _meter_provider.force_flush(timeout_millis)


def get_tracer(name: str) -> Tracer:
    return trace.get_tracer(name)


def get_meter(name: str) -> metrics.Meter:
    return metrics.get_meter(name)


def _truncate_text(text: str) -> str:
    if len(text) <= SPAN_IO_MAX_CHARS:
        return text
    return f"{text[:SPAN_IO_MAX_CHARS]}…（已截断，共 {len(text)} 字）"


def set_span_io(
    span: Span,
    *,
    input_text: str | None = None,
    output_text: str | None = None,
    raw_output_text: str | None = None,
) -> None:
    """记录节点输入/输出正文，供管理台调用链详情查看（超长截断）。"""
    if input_text is not None:
        span.set_attribute(SPAN_INPUT_ATTR, _truncate_text(input_text))
    if output_text is not None:
        span.set_attribute(SPAN_OUTPUT_ATTR, _truncate_text(output_text))
    if raw_output_text is not None:
        span.set_attribute(SPAN_RAW_OUTPUT_ATTR, _truncate_text(raw_output_text))


def record_span_error(span: Span, exc: BaseException) -> None:
    """把异常根因写入 span：错误状态带描述 + error.type/error.message 属性。

    OTel 的 ``record_exception`` 只写 span event，而 trace 库只持久化属性和
    status，因此这里额外把类型与消息落到属性里，管理台才能看到失败原因。
    """
    error_type = type(exc).__name__
    message = f"{error_type}: {exc}"
    if len(message) > ERROR_MESSAGE_MAX_CHARS:
        message = f"{message[:ERROR_MESSAGE_MAX_CHARS]}…"
    span.record_exception(exc)
    span.set_attribute(SPAN_ERROR_TYPE_ATTR, error_type)
    span.set_attribute(SPAN_ERROR_MESSAGE_ATTR, message)
    span.set_status(Status(StatusCode.ERROR, message))


def annotate_current_span(attributes: Mapping[str, Any]) -> None:
    """给当前 span 补业务属性；没有活动 span 或未开启埋点时自动跳过。"""
    span: Span = trace.get_current_span()
    if not span.is_recording():
        return
    for key, value in attributes.items():
        if value is not None:
            span.set_attribute(key, value)


def inject_trace_context() -> dict[str, str]:
    """把当前 trace context 注入 W3C carrier，供跨线程/队列传递。"""
    carrier: dict[str, str] = {}
    inject(carrier)
    return carrier


def trace_context_from_carrier(carrier: Mapping[str, str] | None) -> Context | None:
    """把 W3C carrier 还原成 Context，供 ``Tracer.start_span(context=...)`` 指定父 span。"""
    if not carrier:
        return None
    return extract(dict(carrier))


@contextmanager
def use_trace_context(carrier: Mapping[str, str] | None) -> Iterator[None]:
    """在后台线程里恢复传入的 trace context，让新 span 挂到原请求的 trace 上。"""
    if not carrier:
        yield
        return
    token = attach(extract(dict(carrier)))
    try:
        yield
    finally:
        detach(token)


class RequestContextMiddleware:
    """纯 ASGI 中间件：生成/透传 request_id，并绑定到日志上下文与当前 span。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        request_id = Headers(scope=scope).get("x-request-id") or uuid.uuid4().hex
        token = request_id_var.set(request_id)
        annotate_current_span({"app.request_id": request_id})
        try:
            if scope["type"] == "http":

                async def send_with_request_id(message: Message) -> None:
                    if message["type"] == "http.response.start":
                        MutableHeaders(scope=message).append("X-Request-ID", request_id)
                    await send(message)

                await self.app(scope, receive, send_with_request_id)
            else:
                await self.app(scope, receive, send)
        finally:
            reset_context_var(request_id_var, token)
