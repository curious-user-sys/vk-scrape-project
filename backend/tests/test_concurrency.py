"""Token havuzu, görev yöneticisi ve CoalescingJob testleri."""
import asyncio
import threading
import time


from app.scraper.token_pool import AnonTokenPool
from app.tasks.manager import AsyncTaskManager, CoalescingJob, TaskState


def _counting_minter():
    n = {"v": 0}

    def mint():
        n["v"] += 1
        return f"T{n['v']}", 3600.0
    return mint, n


def test_pool_fills_up_then_round_robins():
    mint, n = _counting_minter()
    pool = AnonTokenPool(mint, pool_size=3, min_mint_interval=0)
    tokens = [pool.acquire() for _ in range(9)]
    assert n["v"] == 3                             # tam pool_size kadar üretildi
    assert tokens[3:] == ["T1", "T2", "T3", "T1", "T2", "T3"]


def test_pool_skips_cooldown_and_replaces_invalidated():
    mint, n = _counting_minter()
    pool = AnonTokenPool(mint, pool_size=2, min_mint_interval=0)
    pool.acquire(), pool.acquire()
    pool.cooldown("T1", 60)
    assert {pool.acquire() for _ in range(4)} == {"T2"}
    pool.invalidate("T2")
    assert pool.acquire() == "T3"                  # havuz eksildi -> yenisi üretildi


def test_pool_expired_tokens_are_dropped():
    now = {"t": 0.0}
    pool = AnonTokenPool(lambda: ("X", 10.0), pool_size=1, min_mint_interval=0, clock=lambda: now["t"])
    pool.acquire()
    now["t"] = 11.0
    assert pool.size() == 0


def test_pool_mints_once_under_thread_storm():
    mint, n = _counting_minter()

    def slow_mint():
        time.sleep(0.01)
        return mint()
    pool = AnonTokenPool(slow_mint, pool_size=4, min_mint_interval=0)
    threads = [threading.Thread(target=pool.acquire) for _ in range(50)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert n["v"] <= 4                             # 50 thread havuzu taşırmadı


def test_coalescing_job_runs_at_most_once_concurrently():
    calls, running, max_running = [], {"v": 0}, {"v": 0}
    lock = threading.Lock()
    started = threading.Event()

    def job(x):
        with lock:
            running["v"] += 1
            max_running["v"] = max(max_running["v"], running["v"])
        started.set()
        time.sleep(0.05)
        calls.append(x)
        with lock:
            running["v"] -= 1

    threads = []
    cj = CoalescingJob(job, submit=lambda fn: threads.append(threading.Thread(target=fn)) or threads[-1].start())
    cj.trigger(x=1)
    started.wait()
    for i in range(2, 10):                         # çalışırken 8 tetikleme daha
        cj.trigger(x=i)
    for t in threads:
        t.join()
    assert max_running["v"] == 1
    assert calls == [1, 9]                         # aradakiler birleşti, en son parametre kazandı


def test_task_manager_enqueue_from_other_thread():
    async def scenario():
        tm = AsyncTaskManager(worker_count=2)
        tm.start()
        done = threading.Event()
        ids = []
        # Event loop DIŞINDAKİ bir thread'den enqueue -> call_soon_threadsafe yolu
        t = threading.Thread(target=lambda: ids.append(tm.enqueue(done.set)))
        t.start()
        t.join()
        for _ in range(100):
            if done.is_set():
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.02)
        state = tm.get(ids[0]).state
        await tm.stop()
        return done.is_set(), state

    ok, state = asyncio.run(scenario())
    assert ok and state == TaskState.DONE


def test_task_manager_records_failure():
    async def scenario():
        tm = AsyncTaskManager(worker_count=1)
        tm.start()
        tid = tm.enqueue(lambda: 1 / 0)
        for _ in range(100):
            if tm.get(tid).state == TaskState.FAILED:
                break
            await asyncio.sleep(0.01)
        info = tm.get(tid)
        await tm.stop()
        return info

    info = asyncio.run(scenario())
    assert info.state == TaskState.FAILED and "division" in info.error
