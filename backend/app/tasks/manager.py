# app/tasks/manager.py
import asyncio
import logging
from typing import Any, Callable

from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal
from app.services import collector as collector_service
from app.services import sources as sources_service

from datetime import datetime

logger = logging.getLogger(__name__)


class AsyncTaskManager:
    def __init__(self, worker_count: int = 5):
        self.worker_count = worker_count
        self.queue: asyncio.Queue[tuple[Callable, tuple, dict]] = asyncio.Queue()
        self._workers: list[asyncio.Task] = []

    def start(self) -> None:
        if self._workers:
            return
        for i in range(self.worker_count):
            task = asyncio.create_task(self._worker(i), name=f"vk-worker-{i}")
            self._workers.append(task)

    async def stop(self) -> None:
        for w in self._workers:
            w.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()

    def enqueue(self, fn: Callable, *args: Any, **kwargs: Any) -> None:
        self.queue.put_nowait((fn, args, kwargs))

    async def _worker(self, worker_id: int) -> None:
        while True:
            fn, args, kwargs = await self.queue.get()
            try:
                await asyncio.to_thread(fn, *args, **kwargs)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Worker-%s görev yürütürken hata oluştu", worker_id)
            finally:
                self.queue.task_done()


task_manager = AsyncTaskManager(worker_count=5)


def _run_collection_job(
    run_id: int | None = None,
    limit: int | None = None,
    source_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    export_dir: str | None = None
) -> None:
    db = SessionLocal()
    try:
        collector_service.run_collection(
            db,
            run_id=run_id,
            limit=limit,
            source_type=source_type,
            date_from=date_from,
            date_to=date_to,
            export_dir=export_dir
        )
    finally:
        db.close()

def _sync_user_source_job(source_id: int,export_dir: str | None = None) -> None:
    db = SessionLocal()
    try:
        sources_service.run_user_source_sync(db, source_id,export_dir=export_dir)
    except IntegrityError:
        db.rollback()
    finally:
        db.close()


def enqueue_collection(
    run_id: int | None = None,
    limit: int | None = None,
    source_type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    export_dir: str | None = None
) -> str:
    return task_manager.enqueue(
        _run_collection_job, run_id, limit, source_type, date_from, date_to, export_dir
    )

def enqueue_user_source_sync(source_id: int,export_dir: str | None = None) -> None:
    task_manager.enqueue(_sync_user_source_job, source_id, export_dir)