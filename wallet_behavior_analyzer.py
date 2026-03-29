# ============================================
# PINEY SNIPER - WALLET BEHAVIOR ANALYZER
# Enriches smart money signals with context
# Shadow mode — logs, never blocks yet
# ============================================
#
# ENRICHMENT LAYERS:
#   1. Activity gap  — days since wallet last traded
#   2. Session affinity — wallet's WR per session
#   3. MC preference — what MC range wallet targets
#   4. Regime performance — wallet WR in bull vs bear
#   5. Velocity — how fast wallet is trading lately
#   6. Conviction score — combined signal 0-100
#
# CONVICTION SIGNALS:
#   HIGH    (70+) — wallet active, in preferred session,
#                   preferred MC range, positive regime
#   MEDIUM  (40-69) — some positive factors
#   LOW     (0-39) — wallet cold, wrong session/regime
# ============================================

import os
import sqlite3
try:
    from db_writer import enqueue_write, enqueue_write_sync
except ImportError:
    pass
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")

# Cache per wallet — refreshes every 30 mins
_wallet_cache = {}
CACHE_TTL = 1800  # 30 minutes


def setup_analyzer_tables():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS wallet_behavior_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            logged_at TEXT DEFAULT (datetime('now')),
            wallet_address TEXT,
            token_address TEXT,
            token_symbol TEXT,
            days_since_active REAL,
            session TEXT,
            session_wr REAL,
            preferred_mc_min REAL,
            preferred_mc_max REAL,
            token_mc REAL,
            mc_in_range INTEGER,
            regime TEXT,
            conviction_score INTEGER,
            conviction_level TEXT,
            notes TEXT
        )
    """)
    # Add conviction column to smart_money_alerts
    try:
        conn.execute("ALTER TABLE smart_money_alerts ADD COLUMN conviction_score INTEGER")
    except:
        pass
    try:
        conn.execute("ALTER TABLE smart_money_alerts ADD COLUMN conviction_level TEXT")
    except:
        pass
    conn.close()
    print("WALLET ANALYZER: Tables ready")


def get_wallet_activity_gap(wallet_address: str) -> float:
    """
    Returns days since wallet last traded.
    0.1 = traded in last few hours (very active)
    1.0 = traded yesterday
    7.0 = dormant for a week
    """
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        r = conn.execute("""
            SELECT MAX(bought_at) FROM wallet_tokens
            WHERE wallet_address = ?
        """, (wallet_address,)).fetchone()
        conn.close()
        if not r or not r[0]:
            return 999.0
        last = datetime.fromisoformat(r[0].replace('Z', '+00:00'))
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        gap = (now - last).total_seconds() / 86400
        return round(gap, 2)
    except Exception as e:
        return 999.0


def get_wallet_session_performance(wallet_address: str) -> dict:
    """
    Calculates wallet WR per trading session from smart_money_alerts
    joined with paper_trades outcomes.
    """
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute("""
            SELECT
                CASE
                    WHEN CAST(strftime('%H', sma.detected_at) AS INT) BETWEEN 1 AND 8
                        THEN 'ASIA'
                    WHEN CAST(strftime('%H', sma.detected_at) AS INT) BETWEEN 9 AND 15
                        THEN 'LONDON'
                    WHEN CAST(strftime('%H', sma.detected_at) AS INT) BETWEEN 16 AND 20
                        THEN 'NY'
                    ELSE 'OVERNIGHT'
                END as session,
                COUNT(*) as total,
                SUM(CASE WHEN pt.roi_pct > 20 THEN 1 ELSE 0 END) as wins
            FROM smart_money_alerts sma
            LEFT JOIN paper_trades pt
                ON sma.token_address = pt.token_address
                AND pt.status = 'closed'
            WHERE sma.wallet_address = ?
            GROUP BY session
        """, (wallet_address,)).fetchall()
        conn.close()

        session_data = {}
        best_session = None
        best_wr = 0
        for r in rows:
            session, total, wins = r
            wr = (wins / total * 100) if total > 0 else 0
            session_data[session] = {"total": total, "wins": wins, "wr": round(wr, 1)}
            if total >= 3 and wr > best_wr:
                best_wr = wr
                best_session = session

        return {"sessions": session_data, "best_session": best_session, "best_wr": best_wr}
    except Exception as e:
        return {"sessions": {}, "best_session": None, "best_wr": 0}


def get_wallet_mc_preference(wallet_address: str) -> dict:
    """
    Finds wallet's preferred MC range from historical buys.
    Returns min/max of the middle 80% of their buys (exclude outliers).
    """
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute("""
            SELECT entry_market_cap FROM wallet_tokens
            WHERE wallet_address = ?
            AND entry_market_cap > 0
            ORDER BY entry_market_cap
        """, (wallet_address,)).fetchall()
        conn.close()

        if len(rows) < 3:
            return {"min": 0, "max": 999999999, "median": 0, "count": len(rows)}

        mcs = [r[0] for r in rows]
        # Trim top and bottom 10% to get core preference
        trim = max(1, len(mcs) // 10)
        core = mcs[trim:-trim] if trim < len(mcs) - trim else mcs
        median = core[len(core) // 2]

        return {
            "min":    round(min(core)),
            "max":    round(max(core)),
            "median": round(median),
            "count":  len(rows),
            "p25":    round(core[len(core) // 4]),
            "p75":    round(core[3 * len(core) // 4]),
        }
    except Exception as e:
        return {"min": 0, "max": 999999999, "median": 0, "count": 0}


def get_wallet_recent_velocity(wallet_address: str, days: int = 7) -> dict:
    """
    How actively is the wallet trading lately?
    Returns trades per day over last N days.
    """
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        r = conn.execute("""
            SELECT COUNT(*) FROM wallet_tokens
            WHERE wallet_address = ?
            AND bought_at >= datetime('now', ?)
        """, (wallet_address, f'-{days} days')).fetchone()
        conn.close()
        count = r[0] or 0
        per_day = round(count / days, 2)
        if per_day >= 3:    velocity = "HIGH"
        elif per_day >= 1:  velocity = "MEDIUM"
        elif per_day > 0:   velocity = "LOW"
        else:               velocity = "DORMANT"
        return {"trades": count, "per_day": per_day, "velocity": velocity}
    except Exception as e:
        return {"trades": 0, "per_day": 0, "velocity": "DORMANT"}


def get_wallet_overall_stats(wallet_address: str) -> dict:
    """Gets core wallet stats from wallets table."""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        r = conn.execute("""
            SELECT wins, losses, total_roi, first_seen, last_seen
            FROM wallets WHERE address = ?
        """, (wallet_address,)).fetchone()
        conn.close()
        if not r:
            return {"wins": 0, "losses": 0, "wr": 0, "total_roi": 0}
        wins, losses = r[0] or 0, r[1] or 0
        total = wins + losses
        wr = (wins / total * 100) if total > 0 else 0
        return {
            "wins": wins, "losses": losses,
            "wr": round(wr, 1),
            "total_roi": round(r[2] or 0, 1),
            "first_seen": r[3],
            "last_seen":  r[4],
        }
    except Exception as e:
        return {"wins": 0, "losses": 0, "wr": 0, "total_roi": 0}


def calculate_conviction_score(
    wallet_address: str,
    token_mc: float,
    current_session: str,
    current_regime: str,
) -> dict:
    """
    Master conviction scorer — combines all signals into 0-100 score.

    Scoring breakdown:
      Activity gap     (0-25): recent activity = higher score
      Session match    (0-25): trading in wallet's best session
      MC preference    (0-20): token MC in wallet's sweet spot
      Overall WR       (0-20): base wallet quality
      Velocity         (0-10): wallet actively trading lately
    """
    scores = {}
    notes  = []

    # ── 1. Activity gap (0-25) ────────────────────────────────────
    gap = get_wallet_activity_gap(wallet_address)
    if gap < 0.5:       act_score = 25   # traded in last 12hrs
    elif gap < 1:       act_score = 22   # yesterday
    elif gap < 3:       act_score = 18   # last 3 days
    elif gap < 7:       act_score = 10   # last week
    elif gap < 14:      act_score = 5    # last 2 weeks
    else:               act_score = 0    # dormant
    scores["activity"] = act_score
    notes.append(f"gap:{gap:.1f}d({act_score}pts)")

    # ── 2. Session match (0-25) ───────────────────────────────────
    sess_data = get_wallet_session_performance(wallet_address)
    best_session = sess_data.get("best_session")
    current_sess_data = sess_data["sessions"].get(current_session, {})
    current_sess_wr = current_sess_data.get("wr", 0)
    current_sess_n  = current_sess_data.get("total", 0)

    if best_session == current_session and current_sess_n >= 3:
        sess_score = 25   # in best session with data
    elif current_sess_wr >= 40 and current_sess_n >= 3:
        sess_score = 20   # strong session even if not best
    elif current_sess_wr >= 25 and current_sess_n >= 2:
        sess_score = 12
    elif current_sess_n == 0:
        sess_score = 8    # no data — neutral
    else:
        sess_score = 5    # weak session
    scores["session"] = sess_score
    notes.append(f"sess:{current_session}({current_sess_wr:.0f}%WR,{sess_score}pts)")

    # ── 3. MC preference match (0-20) ────────────────────────────
    mc_pref = get_wallet_mc_preference(wallet_address)
    mc_min  = mc_pref.get("p25", 0)
    mc_max  = mc_pref.get("p75", 999999999)
    if mc_min <= token_mc <= mc_max:
        mc_score = 20     # right in sweet spot
    elif mc_pref["min"] <= token_mc <= mc_pref["max"]:
        mc_score = 12     # within broader range
    else:
        mc_score = 0      # outside wallet's range
    scores["mc_match"] = mc_score
    notes.append(f"MC:${token_mc:,.0f}(pref${mc_min:,.0f}-${mc_max:,.0f},{mc_score}pts)")

    # ── 4. Overall WR (0-20) ─────────────────────────────────────
    stats = get_wallet_overall_stats(wallet_address)
    wr = stats.get("wr", 0)
    total_trades = stats["wins"] + stats["losses"]
    if wr >= 65 and total_trades >= 5:    wr_score = 20
    elif wr >= 55 and total_trades >= 3:  wr_score = 15
    elif wr >= 45 and total_trades >= 2:  wr_score = 10
    elif total_trades < 3:                wr_score = 8   # not enough data
    else:                                 wr_score = 3
    scores["wr"] = wr_score
    notes.append(f"WR:{wr:.0f}%({wr_score}pts)")

    # ── 5. Velocity (0-10) ───────────────────────────────────────
    vel = get_wallet_recent_velocity(wallet_address)
    if vel["velocity"] == "HIGH":         vel_score = 10
    elif vel["velocity"] == "MEDIUM":     vel_score = 7
    elif vel["velocity"] == "LOW":        vel_score = 4
    else:                                 vel_score = 0
    scores["velocity"] = vel_score
    notes.append(f"vel:{vel['velocity']}({vel_score}pts)")

    # ── Total ─────────────────────────────────────────────────────
    total = sum(scores.values())

    if total >= 70:   level = "HIGH"
    elif total >= 40: level = "MEDIUM"
    else:             level = "LOW"

    return {
        "score":       total,
        "level":       level,
        "breakdown":   scores,
        "notes":       " | ".join(notes),
        "gap_days":    gap,
        "best_session": best_session,
        "sess_wr":     current_sess_wr,
        "mc_pref":     mc_pref,
        "velocity":    vel["velocity"],
        "wallet_wr":   wr,
    }


def analyze_wallet_buy(
    wallet_address: str,
    token_address: str,
    token_symbol: str,
    token_mc: float,
    current_session: str,
    current_regime: str,
) -> dict:
    """
    Main entry point. Called when wallet_monitor detects a buy.
    Returns enriched context + conviction score.
    """
    conviction = calculate_conviction_score(
        wallet_address, token_mc, current_session, current_regime
    )

    print(
        f"WALLET ANALYZER: {wallet_address[:8]}... | "
        f"{token_symbol} MC:${token_mc:,.0f} | "
        f"Conviction: {conviction['level']} ({conviction['score']}/100) | "
        f"{conviction['notes']}"
    )

    # Log to DB for shadow analysis
    try:
        mc_pref = conviction["mc_pref"]
        in_range = 1 if mc_pref["min"] <= token_mc <= mc_pref["max"] else 0
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.execute("""
            INSERT INTO wallet_behavior_log
            (wallet_address, token_address, token_symbol,
             days_since_active, session, session_wr,
             preferred_mc_min, preferred_mc_max, token_mc,
             mc_in_range, regime, conviction_score, conviction_level, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            wallet_address, token_address, token_symbol,
            conviction["gap_days"], current_session, conviction["sess_wr"],
            mc_pref.get("p25", 0), mc_pref.get("p75", 0), token_mc,
            in_range, current_regime,
            conviction["score"], conviction["level"],
            conviction["notes"]
        ))
        # Update smart_money_alerts with conviction
        conn.execute("""
            UPDATE smart_money_alerts
            SET conviction_score = ?, conviction_level = ?
            WHERE wallet_address = ? AND token_address = ?
        """, (conviction["score"], conviction["level"],
              wallet_address, token_address))
        conn.close()
    except Exception as e:
        print(f"WALLET ANALYZER: log error {e}")

    return conviction


