# ============================================
# PINEY SNIPER - TRADING SESSION TRACKER
# Tracks live WR per session from paper trades
# Compares today vs historical baseline
# Shadow mode — observes, logs, reports
# ============================================
#
# SESSIONS (UTC):
#   ASIA      01:00-08:59  baseline WR: 31.1%
#   LONDON    09:00-15:59  baseline WR: 27.8%
#   NY        16:00-20:59  baseline WR: 24.2%
#   OVERNIGHT 21:00-00:59  baseline WR: 31.0%
#
# SIGNAL OUTPUT:
#   HOT    — today WR > baseline + 8%  → loosen filters
#   COLD   — today WR < baseline - 8%  → tighten filters
#   NORMAL — within band               → no change
#   THIN   — under 5 trades today      → not enough data
# ============================================

import os
import sqlite3
try:
    from db_writer import enqueue_write, enqueue_write_sync
except ImportError:
    pass
import asyncio
from datetime import datetime, timezone
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")

# Historical baselines from our data (642 closed trades)
SESSION_BASELINES = {
    "ASIA":      {"wr": 31.1, "avg_roi": -6.3,  "best": 261.9},
    "LONDON":    {"wr": 27.8, "avg_roi": -11.0, "best": 415.1},
    "NY":        {"wr": 24.2, "avg_roi": -10.7, "best": 301.8},
    "OVERNIGHT": {"wr": 31.0, "avg_roi": -11.6, "best": 204.6},
}

# Thresholds for HOT/COLD signals
HOT_THRESHOLD  =  8.0   # WR% above baseline = HOT
COLD_THRESHOLD = -8.0   # WR% below baseline = COLD
MIN_TRADES     =  5     # minimum trades today for a signal

# Cache — refreshes every 15 minutes
_session_cache = {
    "updated_at": None,
    "current_session": None,
    "today_stats": {},
    "signal": "THIN",
    "signal_details": "",
}

CACHE_TTL = 900  # 15 minutes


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


def setup_session_tables():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session_performance_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            logged_at TEXT DEFAULT (datetime('now')),
            session TEXT,
            trades_today INTEGER,
            wr_today REAL,
            avg_roi_today REAL,
            baseline_wr REAL,
            wr_vs_baseline REAL,
            signal TEXT,
            notes TEXT
        )
    """)
    conn.close()
    print("SESSION TRACKER: Tables ready")


def get_today_session_stats(session: str) -> dict:
    """
    Pulls today's closed paper trade stats for a given session.
    Uses hour_of_day from opened_at since trading_session
    may not be backfilled for all trades.
    """
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        r = conn.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
                ROUND(AVG(roi_pct), 1) as avg_roi,
                ROUND(MAX(roi_pct), 1) as best,
                ROUND(MIN(roi_pct), 1) as worst
            FROM paper_trades
            WHERE status = 'closed'
            AND date(opened_at) = date('now')
            AND trading_session = ?
        """, (session,)).fetchone()
        conn.close()
        total = r[0] or 0
        wins  = r[1] or 0
        wr    = (wins / total * 100) if total > 0 else 0
        return {
            "total":   total,
            "wins":    wins,
            "wr":      round(wr, 1),
            "avg_roi": r[2],
            "best":    r[3],
            "worst":   r[4],
        }
    except Exception as e:
        print(f"SESSION TRACKER: stats error {e}")
        return {"total": 0, "wins": 0, "wr": 0, "avg_roi": None, "best": None, "worst": None}


def get_rolling_session_stats(session: str, days: int = 3) -> dict:
    """
    Rolling WR for a session over the last N days.
    More stable than today-only for thin data days.
    """
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        r = conn.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
                ROUND(AVG(roi_pct), 1) as avg_roi
            FROM paper_trades
            WHERE status = 'closed'
            AND opened_at >= datetime('now', ?)
            AND trading_session = ?
        """, (f'-{days} days', session)).fetchone()
        conn.close()
        total = r[0] or 0
        wins  = r[1] or 0
        wr    = (wins / total * 100) if total > 0 else 0
        return {"total": total, "wr": round(wr, 1), "avg_roi": r[2]}
    except Exception as e:
        return {"total": 0, "wr": 0, "avg_roi": None}


def classify_session_signal(session: str, today_stats: dict) -> tuple:
    """
    Compares today's WR to baseline and returns signal.
    Returns: (signal, notes)
    """
    baseline = SESSION_BASELINES.get(session, {"wr": 28.0})
    baseline_wr = baseline["wr"]
    today_total = today_stats["total"]
    today_wr    = today_stats["wr"]

    if today_total < MIN_TRADES:
        return "THIN", f"only {today_total} trades today — need {MIN_TRADES}+"

    diff = today_wr - baseline_wr

    if diff >= HOT_THRESHOLD:
        notes = f"{session} HOT: {today_wr:.1f}% WR vs {baseline_wr:.1f}% baseline (+{diff:.1f}%)"
        return "HOT", notes
    elif diff <= COLD_THRESHOLD:
        notes = f"{session} COLD: {today_wr:.1f}% WR vs {baseline_wr:.1f}% baseline ({diff:.1f}%)"
        return "COLD", notes
    else:
        notes = f"{session} NORMAL: {today_wr:.1f}% WR vs {baseline_wr:.1f}% baseline ({diff:+.1f}%)"
        return "NORMAL", notes


def log_session_signal(session, stats, baseline_wr, signal, notes):
    try:
        diff = stats["wr"] - baseline_wr
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("""
            INSERT INTO session_performance_log
            (session, trades_today, wr_today, avg_roi_today,
             baseline_wr, wr_vs_baseline, signal, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (session, stats["total"], stats["wr"], stats["avg_roi"],
              baseline_wr, round(diff, 1), signal, notes))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"SESSION TRACKER: log error {e}")


