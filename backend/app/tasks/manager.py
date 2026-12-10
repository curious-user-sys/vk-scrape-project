# app/tasks/manager.py
import asyncio
from datetime import datetime
import logging
import threading
from typing import Any, Callable

from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal
from app.services import collector as collector_service
from app.services import posts as posts_service
from app.services import sources as sources_service

logger = logging.getLogger(__name__)

_comment_worker_lock = threading.Lock()
_comment_worker_active = False
_comment_worker_rerun_needed = False
_latest_comment_sync_args: dict[str, Any] = {}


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


task_manager = AsyncTaskManager(worker_count=12)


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

def _sync_missing_comments_job() -> None:
    global _comment_worker_active, _comment_worker_rerun_needed

    while True:
        with _comment_worker_lock:
            _comment_worker_rerun_needed = False
            params = dict(_latest_comment_sync_args)

        source_type = params.get("source_type")
        export_dir = params.get("export_dir")
        run_id = params.get("run_id")

        db = SessionLocal()
        try:
            stop_fn = (
                (lambda rid=run_id: collector_service._is_run_stop_requested(db, rid))
                if run_id is not None
                else None
            )
            res = posts_service.sync_missing_comments_batch(
                db,
                source_type=source_type,
                export_dir=export_dir,
                max_workers=6,
                should_stop=stop_fn,
            )
            if res["posts_processed"] > 0:
                logger.info(
                    "Otomatik yorum işçisi tamamlandı: %s gönderi, +%s yeni, %s güncel yorum.",
                    res["posts_processed"],
                    res["added"],
                    res["updated"],
                )
        except Exception:
            logger.exception("Otomatik yorum senkronizasyonu sırasında hata oluştu")
        finally:
            db.close()

        with _comment_worker_lock:
            if not _comment_worker_rerun_needed:
                _comment_worker_active = False
                break


def enqueue_missing_comments_sync(
    source_type: str | None = None,
    export_dir: str | None = None,
    run_id: int | None = None,
) -> None:
    """Yorumu eksik/çekilmemiş gönderiler için ayrı arka plan işçisini tetikler."""
    global _comment_worker_active, _comment_worker_rerun_needed, _latest_comment_sync_args

    with _comment_worker_lock:
        _latest_comment_sync_args = {
            "source_type": source_type,
            "export_dir": export_dir,
            "run_id": run_id,
        }
        if _comment_worker_active:
            _comment_worker_rerun_needed = True
            return
        _comment_worker_active = True

    task_manager.enqueue(_sync_missing_comments_job)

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