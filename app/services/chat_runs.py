"""后台对话任务：把生成循环从 HTTP 请求里解耦，支持事件持久化与断线续传。

当前阶段按单进程实现：任务运行在进程内后台线程，事件与状态落数据库；
客户端断开只停止订阅，不会取消任务。服务重启时遗留的 running 任务会被标记为 failed。
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any, Callable, Iterator
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.db.session import get_session_factory
from app.models.chat_run import ChatRun, ChatRunEvent
from app.schemas.chat import ChatRunOut, PendingConfirm
from app.services.chat_stream import iter_events, iter_resume_events

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("running", "waiting_confirm")
TERMINAL_STATUSES = ("done", "failed", "cancelled")

RunIteratorFactory = Callable[[], Iterator[tuple[str, dict[str, Any]]]]


class RunManager:
    """单进程内的运行中任务注册表：按 run 粒度加锁、取消、通知订阅者。"""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._conditions: dict[str, threading.Condition] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    def run_lock(self, run_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(run_id, threading.Lock())

    def _condition(self, run_id: str) -> threading.Condition:
        with self._guard:
            return self._conditions.setdefault(run_id, threading.Condition())

    def cancel_event(self, run_id: str) -> threading.Event:
        with self._guard:
            event = self._cancels.get(run_id)
            if event is None:
                event = threading.Event()
                self._cancels[run_id] = event
            return event

    def is_cancelled(self, run_id: str) -> bool:
        with self._guard:
            event = self._cancels.get(run_id)
            return bool(event and event.is_set())

    def cancel(self, run_id: str) -> None:
        self.cancel_event(run_id).set()

    def clear_cancel(self, run_id: str) -> None:
        with self._guard:
            self._cancels.pop(run_id, None)

    def condition(self, run_id: str) -> threading.Condition:
        """订阅方用它与发布方同步：持有该条件锁检查事件，无新事件时直接 wait。"""
        return self._condition(run_id)

    def notify(self, run_id: str) -> None:
        condition = self._condition(run_id)
        with condition:
            condition.notify_all()

    def start_thread(self, run_id: str, target: Callable[[], None]) -> None:
        thread = threading.Thread(
            target=target, daemon=True, name=f"chat-run-{run_id[:8]}"
        )
        with self._guard:
            self._threads[run_id] = thread
        thread.start()

    def finish_thread(self, run_id: str) -> None:
        with self._guard:
            self._threads.pop(run_id, None)

    def shutdown(self, timeout: float = 2.0) -> None:
        with self._guard:
            events = list(self._cancels.values())
            threads = list(self._threads.values())
        for event in events:
            event.set()
        for thread in threads:
            thread.join(timeout=max(timeout / max(len(threads), 1), 0.1))


_manager = RunManager()


def latest_active_run(
    db: Session, conversation_id: int, user_id: str | None = None
) -> ChatRun | None:
    query = (
        select(ChatRun)
        .where(
            ChatRun.conversation_id == conversation_id,
            ChatRun.status.in_(ACTIVE_STATUSES),
        )
        .order_by(ChatRun.created_at.desc(), ChatRun.id.desc())
        .limit(1)
    )
    if user_id is not None:
        query = query.where(ChatRun.user_id == user_id)
    return db.scalar(query)


def run_to_schema(run: ChatRun) -> ChatRunOut:
    pending = None
    if run.pending:
        try:
            pending = PendingConfirm.model_validate(run.pending)
        except Exception:
            pending = None
    return ChatRunOut(
        run_id=run.id,
        conversation_id=run.conversation_id,
        status=run.status,
        phase=run.phase,
        partial_answer=run.partial_answer or "",
        sources=run.sources,
        pending=pending,
        error=run.error,
        status_text=run.status_text,
        last_seq=run.last_seq or 0,
    )


def start_initial_run(
    *,
    conversation_id: int,
    title: str,
    message: str,
    history: list[dict[str, Any]],
    top_k: int | None,
    category: str | None,
    user_id: str,
    attachments: list[dict[str, Any]] | None = None,
) -> ChatRun:
    """创建 run 并启动后台线程；调用方需先完成用户消息落库。"""
    run_id = str(uuid4())
    with _session() as session:
        run = ChatRun(
            id=run_id,
            conversation_id=conversation_id,
            user_id=user_id,
            status="running",
            phase="initial",
            partial_answer="",
            last_seq=0,
        )
        session.add(run)
        session.commit()
        session.refresh(run)

    def factory() -> Iterator[tuple[str, dict[str, Any]]]:
        return iter_events(
            conversation_id=conversation_id,
            title=title,
            message=message,
            history=history,
            top_k=top_k,
            category=category,
            user_id=user_id,
            attachments=attachments,
        )

    _start_worker(run_id, factory)
    return run


def start_resume_run(*, run_id: str, approved: bool, user_id: str) -> ChatRun:
    """人工确认后继续同一个 run：沿用事件 seq，不新建 run。"""
    lock = _manager.run_lock(run_id)
    with lock:
        with _session() as session:
            run = session.get(ChatRun, run_id)
            if run is None or run.user_id != user_id:
                raise NotFoundError("任务不存在")
            if run.status != "waiting_confirm":
                raise ConflictError("当前任务不在等待确认状态")
            run.status = "running"
            run.phase = "resume"
            run.pending = None
            run.partial_answer = ""
            run.sources = None
            run.error = None
            run.status_text = None
            session.commit()
            session.refresh(run)
            conversation_id = run.conversation_id
    # 清掉旧的取消标记，避免上次取消/异常残留导致续跑立即终止
    _manager.clear_cancel(run_id)

    def factory() -> Iterator[tuple[str, dict[str, Any]]]:
        return iter_resume_events(
            conversation_id=conversation_id,
            approved=approved,
            user_id=user_id,
        )

    _start_worker(run_id, factory)
    return run


def cancel_run(*, run_id: str, user_id: str) -> ChatRunOut:
    lock = _manager.run_lock(run_id)
    with lock:
        with _session() as session:
            run = session.get(ChatRun, run_id)
            if run is None or run.user_id != user_id:
                raise NotFoundError("任务不存在")
            if run.status in TERMINAL_STATUSES:
                return run_to_schema(run)
            # 校验归属后再置取消标记，避免越权请求误停别人的任务
            _manager.cancel(run_id)
            seq = (run.last_seq or 0) + 1
            session.add(
                ChatRunEvent(run_id=run_id, seq=seq, event="cancelled", data={})
            )
            run.status = "cancelled"
            run.pending = None
            run.error = "已取消"
            run.status_text = None
            run.last_seq = seq
            run.updated_at = datetime.now(UTC)
            session.commit()
            session.refresh(run)
            result = run_to_schema(run)
    _manager.notify(run_id)
    return result


def recover_orphan_runs() -> None:
    """进程启动时清理上次遗留的 running 任务（单进程后台线程已不存在）。"""
    message = "服务重启，任务已中断"
    with _session() as session:
        runs = list(
            session.scalars(select(ChatRun).where(ChatRun.status == "running")).all()
        )
        for run in runs:
            seq = (run.last_seq or 0) + 1
            session.add(
                ChatRunEvent(
                    run_id=run.id, seq=seq, event="error", data={"message": message}
                )
            )
            run.status = "failed"
            run.error = message
            run.status_text = None
            run.last_seq = seq
            run.updated_at = datetime.now(UTC)
        if runs:
            session.commit()
            logger.warning(
                "orphan chat runs marked failed",
                extra={"extra_fields": {"count": len(runs)}},
            )


def shutdown_runs() -> None:
    _manager.shutdown()


def _session() -> Session:
    return get_session_factory()()


def _start_worker(run_id: str, factory: RunIteratorFactory) -> None:
    def worker() -> None:
        iterator: Iterator[tuple[str, dict[str, Any]]] | None = None
        try:
            iterator = factory()
            for event, data in iterator:
                if _manager.is_cancelled(run_id):
                    break
                if not _publish(run_id, event, data):
                    break
        except Exception:
            logger.exception(
                "chat run worker failed",
                extra={"extra_fields": {"run_id": run_id}},
            )
            try:
                _publish(run_id, "error", {"message": "服务暂时不可用，请稍后重试"})
            except Exception:
                logger.exception(
                    "chat run publish error failed",
                    extra={"extra_fields": {"run_id": run_id}},
                )
        finally:
            if iterator is not None:
                close = getattr(iterator, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        logger.exception(
                            "chat run iterator close failed",
                            extra={"extra_fields": {"run_id": run_id}},
                        )
            try:
                _finalize_if_running(run_id)
            except Exception:
                logger.exception(
                    "chat run finalize failed",
                    extra={"extra_fields": {"run_id": run_id}},
                )
            _manager.finish_thread(run_id)
            _manager.notify(run_id)

    _manager.start_thread(run_id, worker)


def _publish(run_id: str, event: str, data: dict[str, Any]) -> bool:
    """持久化一条事件并更新 run 状态；run 已取消/结束时返回 False。"""
    lock = _manager.run_lock(run_id)
    with lock:
        if _manager.is_cancelled(run_id):
            return False
        with _session() as session:
            run = session.get(ChatRun, run_id)
            if run is None:
                return False
            if run.status in TERMINAL_STATUSES:
                return False
            seq = (run.last_seq or 0) + 1
            session.add(
                ChatRunEvent(run_id=run_id, seq=seq, event=event, data=data or {})
            )
            if event == "delta":
                run.partial_answer = (run.partial_answer or "") + str(
                    data.get("text") or ""
                )
                run.status_text = None
            elif event == "status":
                run.status_text = str(data.get("text") or "").strip()[:200] or None
            elif event == "sources":
                run.sources = data.get("sources") or []
            elif event == "interrupt":
                run.status = "waiting_confirm"
                run.pending = {
                    "action": data.get("action") or "tool_confirm",
                    "calls": data.get("calls") or [],
                }
                run.status_text = None
            elif event == "done":
                run.status = "done"
                run.pending = None
                run.error = None
                run.status_text = None
                if data.get("sources") is not None:
                    run.sources = data.get("sources")
            elif event == "error":
                run.status = "failed"
                run.error = str(data.get("message") or "生成失败，请稍后重试")
                run.status_text = None
            run.last_seq = seq
            run.updated_at = datetime.now(UTC)
            session.commit()
    _manager.notify(run_id)
    return True


def _finalize_if_running(run_id: str) -> None:
    """迭代器异常结束且没发终止事件时，兜底把 run 标为失败。"""
    lock = _manager.run_lock(run_id)
    with lock:
        if _manager.is_cancelled(run_id):
            return
        with _session() as session:
            run = session.get(ChatRun, run_id)
            if run is None or run.status != "running":
                return
            message = "任务异常结束，请重试"
            seq = (run.last_seq or 0) + 1
            session.add(
                ChatRunEvent(
                    run_id=run_id, seq=seq, event="error", data={"message": message}
                )
            )
            run.status = "failed"
            run.error = message
            run.status_text = None
            run.last_seq = seq
            run.updated_at = datetime.now(UTC)
            session.commit()
    _manager.notify(run_id)
