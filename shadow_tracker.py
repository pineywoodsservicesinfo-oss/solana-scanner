"""
SHADOW TRACKER v1
Watches every token L1 sees (including AVOID/STRONG_AVOID)
Checks price at 30min, 60min, 120min after prediction
Logs clean outcome data for ML training
Zero impact on live trading - purely observational
"""
import sqlite3
import asyncio
import requests
import time
try:
    from db_writer import enqueue_write, enqueue_write_sync, enqueue_write_sync_threadsafe
except ImportError:
    enqueue_write_sync_threadsafe = None
from datetime import datetime, timezone

DB_PATH = "/root/solana-scanner/scanner.db"

def setup_shadow_table():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS shadow_outcomes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_address TEXT NOT NULL,
            symbol TEXT,
            token_type TEXT,
            signal TEXT,
            l1_prob REAL,
            score INTEGER,
            entry_mc REAL,
            entry_liquidity REAL,
            trading_session TEXT,
            market_regime TEXT,
            hour_utc INTEGER,
            tracked_at TEXT,
            price_at_track REAL,
            price_30min REAL,
            price_60min REAL,
            price_120min REAL,
            roi_30min REAL,
            roi_60min REAL,
            roi_120min REAL,
            peak_roi REAL,
            peak_at_minutes INTEGER,
            hit_50pct INTEGER DEFAULT 0,
            hit_100pct INTEGER DEFAULT 0,
            hit_200pct INTEGER DEFAULT 0,
            is_rug INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            completed_at TEXT,
            UNIQUE(token_address, tracked_at)
        )
    """)
    conn.close()
    print("SHADOW TRACKER: Table ready")

def register_shadow(token_address, symbol, token_type, signal,
                    l1_prob, score, entry_mc, entry_liquidity,
                    trading_session, market_regime, current_price):
    try:
        hour_utc = datetime.now(timezone.utc).hour
        try:
            if enqueue_write_sync_threadsafe:
                enqueue_write_sync_threadsafe("""
                INSERT OR IGNORE INTO shadow_outcomes
                (token_address, symbol, token_type, signal, l1_prob,
                 score, entry_mc, entry_liquidity, trading_session,
                 market_regime, hour_utc, tracked_at, price_at_track, status)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')
            """, (token_address, symbol, token_type, signal, l1_prob,
                  score, entry_mc, entry_liquidity, trading_session,
                  market_regime, hour_utc,
                  datetime.now(timezone.utc).isoformat(),
                  current_price))
            else:
                conn = sqlite3.connect(DB_PATH, timeout=30)
                conn.execute("PRAGMA busy_timeout=30000")
                conn.execute("""
                    INSERT OR IGNORE INTO shadow_outcomes
                    (token_address, symbol, token_type, signal, l1_prob,
                     score, entry_mc, entry_liquidity, trading_session,
                     market_regime, hour_utc, tracked_at, price_at_track, status)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')
                """, (token_address, symbol, token_type, signal, l1_prob,
                      score, entry_mc, entry_liquidity, trading_session,
                      market_regime, hour_utc,
                      datetime.now(timezone.utc).isoformat(),
                      current_price))
                conn.commit()
                conn.close()
        except Exception as _e:
            print(f"SHADOW TRACKER: register error {_e}")
    except Exception as e:
        print(f"SHADOW TRACKER: register error {e}")

def fetch_price(token_address):
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{token_address}"
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            return None
        pairs = r.json().get("pairs", [])
        if not pairs:
            return None
        pair = max(pairs, key=lambda x: float(x.get("liquidity",{}).get("usd",0) or 0))
        price = float(pair.get("priceUsd", 0) or 0)
        return price if price > 0 else None
    except:
        return None

async def run_shadow_tracker():
    setup_shadow_table()
    print("SHADOW TRACKER: Running - checking pending tokens every 5 mins")
    while True:
        try:
            conn = sqlite3.connect(DB_PATH, timeout=30)
            conn.execute("PRAGMA busy_timeout=30000")
            now = datetime.now(timezone.utc)
            pending = conn.execute("""
                SELECT id, token_address, symbol, signal,
                       price_at_track, tracked_at,
                       price_30min, price_60min, price_120min
                FROM shadow_outcomes WHERE status='pending'
                ORDER BY tracked_at ASC
            """).fetchall()
            conn.close()

            if not pending:
                await asyncio.sleep(300)
                continue

            checked = 0
            completed = 0

            for row in pending:
                id, addr, symbol, signal, base_price, tracked_at_str, p30, p60, p120 = row
                try:
                    tracked_at = datetime.fromisoformat(tracked_at_str.replace('Z',''))
                    if tracked_at.tzinfo is None:
                        tracked_at = tracked_at.replace(tzinfo=timezone.utc)
                except:
                    continue

                mins_elapsed = (now - tracked_at).total_seconds() / 60
                if mins_elapsed < 28:
                    continue

                conn2 = sqlite3.connect(DB_PATH, timeout=30)
                conn2.execute("PRAGMA busy_timeout=30000")
                conn2.isolation_level = None  # autocommit

                if p30 is None and mins_elapsed >= 28:
                    price = fetch_price(addr)
                    if price and base_price and base_price > 0:
                        roi = (price - base_price) / base_price * 100
                        conn2.execute("UPDATE shadow_outcomes SET price_30min=?, roi_30min=? WHERE id=?",
                                     (price, roi, id))
                        checked += 1
                    await asyncio.sleep(0.3)

                if p60 is None and mins_elapsed >= 58:
                    price = fetch_price(addr)
                    if price and base_price and base_price > 0:
                        roi = (price - base_price) / base_price * 100
                        conn2.execute("UPDATE shadow_outcomes SET price_60min=?, roi_60min=? WHERE id=?",
                                     (price, roi, id))
                        checked += 1
                    await asyncio.sleep(0.3)

                if p120 is None and mins_elapsed >= 118:
                    price = fetch_price(addr)
                    if price and base_price and base_price > 0:
                        roi = (price - base_price) / base_price * 100
                        conn2.execute("UPDATE shadow_outcomes SET price_120min=?, roi_120min=? WHERE id=?",
                                     (price, roi, id))
                        checked += 1
                    await asyncio.sleep(0.3)

                row2 = conn2.execute("""
                    SELECT price_30min, price_60min, price_120min,
                           roi_30min, roi_60min, roi_120min
                    FROM shadow_outcomes WHERE id=?
                """, (id,)).fetchone()

                if row2:
                    p30v, p60v, p120v, r30, r60, r120 = row2
                    all_done = all(x is not None for x in [p30v, p60v, p120v])
                    timed_out = mins_elapsed >= 180

                    if all_done or timed_out:
                        rois = [x for x in [r30, r60, r120] if x is not None]
                        peak_roi = max(rois) if rois else 0
                        final_roi = r120 if r120 is not None else (r60 if r60 is not None else (r30 or 0))

                        conn2.execute("""
                            UPDATE shadow_outcomes SET
                                peak_roi=?, hit_50pct=?, hit_100pct=?,
                                hit_200pct=?, is_rug=?,
                                status='completed', completed_at=?
                            WHERE id=?
                        """, (peak_roi,
                              1 if peak_roi >= 50 else 0,
                              1 if peak_roi >= 100 else 0,
                              1 if peak_roi >= 200 else 0,
                              1 if final_roi <= -70 else 0,
                              now.isoformat(), id))
                        completed += 1

                        flag = "🔥" if peak_roi >= 100 else "✅" if peak_roi >= 50 else "💀" if final_roi <= -70 else "➖"
                        print(f"SHADOW {flag} {symbol:12} | {signal:12} | peak:{peak_roi:+.1f}% | final:{final_roi:+.1f}%")

                conn2.commit()
                conn2.close()

            if checked > 0 or completed > 0:
                with sqlite3.connect(DB_PATH, timeout=30) as conn3:
                    conn3.execute("PRAGMA busy_timeout=30000")
                    total  = conn3.execute("SELECT COUNT(*) FROM shadow_outcomes").fetchone()[0]
                    done   = conn3.execute("SELECT COUNT(*) FROM shadow_outcomes WHERE status='completed'").fetchone()[0]
                    hits   = conn3.execute("SELECT COUNT(*) FROM shadow_outcomes WHERE hit_50pct=1").fetchone()[0]
                print(f"SHADOW TRACKER: {done}/{total} completed | {hits} hits (50%+) | +{checked} checks +{completed} completed")

        except Exception as e:
            print(f"SHADOW TRACKER: loop error {e}")

        await asyncio.sleep(300)

if __name__ == "__main__":
    asyncio.run(run_shadow_tracker())
