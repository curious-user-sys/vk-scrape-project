# app/scraper/token_pool.py
"""
Anonim VK token havuzu.

Politika (eski koddaki 'uses < 3' kuralının yerine, açık ve tek cümlelik):
  * Havuz dolu değilse ve son üretimden bu yana min_mint_interval geçtiyse -> YENİ token üret.
  * Aksi halde mevcut token'lar arasında round-robin dolaş; cooldown'dakileri atla.
  * Token şu üç durumda havuzdan çıkar: süresi dolar, invalidate() edilir. Kullanım sayısı
    yüzünden ASLA atılmaz; 'uses' sadece istatistik içindir.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

# minter: () -> (token, ömür_saniye)
Minter = Callable[[], tuple[str, float]]


@dataclass
class TokenEntry:
    value: str
    expires_at: float
    cooldown_until: float = 0.0
    uses: int = 0  # yalnızca istatistik


class AnonTokenPool:
    def __init__(
        self,
        minter: Minter,
        *,
        pool_size: int = 12,
        min_mint_interval: float = 0.5,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._minter = minter
        self.pool_size = max(1, pool_size)
        self.min_mint_interval = max(0.0, min_mint_interval)
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()        # _entries ve _cursor'u korur (kısa tutulur)
        self._mint_lock = threading.Lock()   # aynı anda tek üretim (HTTP isteği uzun sürer)
        self._entries: list[TokenEntry] = []
        self._cursor = 0
        self._last_mint = float("-inf")

    # ---------- dışarıya açık API ----------
    def acquire(self) -> str:
        with self._lock:
            self._prune()
            if not self._should_mint():
                entry = self._next_available()
                if entry is not None:
                    return entry.value
        return self._mint_and_add()

    def invalidate(self, token: str) -> None:
        with self._lock:
            self._entries = [e for e in self._entries if e.value != token]

    def cooldown(self, token: str, seconds: float) -> None:
        until = self._clock() + max(0.2, seconds)
        with self._lock:
            for e in self._entries:
                if e.value == token:
                    e.cooldown_until = max(e.cooldown_until, until)
                    return

    def size(self) -> int:
        with self._lock:
            self._prune()
            return len(self._entries)

    # ---------- iç yardımcılar (çağıran _lock'u tutuyor olmalı) ----------
    def _prune(self) -> None:
        now = self._clock()
        self._entries = [e for e in self._entries if e.expires_at > now]

    def _should_mint(self) -> bool:
        if len(self._entries) >= self.pool_size:
            return False
        if not self._entries:
            return True
        return self._clock() - self._last_mint >= self.min_mint_interval

    def _next_available(self) -> TokenEntry | None:
        if not self._entries:
            return None
        now = self._clock()
        n = len(self._entries)
        for _ in range(n):
            entry = self._entries[self._cursor % n]
            self._cursor += 1
            if entry.cooldown_until <= now:
                entry.uses += 1
                return entry
        # Hepsi soğumada: en erken açılacak olanı ver
        entry = min(self._entries, key=lambda e: e.cooldown_until)
        entry.uses += 1
        return entry

    def _mint_and_add(self) -> str:
        with self._mint_lock:
            # Kilidi beklerken başka thread havuzu doldurmuş olabilir -> tekrar kontrol
            with self._lock:
                self._prune()
                if len(self._entries) >= self.pool_size:
                    return self._next_available().value  # type: ignore[union-attr]

            wait = self.min_mint_interval - (self._clock() - self._last_mint)
            if wait > 0:
                self._sleep(wait)

            try:
                token, ttl = self._minter()
            except Exception:
                with self._lock:
                    fallback = self._next_available()
                if fallback is not None:
                    return fallback.value
                raise

            now = self._clock()
            self._last_mint = now
            with self._lock:
                entry = TokenEntry(value=token, expires_at=now + ttl, uses=1)
                self._entries.append(entry)
                return entry.value
