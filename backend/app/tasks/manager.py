# app/tasks/manager.py
"""
Uygulama içi arka plan iş kuyruğu (producer-consumer).
"""
from __future__ import annotations

import asyncio
import functools
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable

from app.core.config import settings
from app.db.session import session_scope
from app.models.vk import utcnow
from app.services import collector as collector_service
from app.services import sources as sources_service

logger = logging.getLogger(__name__)


class TaskState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


@dataclass
class TaskInfo:
    task_id: str
    name: str
    state: TaskState = TaskState.QUEUED
    created_at: datetime = field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None


class AsyncTaskManager:
    MAX_HISTORY = 500

    def __init__(self, worker_count: int) -> None:
        self.worker_count = worker_count
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue | None = None
        self._workers: list[asyncio.Task] = []
        self._executor: ThreadPoolExecutor | None = None
        self._tasks: dict[str, TaskInfo] = {}
        self._tasks_lock = threading.Lock()

    def start(self) -> None:
        if self._workers:
            return
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self._executor = ThreadPoolExecutor(max_workers=self.worker_count, thread_name_prefix="vk-job")
        for i in range(self.worker_count):
            self._workers.append(asyncio.create_task(self._worker(i), name=f"vk-worker-{i}"))

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        if self._executor:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    def enqueue(self, fn: Callable[..., Any], *args: Any, name: str | None = None, **kwargs: Any) -> str:
        """İşi kuyruğa koyar ve takip edilebilir bir task_id döner."""
        if self._loop is None or self._queue is None:
            raise RuntimeError("Görev yöneticisi başlatılmadı (start() çağrılmadı).")

        info = TaskInfo(task_id=uuid.uuid4().hex, name=name or fn.__name__)
        with self._tasks_lock:
            self._tasks[info.task_id] = info
            self._trim_history()

        item = (info.task_id, functools.partial(fn, *args, **kwargs))
        if self._in_loop_thread():
            self._queue.put_nowait(item)
        else:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, item)
        return info.task_id

    def get(self, task_id: str) -> TaskInfo | None:
        with self._tasks_lock:
            return self._tasks.get(task_id)

    async def _worker(self, worker_id: int) -> None:
        assert self._queue is not None and self._loop is not None
        while True:
            task_id, job = await self._queue.get()
            self._set_state(task_id, TaskState.RUNNING, started_at=utcnow())
            try:
                await self._loop.run_in_executor(self._executor, job)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("vk-worker-%s: görev %s başarısız", worker_id, task_id)
                self._set_state(task_id, TaskState.FAILED, finished_at=utcnow(), error=str(exc))
            else:
                self._set_state(task_id, TaskState.DONE, finished_at=utcnow())
            finally:
                self._queue.task_done()

    def _in_loop_thread(self) -> bool:
        try:
            return asyncio.get_running_loop() is self._loop
        except RuntimeError:
            return False

    def _set_state(self, task_id: str, state: TaskState, **fields: Any) -> None:
        with self._tasks_lock:
            info = self._tasks.get(task_id)
            if info:
                info.state = state
                for k, v in fields.items():
                    setattr(info, k, v)

    def _trim_history(self) -> None:
        if len(self._tasks) <= self.MAX_HISTORY:
            return
        finished = [t for t in self._tasks.values() if t.state in (TaskState.DONE, TaskState.FAILED)]
        for t in sorted(finished, key=lambda t: t.created_at)[: len(self._tasks) - self.MAX_HISTORY]:
            del self._tasks[t.task_id]


task_manager = AsyncTaskManager(worker_count=settings.task_workers)


# ================================================================ işler

def _run_collection_job(
    run_id: int,
    limit: int | None,
    source_type: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    export_dir: str | None,
) -> None:
    with session_scope() as db:
        collector_service.run_collection(
            db,
            run_id=run_id,
            limit=limit,
            source_type=source_type,
            date_from=date_from,
            date_to=date_to,
            export_dir=export_dir,
        )


def _sync_user_source_job(source_id: int, export_dir: str | None) -> None:
    with session_scope() as db:
        sources_service.run_user_source_sync(db, source_id, run_export_dir=export_dir)


def enqueue_collection(
    run_id: int,
    limit: int | None = None,
    source_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    export_dir: str | None = None,
) -> str:
    return task_manager.enqueue(
        _run_collection_job,
        run_id,
        limit,
        source_type,
        date_from,
        date_to,
        export_dir,
        name=f"collection#{run_id}",
    )


def enqueue_user_source_sync(source_id: int, export_dir: str | None = None) -> str:
    return task_manager.enqueue(
        _sync_user_source_job,
        source_id,
        export_dir,
        name=f"user_sync#{source_id}",
    )