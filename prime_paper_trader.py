# ============================================
# PRIME TIME SMART MONEY - PAPER TRADER v2
# Strategy: Smart money confirmed + night hours
# Target: 50%+ WR | Higher avg ROI
#
# RULES:
#   1. Smart money wallet REQUIRED (not optional)
#   2. Only trade 20:00 - 08:00 UTC
#   3. Score 45+ (looser threshold)
#   4. MC $15k - $500k (wider net)
#   5. Elite/High tier wallets only
# ============================================

import asyncio
import aiosqlite
import sqlite3
import requests
import os
from datetime import datetime, timezone

DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")

PRIME_ENABLED = True
PRIME_POSITION_SIZE = 3.0
PRIME_MIN_SCORE = 25  # lowered - smart money signal is more important than score
PRIME_MIN_MC = 60000   # data: under 60k = low WR
PRIME_MAX_MC = 400000  # data: 150k-300k sweet spot, cap at 400k
# PRIME_START_HOUR / PRIME_END_HOUR removed — now 24/7 with type-specific blocked hours
PRIME_REQUIRED_TIERS = ["ELITE", "HIGH"]
PRIME_HARD_STOP_PCT = -0.30  # matched to regular paper trader
PRIME_CHECK_INTERVAL = 15
PRIME_ATR_MULTIPLIER = 3.0  # loosened - smart money needs room to breathe
PRIME_MIN_STOP_WINDOW = 0.70  # allow more drawdown before stop floor

# ============================================
# PROFIT TAKE LEVELS - mirrors exit_executor
# Paper only: tracks locked % and moves stop
# ============================================
PRIME_EXIT_LEVELS = [
    {"name": "level1", "multiplier": 2.0,  "lock_pct": 0.25, "new_stop_pct": 0.20, "label": "2x - lock 25%"},
    {"name": "level2", "multiplier": 3.0,  "lock_pct": 0.25, "new_stop_pct": 0.80, "label": "3x - lock 25%"},
    {"name": "level3", "multiplier": 5.0,  "lock_pct": 0.20, "new_stop_pct": 2.00, "label": "5x - lock 20%"},
    {"name": "level4", "multiplier": 10.0, "lock_pct": 0.15, "new_stop_pct": 4.00, "label": "10x - lock 15%"},
    {"name": "level5", "multiplier": 20.0, "lock_pct": 0.15, "new_stop_pct": None, "label": "20x - ride it"},
]


def is_prime_time() -> bool:
    hour = datetime.now(timezone.utc).hour
    return hour >= PRIME_START_HOUR or hour < PRIME_END_HOUR

def get_current_price(token_address: str) -> tuple:
    try:
        url = "https://api.dexscreener.com/latest/dex/tokens/" + token_address
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            return 0, 0
        pairs = r.json().get("pairs", [])
        if not pairs:
            return 0, 0
        pair = pairs[0]
        price = float(pair.get("priceUsd", 0) or 0)
        h24_change = abs(float(pair.get("priceChange", {}).get("h24", 0) or 0))
        atr_estimate = price * (h24_change / 100) * 0.3 if h24_change > 0 else price * 0.05
        return price, atr_estimate
    except Exception as e:
        print("Prime price fetch error: " + str(e))
        return 0, 0

