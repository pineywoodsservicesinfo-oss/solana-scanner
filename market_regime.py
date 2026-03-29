# ============================================
# PINEY SNIPER - MARKET REGIME DETECTOR
# Runs in shadow mode — learns before acting
# Zero API cost — CoinGecko free tier only
# ============================================
import os
import sqlite3
try:
    from db_writer import enqueue_write, enqueue_write_sync, enqueue_write_sync_threadsafe
except ImportError:
    enqueue_write_sync_threadsafe = None
import asyncio
import aiohttp
from datetime import datetime, timezone
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")

CACHE_TTL_SECONDS = 300
_cache = {
    "regime": None, "session": None, "sol_price": None,
    "btc_24h": None, "sol_24h": None, "sol_trend": None, "updated_at": None,
}

BULL_SOL_24H = 3.0
BULL_BTC_24H = 2.0
BEAR_SOL_24H = -4.0
BEAR_BTC_24H = -3.0
VOLATILE_ABS = 5.0
SIDEWAYS_BAND = 2.0

def setup_regime_tables():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS market_regime_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            logged_at TEXT DEFAULT (datetime('now')),
            regime TEXT, session TEXT, sol_price REAL,
            sol_24h_change REAL, btc_24h_change REAL,
            sol_7d_trend TEXT, notes TEXT
        )
    """)
    for col in ["market_regime", "trading_session"]:
        for table in ["paper_trades", "prime_trades"]:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT")
            except:
                pass
    conn.close()
    print("REGIME: Tables ready")

def get_trading_session(hour: Optional[int] = None) -> str:
    if hour is None:
        hour = datetime.now(timezone.utc).hour
    if 1 <= hour < 9:
        return "ASIA"
    elif 9 <= hour < 16:
        return "LONDON"
    elif 16 <= hour < 21:
        return "NY"
    else:
        return "OVERNIGHT"

async def fetch_market_data() -> dict:
    result = {"sol_price": None, "sol_24h": None, "btc_24h": None,
              "sol_7d_prices": [], "error": None}
    try:
        async with aiohttp.ClientSession() as session:
            url = ("https://api.coingecko.com/api/v3/simple/price"
                   "?ids=bitcoin,solana&vs_currencies=usd&include_24hr_change=true")
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status == 200:
                    data = await r.json()
                    result["sol_price"] = data.get("solana", {}).get("usd")
                    result["sol_24h"]   = data.get("solana", {}).get("usd_24h_change")
                    result["btc_24h"]   = data.get("bitcoin", {}).get("usd_24h_change")
                else:
                    result["error"] = f"HTTP {r.status}"; return result
            url7 = ("https://api.coingecko.com/api/v3/coins/solana/market_chart"
                    "?vs_currency=usd&days=7&interval=daily")
            async with session.get(url7, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status == 200:
                    data = await r.json()
                    result["sol_7d_prices"] = [p[1] for p in data.get("prices", [])]
    except asyncio.TimeoutError:
        result["error"] = "timeout"
    except Exception as e:
        result["error"] = str(e)
    return result

def calculate_trend(prices: list) -> str:
    if len(prices) < 3:
        return "FLAT"
    half = len(prices) // 2
    first  = sum(prices[:half]) / half
    second = sum(prices[half:]) / (len(prices) - half)
    pct = ((second - first) / first * 100) if first else 0
    if pct > 3:   return "UPTREND"
    if pct < -3:  return "DOWNTREND"
    return "FLAT"

def classify_regime(sol_24h: float, btc_24h: float, sol_7d_trend: str) -> tuple:
    abs_sol = abs(sol_24h)
    abs_btc = abs(btc_24h)
    if abs_sol >= VOLATILE_ABS or abs_btc >= VOLATILE_ABS:
        d = "up" if sol_24h > 0 else "down"
        return "VOLATILE", f"SOL {sol_24h:+.1f}% BTC {btc_24h:+.1f}% high volatility {d}"
    if sol_24h >= BULL_SOL_24H and btc_24h >= BULL_BTC_24H:
        return "BULL", f"SOL {sol_24h:+.1f}% BTC {btc_24h:+.1f}% strong bull"
    if sol_24h >= BULL_SOL_24H and btc_24h > 0:
        return "BULL", f"SOL {sol_24h:+.1f}% leading BTC {btc_24h:+.1f}%"
    if sol_24h <= BEAR_SOL_24H and btc_24h <= BEAR_BTC_24H:
        return "BEAR", f"SOL {sol_24h:+.1f}% BTC {btc_24h:+.1f}% bear"
    if sol_7d_trend == "DOWNTREND" and sol_24h > 1.0:
        return "RECOVERY", f"7d downtrend but SOL {sol_24h:+.1f}% today recovering"
    if abs_sol <= SIDEWAYS_BAND and abs_btc <= SIDEWAYS_BAND:
        return "SIDEWAYS", f"SOL {sol_24h:+.1f}% BTC {btc_24h:+.1f}% ranging"
    return "SIDEWAYS", f"SOL {sol_24h:+.1f}% BTC {btc_24h:+.1f}% mixed"

def log_regime(regime, session, sol_price, sol_24h, btc_24h, trend, notes):
    try:
        if enqueue_write_sync_threadsafe:
            enqueue_write_sync_threadsafe("""
            INSERT INTO market_regime_log
            (regime, session, sol_price, sol_24h_change, btc_24h_change, sol_7d_trend, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (regime, session, sol_price, sol_24h, btc_24h, trend, notes))
        else:
            conn = sqlite3.connect(DB_PATH, timeout=30)
            conn.execute("PRAGMA busy_timeout=30000")
            conn.execute("""
                INSERT INTO market_regime_log
                (regime, session, sol_price, sol_24h_change, btc_24h_change, sol_7d_trend, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (regime, session, sol_price, sol_24h, btc_24h, trend, notes))
            conn.commit()
            conn.close()
    except Exception as e:
        print(f"REGIME: log error {e}")

def get_current_regime() -> dict:
    if _cache["regime"] is None:
        return {"regime": "SIDEWAYS", "session": get_trading_session(),
                "sol_price": None, "sol_24h": None, "btc_24h": None,
                "trend": "FLAT", "fresh": False}
    return {"regime": _cache["regime"], "session": _cache["session"],
            "sol_price": _cache["sol_price"], "sol_24h": _cache["sol_24h"],
            "btc_24h": _cache["btc_24h"], "trend": _cache["sol_trend"], "fresh": True}

def tag_trade_with_regime(token_address: str, table: str = "paper_trades"):
    regime_data = get_current_regime()
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute(f"""
            UPDATE {table} SET market_regime = ?, trading_session = ?
            WHERE token_address = ? AND status = 'open'
        """, (regime_data["regime"], regime_data["session"], token_address))
        conn.close()
    except Exception as e:
        print(f"REGIME: tag error {e}")

async def refresh_regime():
    data = await fetch_market_data()
    if data["error"]:
        print(f"REGIME: fetch error — {data['error']} — keeping last regime")
        _cache["session"] = get_trading_session()
        return
    sol_24h = data["sol_24h"] or 0.0
    btc_24h = data["btc_24h"] or 0.0
    trend   = calculate_trend(data["sol_7d_prices"])
    regime, notes = classify_regime(sol_24h, btc_24h, trend)
    session = get_trading_session()
    _cache["regime"]    = regime
    _cache["session"]   = session
    _cache["sol_price"] = data["sol_price"]
    _cache["sol_24h"]   = sol_24h
    _cache["btc_24h"]   = btc_24h
    _cache["sol_trend"] = trend
    _cache["updated_at"] = datetime.now().isoformat()
    print(f"REGIME: {regime:10} | {session:10} | "
          f"SOL ${data['sol_price']:.2f} ({sol_24h:+.1f}%) | "
          f"BTC ({btc_24h:+.1f}%) | 7d:{trend} | {notes}")
    log_regime(regime, session, data["sol_price"] or 0,
               sol_24h, btc_24h, trend, notes)

async def run_market_regime_monitor():
    setup_regime_tables()
    print("REGIME MONITOR: Starting shadow mode...")
    await refresh_regime()
    while True:
        try:
            await asyncio.sleep(CACHE_TTL_SECONDS)
            await refresh_regime()
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"REGIME MONITOR error: {e}")
            await asyncio.sleep(60)

def get_regime_performance_report() -> str:
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute("""
            SELECT market_regime, COUNT(*) as total,
                   SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
                   ROUND(AVG(roi_pct),1) as avg_roi,
                   ROUND(MAX(roi_pct),1) as best
            FROM paper_trades WHERE status='closed' AND market_regime IS NOT NULL
            GROUP BY market_regime ORDER BY total DESC
        """).fetchall()
        sess = conn.execute("""
            SELECT trading_session, COUNT(*) as total,
                   SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
                   ROUND(AVG(roi_pct),1) as avg_roi
            FROM paper_trades WHERE status='closed' AND trading_session IS NOT NULL
            GROUP BY trading_session ORDER BY total DESC
        """).fetchall()
        conn.close()
        report = "=== REGIME PERFORMANCE (SHADOW) ===\n"
        report += f"{'Regime':12} | {'N':4} | {'WR':6} | {'Avg':8} | {'Best':8}\n"
        for r in rows:
            wr = (r[2]/r[1]*100) if r[1] > 0 else 0
            report += f"{str(r[0]):12} | {r[1]:4} | {wr:5.1f}% | {r[3]:+7.1f}% | {r[4]:+7.1f}%\n"
        report += f"\n{'Session':12} | {'N':4} | {'WR':6} | {'Avg':8}\n"
        for r in sess:
            wr = (r[2]/r[1]*100) if r[1] > 0 else 0
            report += f"{str(r[0]):12} | {r[1]:4} | {wr:5.1f}% | {r[3]:+7.1f}%\n"
        if not rows:
            report += "No tagged trades yet — collecting data...\n"
        return report
    except Exception as e:
        return f"REGIME report error: {e}"

if __name__ == "__main__":
    async def test():
        setup_regime_tables()
        print("Testing MarketRegimeDetector...\n")
        await refresh_regime()
        print(f"\nCurrent: {get_current_regime()}")
        print(f"\n{get_regime_performance_report()}")
    asyncio.run(test())
