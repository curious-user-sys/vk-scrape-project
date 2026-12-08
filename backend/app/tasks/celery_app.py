from celery import Celery
from celery.signals import worker_process_shutdown

celery_app = Celery(
    "vk_scrape",
    broker="redis://localhost:6379/0",
    backend="redis://localhost:6379/1",
    include=[
        "app.tasks.source_tasks",
        "app.services.collector",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Europe/Istanbul",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
)


@worker_process_shutdown.connect
def on_worker_process_shutdown(sender=None, **kwargs):
    from app.services.collector import cleanup_stale_runs
    cleanup_stale_runs("Celery worker kapatıldığı için yarım kalan çalışma sonlandırıldı.")