async def setup_prime_table():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS prime_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                symbol TEXT,
                token_type TEXT,
                score INTEGER,
                smart_money_tier TEXT,
                smart_money_wallet TEXT,
                position_size_usd REAL DEFAULT 0,
                entry_price REAL DEFAULT 0,
                entry_mc REAL DEFAULT 0,
                peak_price REAL DEFAULT 0,
                trailing_stop_price REAL DEFAULT 0,
                hard_stop_price REAL DEFAULT 0,
                atr_at_entry REAL DEFAULT 0,
                roi_pct REAL DEFAULT 0,
                total_pnl_usd REAL DEFAULT 0,
                exit_price REAL DEFAULT 0,
                exit_reason TEXT DEFAULT "",
                status TEXT DEFAULT "open",
                entry_hour_utc INTEGER,
                opened_at TEXT,
                closed_at TEXT,
                level1_hit INTEGER DEFAULT 0,
                level2_hit INTEGER DEFAULT 0,
                level3_hit INTEGER DEFAULT 0,
                level4_hit INTEGER DEFAULT 0,
                level5_hit INTEGER DEFAULT 0,
                locked_pct REAL DEFAULT 0,
                locked_pnl_usd REAL DEFAULT 0
            )
        ''')
        await db.commit()
    print("Prime trades table ready")

async def open_prime_trade(
    token_address: str,
    symbol: str,
    token_type: str,
    score: int,
    smart_money_tier: str,
    smart_money_wallet: str,
    entry_price: float,
    entry_mc: float,
):
    try:
        if not PRIME_ENABLED:
            return
        if smart_money_tier not in PRIME_REQUIRED_TIERS:
            print("PRIME BLOCKED (tier " + str(smart_money_tier) + "): " + symbol)
            return
        if score < PRIME_MIN_SCORE:
            print("PRIME BLOCKED (score " + str(score) + "): " + symbol)
            return
        if entry_mc < PRIME_MIN_MC or entry_mc > PRIME_MAX_MC:
            print("PRIME BLOCKED (MC $" + "{:,.0f}".format(entry_mc) + "): " + symbol)
            return
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute('''
                SELECT id FROM prime_trades
                WHERE token_address = ? AND status = "open"
            ''', (token_address,))
            existing = await cursor.fetchone()
            if existing:
                print("PRIME DUPLICATE: " + symbol)
                return
        entry_hour = datetime.now(timezone.utc).hour
        hard_stop = entry_price * (1 + PRIME_HARD_STOP_PCT)
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute('''
                INSERT INTO prime_trades (
                    token_address, symbol, token_type, score,
                    smart_money_tier, smart_money_wallet,
                    position_size_usd, entry_price, entry_mc,
                    peak_price, hard_stop_price,
                    entry_hour_utc, status, opened_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,datetime("now"))
            ''', (
                token_address, symbol, token_type, score,
                smart_money_tier, smart_money_wallet,
                PRIME_POSITION_SIZE, entry_price, entry_mc,
                entry_price, hard_stop,
                entry_hour, "open"
            ))
            await db.commit()
        # Tag with market regime + session
        try:
            from market_regime import tag_trade_with_regime
            tag_trade_with_regime(token_address, "prime_trades")
        except Exception:
            pass
        print(
            "PRIME TRADE OPENED: " + symbol +
            " | Score: " + str(score) +
            " | Tier: " + smart_money_tier +
            " | MC: $" + "{:,.0f}".format(entry_mc) +
            " | Hour: " + str(entry_hour).zfill(2) + ":00 UTC"
        )
    except Exception as e:
        print("Prime open error: " + str(e))

async def process_prime_position(position: dict) -> bool:
    try:
        token_address = position["token_address"]
        symbol = position["symbol"]
        entry_price = position["entry_price"]
        peak_price = position["peak_price"] or entry_price
        hard_stop_price = position["hard_stop_price"] or (entry_price * 0.80)
        trade_id = position["id"]
        current_price, current_atr = get_current_price(token_address)
        if current_price <= 0:
            return False
        roi_pct = ((current_price - entry_price) / entry_price) * 100
        pnl = PRIME_POSITION_SIZE * (roi_pct / 100)
        new_peak = max(peak_price, current_price)
        if current_atr > 0:
            atr_stop = new_peak - (current_atr * PRIME_ATR_MULTIPLIER)
        else:
            atr_stop = new_peak * 0.85
        min_stop = entry_price * PRIME_MIN_STOP_WINDOW
        atr_stop = max(atr_stop, min_stop)  # floor not ceiling
        prev_stop = position.get("trailing_stop_price", 0) or 0
        trailing_stop = max(prev_stop, atr_stop, hard_stop_price)
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute('''
                UPDATE prime_trades
                SET peak_price = ?,
                    trailing_stop_price = ?,
                    roi_pct = ?,
                    total_pnl_usd = ?
                WHERE id = ?
            ''', (new_peak, trailing_stop, roi_pct, pnl, trade_id))
            await db.commit()
        print(
            "PRIME " + symbol +
            " | ROI: " + "{:+.1f}".format(roi_pct) + "%" +
            " | Peak: " + "{:.8f}".format(new_peak) +
            " | Stop: " + "{:.8f}".format(trailing_stop)
        )
        # ==========================================
        # PROFIT LEVEL CHECKS
        # Paper mode: track locked % and move stop
        # ==========================================
        multiplier = current_price / entry_price if entry_price > 0 else 1.0
        locked_pct = float(position.get("locked_pct") or 0)
        locked_pnl = float(position.get("locked_pnl_usd") or 0)

        for level in PRIME_EXIT_LEVELS:
            already_hit = bool(position.get(level["name"] + "_hit", False))
            if already_hit:
                continue
            if multiplier >= level["multiplier"]:
                lock_pct = level["lock_pct"]
                lock_value = PRIME_POSITION_SIZE * lock_pct * (multiplier - 1)
                locked_pct += lock_pct * 100
                locked_pnl += lock_value

                new_stop_pct = level["new_stop_pct"]
                if new_stop_pct is not None:
                    level_stop_price = entry_price * (1 + new_stop_pct)
                    trailing_stop = max(trailing_stop, level_stop_price)

                print(
                    "PRIME LEVEL HIT: " + symbol +
                    " | " + level["label"] +
                    " | ROI: " + "{:+.1f}".format(roi_pct) + "%" +
                    " | Locked: " + "{:.0f}".format(locked_pct) + "%" +
                    " | Stop -> +" + str(int((new_stop_pct or 0) * 100)) + "%"
                )

                async with aiosqlite.connect(DB_PATH, timeout=60) as db:
                    await db.execute(f"""
                        UPDATE prime_trades
                        SET {level["name"]}_hit = 1,
                            trailing_stop_price = ?,
                            locked_pct = ?,
                            locked_pnl_usd = ?
                        WHERE id = ?
                    """, (trailing_stop, locked_pct, locked_pnl, trade_id))
                    await db.commit()

                position[level["name"] + "_hit"] = True
                position["locked_pct"] = locked_pct

        # ==========================================
        # EXIT CONDITIONS
        # ==========================================
        exit_reason = None
        if current_price <= hard_stop_price:
            exit_reason = "hard_stop_-30pct"
        elif current_price <= trailing_stop:
            if roi_pct > 0:
                exit_reason = "trailing_stop_profit"
            elif roi_pct < -12:
                exit_reason = "atr_trailing_stop"
        elif roi_pct <= -20:
            opened_at = position.get("opened_at", "")
            if opened_at:
                try:
                    opened_time = datetime.fromisoformat(opened_at)
                    mins_open = (datetime.now() - opened_time).total_seconds() / 60
                    if mins_open <= 10:
                        exit_reason = "rug_velocity"
                except:
                    pass
        if exit_reason:
            async with aiosqlite.connect(DB_PATH, timeout=60) as db:
                await db.execute('''
                    UPDATE prime_trades
                    SET status = "closed",
                        exit_reason = ?,
                        exit_price = ?,
                        roi_pct = ?,
                        total_pnl_usd = ?,
                        closed_at = datetime("now")
                    WHERE id = ?
                ''', (exit_reason, current_price, roi_pct, pnl, trade_id))
                await db.commit()
            print(
                "PRIME CLOSED: " + symbol +
                " | " + exit_reason +
                " | ROI: " + "{:+.1f}".format(roi_pct) + "%" +
                " | PnL: " + "{:+.2f}".format(pnl)
            )
            return True
        return False
    except Exception as e:
        print("Prime process error: " + str(e))
        return False

async def run_prime_paper_trader():
    await setup_prime_table()
    print("PRIME PAPER TRADER: Started | Window: 20:00-08:00 UTC | Tier: ELITE/HIGH required")
    while True:
        try:
            async with aiosqlite.connect(DB_PATH, timeout=60) as db:
                cursor = await db.execute('''
                    SELECT id, token_address, symbol, token_type,
                           score, smart_money_tier, entry_price,
                           peak_price, trailing_stop_price,
                           hard_stop_price, roi_pct, opened_at,
                           level1_hit, level2_hit, level3_hit,
                           level4_hit, level5_hit, locked_pct, locked_pnl_usd
                    FROM prime_trades
                    WHERE status = "open"
                ''')
                rows = await cursor.fetchall()
                positions = [dict(zip([
                    "id", "token_address", "symbol", "token_type",
                    "score", "smart_money_tier", "entry_price",
                    "peak_price", "trailing_stop_price",
                    "hard_stop_price", "roi_pct", "opened_at",
                    "level1_hit", "level2_hit", "level3_hit",
                    "level4_hit", "level5_hit", "locked_pct", "locked_pnl_usd"
                ], row)) for row in rows]
            if positions:
                for pos in positions:
                    await process_prime_position(pos)
                    await asyncio.sleep(0.5)
            await asyncio.sleep(PRIME_CHECK_INTERVAL)
        except Exception as e:
            print("Prime trader loop error: " + str(e))
            await asyncio.sleep(30)