def get_analyzer_report() -> str:
    """Shadow report — conviction distribution and outcomes."""
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)

        # Conviction vs outcome
        rows = conn.execute("""
            SELECT wbl.conviction_level,
                   COUNT(*) as total,
                   SUM(CASE WHEN pt.roi_pct > 20 THEN 1 ELSE 0 END) as wins,
                   ROUND(AVG(pt.roi_pct), 1) as avg_roi
            FROM wallet_behavior_log wbl
            LEFT JOIN paper_trades pt
                ON wbl.token_address = pt.token_address
                AND pt.status = 'closed'
            GROUP BY wbl.conviction_level
            ORDER BY wbl.conviction_level
        """).fetchall()

        # Top wallets by conviction accuracy
        top = conn.execute("""
            SELECT wbl.wallet_address,
                   COUNT(*) as signals,
                   ROUND(AVG(wbl.conviction_score), 0) as avg_conviction,
                   SUM(CASE WHEN pt.roi_pct > 20 THEN 1 ELSE 0 END) as wins
            FROM wallet_behavior_log wbl
            LEFT JOIN paper_trades pt
                ON wbl.token_address = pt.token_address
                AND pt.status = 'closed'
            GROUP BY wbl.wallet_address
            HAVING signals >= 3
            ORDER BY avg_conviction DESC
            LIMIT 5
        """).fetchall()

        conn.close()

        report = "=== WALLET BEHAVIOR ANALYZER (SHADOW) ===\n"
        report += f"{'Level':8} | {'N':4} | {'WR':6} | {'Avg ROI':8}\n"
        for r in rows:
            wr = (r[2]/r[1]*100) if r[1] > 0 else 0
            avg_roi = r[3] if r[3] is not None else 0.0
        report += f"{str(r[0]):8} | {r[1]:4} | {wr:5.1f}% | {avg_roi:+7.1f}%\n"

        if top:
            report += "\nTop wallets by avg conviction:\n"
            for r in top:
                wr = (r[3]/r[1]*100) if r[1] > 0 else 0
                report += f"  {r[0][:12]}... | signals:{r[1]} | conv:{r[2]:.0f} | WR:{wr:.0f}%\n"

        if not rows:
            report += "No data yet — collecting...\n"

        return report
    except Exception as e:
        return f"WALLET ANALYZER report error: {e}"


if __name__ == "__main__":
    import asyncio

    async def test():
        setup_analyzer_tables()
        print("Testing WalletBehaviorAnalyzer...\n")

        # Test with a real wallet from DB
        conn = sqlite3.connect(DB_PATH, timeout=30)
        r = conn.execute("""
            SELECT address, wins, losses FROM wallets
            WHERE is_smart_money=1 AND wins >= 3
            ORDER BY wins DESC LIMIT 1
        """).fetchone()
        conn.close()

        if r:
            wallet = r[0]
            print(f"Testing wallet: {wallet[:12]}... ({r[1]}W/{r[2]}L)\n")

            result = analyze_wallet_buy(
                wallet_address=wallet,
                token_address="test_token",
                token_symbol="TEST",
                token_mc=45000,
                current_session="ASIA",
                current_regime="SIDEWAYS",
            )
            print(f"\nConviction: {result['level']} ({result['score']}/100)")
            print(f"Breakdown: {result['breakdown']}")
            print(f"Best session: {result['best_session']}")
            print(f"Velocity: {result['velocity']}")
        else:
            print("No smart money wallets found in DB")

        print(f"\n{get_analyzer_report()}")

    asyncio.run(test())
