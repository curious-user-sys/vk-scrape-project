# app/services/progress.py
"""Taramaların kaynak bazlı canlı ilerlemesi (bellekte, thread-safe)."""
import threading
from typing import Any


class ProgressTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[int, dict[str, Any]] = {}

    def update(self, source_id: int, **fields: Any) -> None:
        with self._lock:
            item = self._items.setdefault(source_id, {"source_id": source_id})
            item.update(fields)

    def snapshot(self) -> dict[int, dict[str, Any]]:
        # Kopya döner: çağıran sözlüğü kilit dışında güvenle okuyabilir
        with self._lock:
            return {sid: dict(info) for sid, info in self._items.items()}

    def clear_run(self, run_id: int) -> None:
        with self._lock:
            for sid in [s for s, i in self._items.items() if i.get("run_id") == run_id]:
                del self._items[sid]

    def stop_open(self, reason: str) -> None:
        with self._lock:
            for info in self._items.values():
                if info.get("status") in ("running", "queued"):
                    info.update(status="stopped", error=reason)