def refresh_session_cache():
    """
    Updates cache with current session signal.
    Called every 15 minutes by the monitor loop.
    """
    session = get_trading_session()
    stats   = get_today_session_stats(session)
    rolling = get_rolling_session_stats(session, days=3)
    signal, notes = classify_session_signal(session, stats)
    baseline_wr = SESSION_BASELINES.get(session, {}).get("wr", 28.0)

    _session_cache["updated_at"]      = datetime.now().isoformat()
    _session_cache["current_session"] = session
    _session_cache["today_stats"]     = stats
    _session_cache["rolling_stats"]   = rolling
    _session_cache["signal"]          = signal
    _session_cache["signal_details"]  = notes
    _session_cache["baseline_wr"]     = baseline_wr

    print(
        f"SESSION: {session:10} | "
        f"Today: {stats['total']:3} trades {stats['wr']:5.1f}% WR | "
        f"Baseline: {baseline_wr:.1f}% | "
        f"Signal: {signal} | {notes}"
    )

    log_session_signal(session, stats, baseline_wr, signal, notes)


def get_current_session_signal() -> dict:
    """
    Returns cached session signal. Safe to call from hot path.
    """
    if _session_cache["updated_at"] is None:
        session = get_trading_session()
        return {
            "session":  session,
            "signal":   "THIN",
            "wr_today": 0,
            "baseline": SESSION_BASELINES.get(session, {}).get("wr", 28.0),
            "notes":    "cache not yet populated",
            "fresh":    False,
        }
    return {
        "session":      _session_cache["current_session"],
        "signal":       _session_cache["signal"],
        "wr_today":     _session_cache["today_stats"].get("wr", 0),
        "trades_today": _session_cache["today_stats"].get("total", 0),
        "baseline":     _session_cache.get("baseline_wr", 28.0),
        "notes":        _session_cache["signal_details"],
        "rolling_wr":   _session_cache.get("rolling_stats", {}).get("wr", 0),
        "fresh":        True,
    }


def get_full_session_report() -> str:
    """
    Full report of all sessions — today vs baseline vs rolling.
    Used by dashboard and Telegram summaries.
    """
    try:
        report = "=== SESSION TRACKER REPORT ===\n"
        report += f"{'Session':10} | {'Today N':8} | {'Today WR':9} | {'Baseline':9} | {'Diff':6} | {'3d WR':7} | Signal\n"
        for session in ["ASIA", "LONDON", "NY", "OVERNIGHT"]:
            stats   = get_today_session_stats(session)
            rolling = get_rolling_session_stats(session, days=3)
            signal, _ = classify_session_signal(session, stats)
            baseline = SESSION_BASELINES[session]["wr"]
            diff = stats["wr"] - baseline if stats["total"] >= MIN_TRADES else 0
            flag = "🔥" if signal == "HOT" else "🧊" if signal == "COLD" else "➖" if signal == "NORMAL" else "⬜"
            report += (
                f"{session:10} | {stats['total']:8} | {stats['wr']:8.1f}% | "
                f"{baseline:8.1f}% | {diff:+5.1f}% | {rolling['wr']:6.1f}% | "
                f"{flag} {signal}\n"
            )
        return report
    except Exception as e:
        return f"SESSION TRACKER report error: {e}"


async def run_trading_session_tracker():
    """
    Main async loop. Refreshes every 15 minutes.
    Shadow mode — never blocks trades, only observes and logs.
    """
    setup_session_tables()
    print("SESSION TRACKER: Starting shadow mode...")

    # Initial refresh on startup
    refresh_session_cache()

    while True:
        try:
            await asyncio.sleep(CACHE_TTL)
            refresh_session_cache()
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"SESSION TRACKER error: {e}")
            await asyncio.sleep(60)


if __name__ == "__main__":
    async def test():
        setup_session_tables()
        print("Testing TradingSessionTracker...\n")
        refresh_session_cache()
        print(f"\nCurrent signal: {get_current_session_signal()}")
        print(f"\n{get_full_session_report()}")
    asyncio.run(test())
