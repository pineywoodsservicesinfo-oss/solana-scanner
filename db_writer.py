# ============================================
# SOLANA SCANNER - DB WRITE QUEUE
# Single writer coroutine eliminates all
# SQLite lock contention across 140+ writes
# ============================================
import asyncio
import aiosqlite
import traceback
from datetime import datetime

DB_PATH = "scanner.db"

# Global queue — imported by all modules
_write_queue: asyncio.Queue = None
_writer_running = False

def get_queue() -> asyncio.Queue:
    global _write_queue
    if _write_queue is None:
        _write_queue = asyncio.Queue()
    return _write_queue

async def enqueue_write(sql: str, params: tuple = (), callback=None):
    """
    Enqueue a write operation.
    If callback is provided, it will be called with (success, error) when done.
    For fire-and-forget writes, just call without callback.
    """
    queue = get_queue()
    await queue.put((sql, params, callback))

async def enqueue_write_sync(sql: str, params: tuple = ()):
    """
    Enqueue a write and wait for it to complete.
    Use when you need confirmation the write succeeded.
    """
    future = asyncio.get_event_loop().create_future()

    async def callback(success, error):
        if not future.done():
            if success:
                future.set_result(True)
            else:
                future.set_exception(error or Exception("Write failed"))

    await enqueue_write(sql, params, callback)
    return await future

async def run_db_writer():
    """
    Single persistent writer coroutine.
    Start this once in scanner.py alongside other coroutines.
    """
    global _writer_running
    _writer_running = True

    queue = get_queue()
    print("DB WRITER: Starting single writer coroutine")

    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA busy_timeout=30000")
        await db.execute("PRAGMA synchronous=NORMAL")
        await db.execute("PRAGMA cache_size=-64000")
        await db.execute("PRAGMA temp_store=MEMORY")

        batch = []
        last_commit = asyncio.get_event_loop().time()

        while True:
            try:
                # Collect writes for up to 50ms before committing
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=0.05)
                    batch.append(item)
                    queue.task_done()

                    # Drain any additional pending items
                    while not queue.empty():
                        try:
                            item = queue.get_nowait()
                            batch.append(item)
                            queue.task_done()
                        except asyncio.QueueEmpty:
                            break

                except asyncio.TimeoutError:
                    pass

                # Commit if we have items OR it's been 100ms
                now = asyncio.get_event_loop().time()
                if batch and (now - last_commit >= 0.05):
                    callbacks = []
                    success = True
                    error = None

                    try:
                        for sql, params, callback in batch:
                            await db.execute(sql, params)
                            if callback:
                                callbacks.append((callback, True, None))

                        await db.commit()
                        last_commit = now

                    except Exception as e:
                        success = False
                        error = e
                        print(f"DB WRITER: Batch error: {e}")
                        traceback.print_exc()
                        try:
                            await db.rollback()
                        except:
                            pass
                        # Mark all callbacks as failed
                        for sql, params, callback in batch:
                            if callback:
                                callbacks.append((callback, False, e))

                    # Fire callbacks
                    for callback, ok, err in callbacks:
                        try:
                            await callback(ok, err)
                        except Exception as ce:
                            print(f"DB WRITER: Callback error: {ce}")

                    batch.clear()

            except Exception as e:
                print(f"DB WRITER: Fatal error: {e}")
                traceback.print_exc()
                await asyncio.sleep(1)

    _writer_running = False
    print("DB WRITER: Writer stopped!")


# ============================================
# SYNC HELPER — for non-async code
# Posts to the async queue from sync context
# ============================================
def enqueue_write_sync_threadsafe(sql: str, params: tuple = ()):
    """
    Thread-safe sync version — use in non-async functions.
    Falls back to direct write if queue not available.
    """
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.run_coroutine_threadsafe(
                enqueue_write(sql, params), loop
            )
            return
    except Exception:
        pass
    # Fallback: direct write with timeout
    try:
        import sqlite3 as _sq
        conn = _sq.connect(DB_PATH, timeout=30)
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute(sql, params)
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"DB sync write error: {e}")
