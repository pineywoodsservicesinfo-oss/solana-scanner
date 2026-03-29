# ============================================
# SOLANA SCANNER - EXIT EXECUTOR v2
# Phase 3 Optimized
# 
# Changes from v1:
# - ATR-based trailing stop replaces fixed stop
# - Trailing stop moves up as price rises
# - Hard circuit breaker at -30% (rug protection)
# - Rug velocity detection unchanged (working)
# - Exit levels unchanged (working)
# - Better logging with ATR values
# - Cleaner position tracking
# - Paper trader integration
# ============================================

import asyncio
import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import requests
import os
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

DB_PATH = "scanner.db"
HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL", "")


# ============================================
# EXIT LEVELS
# Mirrors paper trader for consistency
# ============================================

EXIT_LEVELS = [
    {
        "name": "LEVEL1",
        "multiplier": 2.0,
        "sell_pct": 1.0,        # sell 100% at 2x — clean exit, no riding
        "new_stop_pct": None,
        "label": "2x - sell 100%, clean exit"
    },
]

# Hard circuit breaker - always active
# Closes position regardless of ATR stop
HARD_STOP_PCT = -0.30           # -30% from entry (pre-2x)
HARD_STOP_POST_2X = 0.40        # +40% floor after 2x hit (protect profits)

# ATR trailing stop settings
ATR_MULTIPLIER = 1.5            # Base multiplier
# Dynamic ATR - loosens as price rises
# Under 2x: 2.5x ATR (tight, protect entry)
# 2x-5x:    3.5x ATR (medium, let it breathe)
# Over 5x:  5.0x ATR (loose, ride the moon)
ATR_PERIOD = 14                 # 14 period ATR

# Rug velocity - emergency exit
RUG_VELOCITY_DROP = -0.20       # -30% drop
RUG_VELOCITY_WINDOW_MINS = 10  # Within 15 minutes


# ============================================
# ATR CALCULATION
# ============================================

def fetch_price_data(token_address: str) -> dict:
    try:
        url = (
            "https://api.dexscreener.com/latest/dex/tokens/" +
            token_address
        )
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return {}

        data = response.json()
        pairs = data.get("pairs", [])
        if not pairs:
            return {}

        pair = max(
            pairs,
            key=lambda x: float(
                x.get("liquidity", {}).get("usd", 0) or 0
            )
        )

        price = float(pair.get("priceUsd", 0) or 0)
        price_changes = pair.get("priceChange", {})

        m5 = float(price_changes.get("m5", 0) or 0)
        h1 = float(price_changes.get("h1", 0) or 0)
        h6 = float(price_changes.get("h6", 0) or 0)
        h24 = float(price_changes.get("h24", 0) or 0)

        liquidity_usd = float(pair.get("liquidity", {}).get("usd", 0) or 0)
        return {
            "price": price,
            "m5": m5,
            "h1": h1,
            "h6": h6,
            "h24": h24,
            "liquidity_usd": liquidity_usd,
        }

    except Exception as e:
        print("Price data error: " + str(e))
        return {}


def calculate_atr(price_data: dict) -> float:
    try:
        price = price_data.get("price", 0)
        if not price:
            return 0

        m5 = price_data.get("m5", 0)
        h1 = price_data.get("h1", 0)
        h6 = price_data.get("h6", 0)
        h24 = price_data.get("h24", 0)

        # Reconstruct price levels
        p_5m = price / (1 + m5/100) if m5 != -100 else price
        p_1h = price / (1 + h1/100) if h1 != -100 else price
        p_6h = price / (1 + h6/100) if h6 != -100 else price
        p_24h = price / (1 + h24/100) if h24 != -100 else price

        # True ranges between price levels
        levels = [price, p_5m, p_1h, p_6h, p_24h]
        true_ranges = []

        for i in range(1, len(levels)):
            high = max(levels[i-1], levels[i])
            low = min(levels[i-1], levels[i])
            prev_close = levels[i-1]
            tr = max(
                high - low,
                abs(high - prev_close),
                abs(low - prev_close)
            )
            true_ranges.append(tr)

        if not true_ranges:
            return 0

        return sum(true_ranges) / len(true_ranges)

    except Exception as e:
        print("ATR calc error: " + str(e))
        return 0


# ============================================
# GET CURRENT PRICE AND ATR
# ============================================

def get_current_price_atr(token_address: str) -> tuple:
    """Returns (price, atr, liquidity_usd)"""
    try:
        price_data = fetch_price_data(token_address)
        if not price_data:
            return 0, 0, 0
        price = price_data.get("price", 0)
        atr = calculate_atr(price_data)
        liq = price_data.get("liquidity_usd", 0)
        return price, atr, liq
    except Exception as e:
        print("Price/ATR error: " + str(e))
        return 0, 0, 0
    try:
        price_data = fetch_price_data(token_address)
        if not price_data:
            return 0, 0

        price = price_data.get("price", 0)
        atr = calculate_atr(price_data)

        return price, atr

    except Exception as e:
        print("Price/ATR error: " + str(e))
        return 0, 0


# ============================================
# LEGACY PRICE FETCH
# Kept for compatibility
# ============================================

def get_current_price(token_address: str) -> float:
    price, _, _liq = get_current_price_atr(token_address)
    return price


# ============================================
# DB SETUP
# ============================================

async def ensure_exit_state_table():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS exit_state (
                trade_id INTEGER PRIMARY KEY,
                level1_hit INTEGER DEFAULT 0,
                level2_hit INTEGER DEFAULT 0,
                level3_hit INTEGER DEFAULT 0,
                level4_hit INTEGER DEFAULT 0,
                current_stop_pct REAL DEFAULT -0.30,
                trailing_stop_price REAL DEFAULT 0,
                peak_price REAL DEFAULT 0,
                atr_current REAL DEFAULT 0,
                tokens_remaining REAL DEFAULT 0,
                is_lottery INTEGER DEFAULT 0,
                updated_at TEXT
            )
        ''')

        # Migrate - add new ATR columns if missing
        for col, coltype in [
            ("trailing_stop_price", "REAL DEFAULT 0"),
            ("peak_price", "REAL DEFAULT 0"),
            ("atr_current", "REAL DEFAULT 0"),
        ]:
            try:
                await db.execute(
                    "ALTER TABLE exit_state ADD COLUMN " +
                    col + " " + coltype
                )
            except Exception:
                pass



# ============================================
# GET OPEN POSITIONS
# ============================================

async def get_open_positions() -> list:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            cursor = await db.execute('''
                SELECT
                    id, token_address, symbol,
                    entry_price, entry_mc,
                    position_size_usd, tokens_received,
                    tx_hash, opened_at,
                    token_type, smart_money_tier, score,
                    entry_volume, entry_liquidity
                FROM sniper_trades
                WHERE status = "open"
                AND cancelled = 0
                AND status != "pending_close"
            ''')
            rows = await cursor.fetchall()
            positions = []
            for row in rows:
                positions.append({
                    "id": row[0],
                    "token_address": row[1],
                    "symbol": row[2],
                    "entry_price": row[3],
                    "entry_mc": row[4],
                    "position_size_usd": row[5],
                    "tokens_received": row[6],
                    "tx_hash": row[7],
                    "opened_at": row[8],
                    "token_type": row[9],
                    "smart_money_tier": row[10],
                    "score": row[11],
                    "entry_volume": row[12] or 0,
                    "entry_liquidity": row[13] or 0,
                })
            return positions

    except Exception as e:
        print("Get positions error: " + str(e))
        return []


# ============================================
# GET EXIT STATE
# ============================================

async def get_exit_state(trade_id: int) -> dict:
    try:
        await ensure_exit_state_table()

        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            cursor = await db.execute(
                'SELECT * FROM exit_state WHERE trade_id = ?',
                (trade_id,)
            )
            row = await cursor.fetchone()

            if not row:
                return {
                    "trade_id": trade_id,
                    "level1_hit": False,
                    "level2_hit": False,
                    "level3_hit": False,
                    "level4_hit": False,
                    "current_stop_pct": HARD_STOP_PCT,
                    "trailing_stop_price": 0,
                    "peak_price": 0,
                    "atr_current": 0,
                    "tokens_remaining": 0,
                    "is_lottery": False,
                }

            return {
                "trade_id": row[0],
                "level1_hit": bool(row[1]),
                "level2_hit": bool(row[2]),
                "level3_hit": bool(row[3]),
                "level4_hit": bool(row[4]),
                "current_stop_pct": row[5] or HARD_STOP_PCT,
                "trailing_stop_price": row[6] or 0,
                "peak_price": row[7] or 0,
                "atr_current": row[8] or 0,
                "tokens_remaining": row[9] or 0,
                "is_lottery": bool(row[10]),
            }

    except Exception as e:
        print("Get exit state error: " + str(e))
        return {
            "trade_id": trade_id,
            "level1_hit": False,
            "level2_hit": False,
            "level3_hit": False,
            "level4_hit": False,
            "current_stop_pct": HARD_STOP_PCT,
            "trailing_stop_price": 0,
            "peak_price": 0,
            "atr_current": 0,
            "tokens_remaining": 0,
            "is_lottery": False,
        }


# ============================================
# SAVE EXIT STATE
# ============================================

async def save_exit_state(state: dict):
    # Never save exit state for closed trades
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as _chk:
            row = await _chk.execute(
                "SELECT status FROM sniper_trades WHERE id=?",
                (state.get("trade_id"),)
            )
            r = await row.fetchone()
            if r and r[0] != "open":
                return  # trade closed — don't recreate exit state
    except Exception:
        pass
    for _attempt in range(3):
        try:
            await asyncio.sleep(_attempt * 0.3)
            await enqueue_write('''
                    INSERT OR REPLACE INTO exit_state (
                        trade_id, level1_hit, level2_hit,
                        level3_hit, level4_hit, current_stop_pct,
                        trailing_stop_price, peak_price, atr_current,
                        tokens_remaining, is_lottery, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    state["trade_id"],
                    1 if state["level1_hit"] else 0,
                    1 if state["level2_hit"] else 0,
                    1 if state["level3_hit"] else 0,
                    1 if state["level4_hit"] else 0,
                    state["current_stop_pct"],
                    state.get("trailing_stop_price", 0),
                    state.get("peak_price", 0),
                    state.get("atr_current", 0),
                    state["tokens_remaining"],
                    1 if state["is_lottery"] else 0,
                    datetime.now().isoformat()
                ))
            return
        except Exception as e:
            print(f"Save exit state error (attempt {_attempt+1}): {e}")

# ============================================
# EXECUTE PARTIAL SELL VIA JUPITER
# ============================================

async def execute_sell(
    token_address: str,
    symbol: str,
    tokens_to_sell: int,
    reason: str,
    send_alert_func
) -> tuple:
    try:
        from sniper import (
            sign_and_send_transaction,
            confirm_transaction,
            SNIPER_WALLET_ADDRESS,
            SOL_MINT
        )
        from swap_router import get_best_sell_quote, get_best_sell_tx

        # Slippage retry: Raydium first, Jupiter fallback
        slippage_attempts = [200, 300, 500, 1000]  # 2% → 3% → 5% → 10% max
        quote = None
        router_used = "failed"
        sol_out = 0
        for slippage_bps in slippage_attempts:
            quote, _, sol_out, router_used = get_best_sell_quote(
                token_address=token_address,
                tokens_to_sell=tokens_to_sell,
                slippage_bps=slippage_bps,
                token_type="momentum"
            )
            if quote:
                print(f"Sell quote OK via {router_used} at {slippage_bps/100:.0f}%: {symbol}")
                break
            print(f"Sell quote failed at {slippage_bps/100:.0f}%, waiting 10s...")
            await asyncio.sleep(10)
            import time; time.sleep(2)
        if not quote:
            print("Sell quote failed all attempts: " + symbol)
            await send_alert_func(
                "EXIT FAILED: No quote\n"
                "Token: " + symbol + "\n"
                "Reason: " + reason + "\n"
                "SELL MANUALLY ON DEX"
            )
            return False, 0

        # Use quote directly — no refresh to avoid stale TX
        sol_out_float = sol_out / 1e9

        swap_tx = get_best_sell_tx(
            quote=quote,
            router_name=router_used,
            wallet_address=SNIPER_WALLET_ADDRESS,
            priority_fee_lamports=1000000  # 0.001 SOL
        )

        if not swap_tx:
            await send_alert_func(
                "EXIT FAILED: TX build failed\n"
                "Token: " + symbol + "\n"
                "SELL MANUALLY ON DEX"
            )
            return False, 0

        # TX retry - 3 attempts
        tx_hash = None
        for attempt in range(3):
            if attempt > 0:
                print("TX retry " + str(attempt+1) + "/3: " + symbol)
                await asyncio.sleep(3)
                retry_slippage = min(slippage_bps + 300, 1000)  # max 10%
                retry_quote, _, _, retry_router = get_best_sell_quote(
                    token_address=token_address,
                    tokens_to_sell=tokens_to_sell,
                    slippage_bps=retry_slippage
                )
                if not retry_quote:
                    continue
                swap_tx = get_best_sell_tx(
                    quote=retry_quote,
                    router_name=retry_router,
                    wallet_address=SNIPER_WALLET_ADDRESS,
                    priority_fee_lamports=1000000  # 0.001 SOL
                )
                if not swap_tx:
                    continue
            tx_hash = await sign_and_send_transaction(swap_tx)
            if tx_hash:
                break
        if not tx_hash:
            # Check if token is unsellable (dead/rugged — no route exists)
            # Force close position at current price to stop retry loop
            from database import DB_PATH as _DB
            import aiosqlite as _aio
            import sqlite3 as _sq
            _conn = _sq.connect(_DB, timeout=30)
            _conn.execute("PRAGMA busy_timeout=30000")
            _trade = _conn.execute(
                "SELECT entry_price, position_size_usd FROM sniper_trades WHERE token_address=? AND status IN (\'open\', \'pending_close\')",
                (token_address,)
            ).fetchone()
            if _trade:
                _entry = float(_trade[0])
                _pos = float(_trade[1])
                _cur_price = get_current_price(token_address) or _entry * 0.01
                _roi = (_cur_price - _entry) / _entry * 100
                _profit = _pos * (_roi / 100)
                _now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
                _conn.execute(
                    "UPDATE sniper_trades SET status=\'closed\', exit_price=?, exit_reason=\'unsellable_force_close\', roi_pct=?, profit_usd=?, closed_at=? WHERE token_address=? AND status=\'open\'",
                    (_cur_price, _roi, _profit, _now, token_address)
                )
                _conn.execute("DELETE FROM exit_state WHERE trade_id IN (SELECT id FROM sniper_trades WHERE token_address=?)", (token_address,))
                _conn.execute("UPDATE exit_tracking SET is_active=0 WHERE token_address=?", (token_address,))
                _conn.commit()
                print(f"FORCE CLOSED unsellable token: {symbol} | ROI:{_roi:.1f}%")
            _conn.close()
            await send_alert_func(
                "EXIT FAILED — TOKEN UNSELLABLE\n\n"
                "Token: " + symbol + "\n"
                "No route found after 3 attempts\n"
                "Position force-closed in DB\n"
                "CA: " + token_address
            )
            return False, 0

        # Mark as pending_close immediately — prevents double-sell on next cycle
        try:
            await enqueue_write(
                "UPDATE sniper_trades SET status='pending_close' WHERE token_address=? AND status='open'",
                (token_address,)
            )
        except Exception:
            pass

        confirmed = await confirm_transaction(tx_hash)
        if not confirmed:
            print(f"TX failed on-chain: {symbol} | {tx_hash[:20]}")
            retry_quote, _, retry_sol, retry_router = get_best_sell_quote(
                token_address=token_address,
                tokens_to_sell=tokens_to_sell,
                slippage_bps=500
            )
            if retry_quote:
                retry_tx = get_best_sell_tx(
                    quote=retry_quote,
                    router_name=retry_router,
                    wallet_address=SNIPER_WALLET_ADDRESS,
                    priority_fee_lamports=1000000
                )
                if retry_tx:
                    retry_hash = await sign_and_send_transaction(retry_tx)
                    if retry_hash:
                        retry_confirmed = await confirm_transaction(retry_hash)
                        if retry_confirmed:
                            print(f"RETRY SUCCESS via {retry_router}: {symbol}")
                            sol_out_float = retry_sol / 1e9
                            tx_hash = retry_hash
                        else:
                            print(f"RETRY FAILED on-chain: {symbol}")
                            return False, 0
                    else:
                        return False, 0
                else:
                    return False, 0
            else:
                return False, 0

        await send_alert_func(
            "--- EXIT EXECUTED ---\n\n"
            "Token: " + symbol + "\n"
            "Reason: " + reason + "\n"
            "SOL received: " + str(round(sol_out_float, 4)) + "\n"
            "TX: " + tx_hash[:20] + "...\n"
            "https://solscan.io/tx/" + tx_hash
        )

        return True, sol_out_float

    except Exception as e:
        print("Execute sell error: " + str(e))
        await send_alert_func(
            "EXIT ERROR: " + str(e) + "\n"
            "Token: " + symbol + "\n"
            "SELL MANUALLY ON DEX"
        )
        return False, 0


# ============================================
# RUG VELOCITY CHECK
# Emergency exit if -30% in 15 mins
# ============================================

def check_rug_velocity(
    position: dict,
    current_price: float
) -> bool:
    try:
        entry_price = position.get("entry_price", 0)
        opened_at = position.get("opened_at", "")

        if not entry_price or not opened_at:
            return False

        opened_time = datetime.fromisoformat(opened_at)
        hold_seconds = (datetime.now() - opened_time).total_seconds()
        state["hold_seconds"] = hold_seconds
        mins_open = (
            datetime.now() - opened_time
        ).total_seconds() / 60

        if mins_open > RUG_VELOCITY_WINDOW_MINS:
            return False

        roi = (current_price - entry_price) / entry_price

        if roi <= RUG_VELOCITY_DROP:
            print(
                "RUG VELOCITY: " +
                position.get("symbol", "") +
                " " + str(round(roi * 100, 1)) +
                "% in " + str(round(mins_open, 1)) + " mins"
            )
            return True

        return False

    except Exception:
        return False


# ============================================
# PROCESS POSITION
# Core exit logic with ATR trailing stop
# ============================================

async def process_position(
    position: dict,
    send_alert_func
):
    token_address = position.get("token_address", "")
    symbol = position.get("symbol", "???")
    entry_price = position.get("entry_price", 0)
    tokens_received = position.get("tokens_received", 0)

    if not entry_price or not token_address:
        return

    # Get current price and ATR
    current_price, current_atr, current_liq = get_current_price_atr(
        token_address
    )
    if not current_price:
        return

    # LP REMOVAL DETECTION — exit immediately if liquidity extracted
    if 0 < current_liq < 500:
        print(f"LP REMOVAL: {symbol} | Liq:${current_liq:.0f} | Exiting now")
        _roi = (current_price - entry_price) / entry_price * 100
        _tokens = int(state.get("tokens_remaining", 0))
        if _tokens > 0:
            _ok, _sol = await execute_sell(token_address, symbol, _tokens, "lp_removal", send_alert_func)
            if _ok:
                await close_position(position, current_price, "lp_removal", _roi, _sol, send_alert_func, state={})
                return
        # Force close if sell failed
        await enqueue_write("UPDATE sniper_trades SET status='closed', exit_reason='lp_removal_force', roi_pct=?, closed_at=datetime('now') WHERE id=?",
                (_roi, position["id"]))
        return


    roi = (current_price - entry_price) / entry_price
    roi_pct = roi * 100
    multiplier = current_price / entry_price

    # Get exit state
    state = await get_exit_state(position["id"])

    # Calculate hold time — always available regardless of rug velocity check
    try:
        _opened_at = position.get("opened_at", "")
        if _opened_at:
            _opened_time = datetime.fromisoformat(_opened_at)
            state["hold_seconds"] = (datetime.now() - _opened_time).total_seconds()
    except Exception:
        pass
    # Initialize tokens remaining
    if state["tokens_remaining"] <= 0:
        state["tokens_remaining"] = tokens_received

    tokens_remaining = state["tokens_remaining"]
    is_lottery = state["is_lottery"]

    # ==========================================
    # UPDATE PEAK PRICE AND ATR TRAILING STOP
    # ==========================================

    # Peak price - only moves up
    peak_price = max(
        state.get("peak_price", entry_price),
        current_price
    )

    # Hard stop price — moves up after 2x hit to protect profits
    level1_hit = state.get("level1_hit", False)
    if level1_hit:
        # After 2x → floor moves to +40% of entry (protect profits)
        hard_stop_price = entry_price * (1 + HARD_STOP_POST_2X)
    else:
        hard_stop_price = entry_price * (1 + HARD_STOP_PCT)

    # ATR trailing stop — flat 1.5x, no dynamic loosening
    # (100% exit at 2x means we never need to ride further)
    if current_atr > 0:
        atr_stop = peak_price - (current_atr * ATR_MULTIPLIER)
    else:
        atr_stop = peak_price * 0.85
    # Minimum stop distance - never stop within 20% of entry
    # Prevents shake-outs on normal volatility
    min_stop = entry_price * 0.80
    atr_stop = max(atr_stop, min_stop)
    # Trailing stop only moves UP
    prev_trailing = state.get("trailing_stop_price", 0)
    hold_minutes = (state.get("hold_seconds", 0)) / 60
    if prev_trailing <= 0 or hold_minutes < 4:
        # First 4 mins or first init — hard stop only (rug protection)
        trailing_stop = hard_stop_price
    else:
        # After 4 mins — ATR trailing takes over, never below hard stop
        trailing_stop = max(prev_trailing, atr_stop, hard_stop_price)

    # Update state with new ATR values
    state["peak_price"] = peak_price
    state["atr_current"] = current_atr
    state["trailing_stop_price"] = trailing_stop

    # Persist state to DB — survives restarts
    await save_exit_state(state)

    print(
        symbol +
        " | ROI: " + "{:+.1f}".format(roi_pct) + "%" +
        " | Peak: " + "{:.8f}".format(peak_price) +
        " | Stop: " + "{:.8f}".format(trailing_stop) +
        " | ATR: " + "{:.8f}".format(current_atr) +
        " | Rem: " + str(round(tokens_remaining))
    )

    # ==========================================
    # VOLUME EMA EXIT SIGNAL
    # If profitable + volume dying = tighten ATR
    # ==========================================
    try:
        from filters import calculate_volume_ema
        current_price_data = get_current_price_atr(token_address)  # returns (price, atr, liq)
        import requests as _requests
        dex_url = "https://api.dexscreener.com/latest/dex/tokens/" + token_address
        dex_r = _requests.get(dex_url, timeout=5)
        if dex_r.status_code == 200:
            dex_data = dex_r.json()
            pairs = dex_data.get("pairs", [])
            if pairs:
                pair = pairs[0]
                vol_metrics = {
                    "volume_1hr": float(pair.get("volume", {}).get("h1", 0) or 0),
                    "volume_24hr": float(pair.get("volume", {}).get("h24", 0) or 0),
                }
                vol_ratio, _, vol_flag = calculate_volume_ema(vol_metrics)
                if roi_pct > 10 and vol_flag == "VOLUME_DYING":
                    effective_multiplier = 1.0
                    print(
                        symbol + " | VOLUME DYING | "
                        "Tightening ATR " +
                        str(ATR_MULTIPLIER) + "x -> 1.0x"
                    )
                    if current_atr > 0:
                        atr_stop = peak_price - (current_atr * effective_multiplier)
                        trailing_stop = max(trailing_stop, atr_stop)
                        state["trailing_stop_price"] = trailing_stop
                elif vol_flag in ("VOLUME_2X_SPIKE", "VOLUME_3X_SPIKE"):
                    print(symbol + " | " + vol_flag + " | Holding position")
    except Exception as ve:
        pass

    # ==========================================
    # EARLY EXIT — not moving in time window
    # Data: rugs die in 1-4 mins, winners pump in 15-20 mins
    # If down after time window → no conviction, exit clean
    # ==========================================
    hold_mins = state.get("hold_seconds", 0) / 60
    token_type_pos = position.get("token_type", "graduation")

    early_exit = False
    early_reason = ""

    # Graduation: if down -15%+ after 5 mins → likely rug
    if token_type_pos == "graduation" and hold_mins >= 5 and roi_pct <= -15:
        early_exit = True
        early_reason = f"graduation no momentum: {roi_pct:.1f}% at {hold_mins:.0f}mins"

    # Any token: if down -25%+ after 10 mins → cut it
    elif hold_mins >= 10 and roi_pct <= -25:
        early_exit = True
        early_reason = f"no momentum: {roi_pct:.1f}% at {hold_mins:.0f}mins"

    # Any token: if flat (-5% to +5%) after 30 mins → free up capital
    elif hold_mins >= 30 and -5 <= roi_pct <= 5:
        early_exit = True
        early_reason = f"dead money: {roi_pct:.1f}% at {hold_mins:.0f}mins"

    if early_exit and not state.get("level1_hit", False):
        print(f"EARLY EXIT: {symbol} | {early_reason}")
        await send_alert_func(
            "--- EARLY EXIT ---\n\n" +
            "Token: " + symbol + "\n" +
            "Reason: " + early_reason + "\n" +
            "No conviction — freeing capital"
        )
        success, sol_received = await execute_sell(
            token_address=token_address,
            symbol=symbol,
            tokens_to_sell=int(tokens_remaining),
            reason="early_exit_no_momentum",
            send_alert_func=send_alert_func
        )
        if success:
            await close_position(
                position, current_price,
                "early_exit", roi_pct,
                sol_received, send_alert_func,
                state=state
            )
        return
    # RUG VELOCITY - EMERGENCY EXIT
    # ==========================================
    if check_rug_velocity(position, current_price):
        await send_alert_func(
            "--- RUG VELOCITY ---\n\n"
            "Token: " + symbol + "\n"
            "Drop: " + str(round(roi_pct, 1)) +
            "% in 15 mins\n"
            "EMERGENCY EXIT"
        )
        success, sol_received = await execute_sell(
            token_address=token_address,
            symbol=symbol,
            tokens_to_sell=int(tokens_remaining),
            reason="rug_velocity",
            send_alert_func=send_alert_func
        )
        if success:
            await close_position(
                position, current_price,
                "rug_velocity", roi_pct,
                sol_received, send_alert_func,
                state=state
            )
        return

    # ==========================================
    # STOP LOSS CHECK
    # ATR trailing stop OR hard stop
    # ==========================================
    stop_hit = False
    stop_reason = ""

    if current_price <= hard_stop_price:
        stop_hit = True
        stop_reason = "hard_stop_" + str(
            int(HARD_STOP_PCT * 100)
        ) + "pct"
    elif not is_lottery and current_price <= trailing_stop:
        stop_hit = True
        stop_reason = "atr_trailing_stop"

    if stop_hit:
        await send_alert_func(
            "--- STOP LOSS HIT ---\n\n"
            "Token: " + symbol + "\n"
            "Type: " + stop_reason + "\n"
            "ROI: " + str(round(roi_pct, 1)) + "%\n"
            "Stop was: $" + "{:.8f}".format(trailing_stop) + "\n"
            "ATR: " + "{:.8f}".format(current_atr) + "\n"
            "Selling all remaining"
        )
        success, sol_received = await execute_sell(
            token_address=token_address,
            symbol=symbol,
            tokens_to_sell=int(tokens_remaining),
            reason=stop_reason,
            send_alert_func=send_alert_func
        )
        if success:
            await close_position(
                position, current_price,
                stop_reason, roi_pct,
                sol_received, send_alert_func,
                state=state
            )
        return

    # ==========================================
    # PROFIT LEVEL CHECKS
    # ==========================================
    for level in EXIT_LEVELS:
        level_name = level["name"].lower()
        already_hit = state.get(level_name + "_hit", False)

        if already_hit:
            continue

        if multiplier >= level["multiplier"]:
            sell_pct = level["sell_pct"]
            tokens_to_sell = int(tokens_remaining * sell_pct)
            new_stop_pct = level["new_stop_pct"]
            label = level["label"]

            await send_alert_func(
                "--- EXIT LEVEL HIT ---\n\n"
                "Token: " + symbol + "\n"
                "Level: " + label + "\n"
                "ROI: +" + str(round(roi_pct, 1)) + "%" +
                " (" + str(round(multiplier, 1)) + "x)\n"
                "ATR stop was: $" +
                "{:.8f}".format(trailing_stop) + "\n"
                "Selling: " + str(int(sell_pct * 100)) + "%"
            )

            success, sol_received = await execute_sell(
                token_address=token_address,
                symbol=symbol,
                tokens_to_sell=tokens_to_sell,
                reason=label,
                send_alert_func=send_alert_func
            )

            # Mark hit immediately to prevent repeat triggers
            state[level_name + "_hit"] = True
            await save_exit_state(state)
            if success:
                tokens_sold = tokens_to_sell
                state["tokens_remaining"] = (
                    tokens_remaining - tokens_sold
                )
                # Track realized PnL from this partial sell
                partial_cost = position_size_usd * (tokens_sold / tokens_received) if tokens_received > 0 else 0
                partial_return = sol_received * sniper_state.get("sol_price", 80)
                partial_pnl = partial_return - partial_cost
                state["realized_pnl_usd"] = state.get("realized_pnl_usd", 0) + partial_pnl

                if new_stop_pct is not None:
                    # Move stop to level's stop
                    level_stop_price = entry_price * (
                        1 + new_stop_pct
                    )
                    # But keep ATR stop if it's higher
                    new_stop_price = max(
                        level_stop_price,
                        trailing_stop
                    )
                    state["trailing_stop_price"] = new_stop_price
                    state["current_stop_pct"] = new_stop_pct

                    await send_alert_func(
                        "Stop moved to $" +
                        "{:.8f}".format(new_stop_price) +
                        " (" + str(round(new_stop_pct * 100)) +
                        "% from entry)"
                    )
                else:
                    # Level 4 - lottery mode
                    state["is_lottery"] = True
                    await send_alert_func(
                        "LOTTERY MODE\n"
                        "Remaining " +
                        str(round(
                            state["tokens_remaining"] /
                            tokens_received * 100, 1
                        )) + "% - no stop\nLet it ride"
                    )

                await save_exit_state(state)
                # If sold 100% — close the position in DB
                if sell_pct >= 1.0:
                    await close_position(
                        position, current_price,
                        label, roi_pct,
                        sol_received, send_alert_func,
                        state=state
                    )
                    return

            break

    # Save updated ATR state every cycle
    await save_exit_state(state)


# ============================================
# CLOSE POSITION
# ============================================

async def close_position(
    position: dict,
    exit_price: float,
    exit_reason: str,
    roi_pct: float,
    sol_received: float,
    send_alert_func,
    state: dict = None
):
    try:
        from sniper import (
            close_trade,
            update_daily_stats,
            sniper_state
        )
        from rug_cluster import record_loss

        trade_id = position["id"]
        symbol = position["symbol"]
        position_size_usd = position.get("position_size_usd", 0)
        sol_price = sniper_state.get("sol_price", 80)

        returned_usd = sol_received * sol_price
        # Use remaining cost basis not full position
        # Safe state fallback if not passed in
        if state is None:
            state = {}
        tokens_received = position.get("tokens_received", 1)
        tokens_remaining = state.get("tokens_remaining", tokens_received)
        pct_remaining = (tokens_remaining / tokens_received) if tokens_received > 0 else 1.0
        cost_basis = position_size_usd * pct_remaining
        # Add any realized PnL from partial sells
        realized_pnl = state.get("realized_pnl_usd", 0)
        profit_usd = (returned_usd - cost_basis) + realized_pnl

        await close_trade(
            token_address=position["token_address"],
            exit_price=exit_price,
            exit_reason=exit_reason,
            profit_usd=profit_usd,
            roi_pct=roi_pct
        )
        # Clean up exit state so executor stops monitoring
        try:
            await enqueue_write(
                "DELETE FROM exit_state WHERE trade_id = ?",
                (position["id"],)
            )
        except Exception as es_err:
            print("Exit state cleanup error: " + str(es_err))

        await update_daily_stats()

        if roi_pct <= -40:
            record_loss(symbol, roi_pct)
        # Update developer graph outcome
        try:
            from developer_graph import update_deployer_outcome
            outcome = "win" if roi_pct >= 20 else "rug" if roi_pct <= -50 else "loss"
            await update_deployer_outcome(
                position["token_address"], outcome, roi_pct
            )
        except Exception as dge:
            print(f"Dev outcome error: {dge}")

        # Update funding fingerprint cluster outcome
        try:
            from funding_fingerprint import update_cluster_outcome
            update_cluster_outcome(position["token_address"], roi_pct)
        except Exception as _foe:
            pass
        # Register for reentry monitoring
        try:
            from reentry_detector import register_for_reentry
            register_for_reentry(
                token_address=position["token_address"],
                symbol=symbol,
                stop_price=exit_price,
                entry_price=position.get("entry_price", 0),
                position_size_usd=position_size_usd,
                smart_money_tier=position.get("smart_money_tier", ""),
                score=position.get("score", 0),
                token_type="momentum",
                entry_volume=state.get("entry_volume", 0),
            )
        except Exception as re:
            print("Reentry register error: " + str(re))

        sign = "+" if profit_usd >= 0 else ""
        # Build rich public trade close message
        if roi_pct >= 100:
            outcome_emoji = "🔥"
            outcome_label = "MOONSHOT"
        elif roi_pct >= 20:
            outcome_emoji = "✅"
            outcome_label = "WIN"
        elif roi_pct >= -20:
            outcome_emoji = "➖"
            outcome_label = "SCRATCH"
        elif roi_pct >= -50:
            outcome_emoji = "❌"
            outcome_label = "LOSS"
        else:
            outcome_emoji = "💀"
            outcome_label = "RUG"

        multiplier_str = str(round(exit_price / position.get("entry_price", exit_price), 2)) + "x" if position.get("entry_price") else ""

        public_msg = (
            outcome_emoji + " " + outcome_label + " — " + symbol + "\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "ROI:      " + sign + str(round(roi_pct, 1)) + "% " + multiplier_str + "\n"
            "PnL:      " + sign + "$" + str(round(profit_usd, 2)) + "\n"
            "Exit via: " + exit_reason.replace("_", " ") + "\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Piney Sniper | Solana"
        )
        personal_msg = (
            outcome_emoji + " POSITION CLOSED — " + symbol + "\n\n"
            "ROI:       " + sign + str(round(roi_pct, 1)) + "%\n"
            "PnL:       " + sign + "$" + str(round(profit_usd, 2)) + "\n"
            "Invested:  $" + str(round(position_size_usd, 2)) + "\n"
            "Returned:  $" + str(round(returned_usd, 2)) + "\n"
            "Exit:      " + exit_reason + "\n"
            "Type:      " + position.get("token_type", "?") + "\n"
            "Score:     " + str(position.get("score", "?"))
        )
        # Public channel — clean trade result only
        from alerts import send_alert as _pub_alert
        import asyncio as _aio
        _aio.create_task(_pub_alert(public_msg, public=True))
        # Personal channel — full details
        await send_alert_func(personal_msg)

    except Exception as e:
        print("Close position error: " + str(e))


# ============================================
# MAIN EXIT MONITOR LOOP
# ============================================


# ============================================
# COPY TRADE MIRROR SELL
# Called from wallet_monitor when elite wallet sells
# ============================================
async def mirror_sell(
    token_address: str,
    sell_pct: float,
    send_alert_func
):
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            cursor = await db.execute("""
                SELECT id, symbol, tokens_received, status
                FROM sniper_trades
                WHERE token_address = ?
                AND status = "open"
                AND token_type = "copy_trade"
                ORDER BY opened_at DESC
                LIMIT 1
            """, (token_address,))
            row = await cursor.fetchone()

        if not row:
            print("MIRROR SELL: no open copy trade for " + token_address[:8])
            return

        trade_id = row[0]
        symbol = row[1]
        tokens_received = row[2] or 0

        if tokens_received <= 0:
            print("MIRROR SELL: no tokens to sell for " + symbol)
            return

        tokens_to_sell = int(tokens_received * sell_pct)
        is_full_exit = sell_pct >= 0.90

        print(
            "MIRROR SELL: " + symbol +
            " | " + "{:.0%}".format(sell_pct) +
            " | tokens: " + str(tokens_to_sell)
        )

        await send_alert_func(
            "--- MIRROR SELL ---\n\n"
            "Token: " + symbol + "\n"
            "Elite wallet sold: " + "{:.0%}".format(sell_pct) + "\n"
            "Mirroring sell..."
        )

        success, sol_received = await execute_sell(
            token_address=token_address,
            symbol=symbol,
            tokens_to_sell=tokens_to_sell,
            reason="copy_trade_mirror_" + "{:.0%}".format(sell_pct),
            send_alert_func=send_alert_func
        )

        if success:
            if is_full_exit:
                await enqueue_write("""
                        UPDATE sniper_trades
                        SET status = "closed",
                            exit_reason = "copy_trade_mirror_full",
                            closed_at = datetime("now")
                        WHERE id = ?
                    """, (trade_id,))
            else:
                remaining = tokens_received - tokens_to_sell
                await enqueue_write("""
                        UPDATE exit_state
                        SET tokens_remaining = ?
                        WHERE trade_id = ?
                    """, (remaining, trade_id))
            print("MIRROR SELL SUCCESS: " + symbol)

    except Exception as e:
        print("Mirror sell error: " + str(e))
        import traceback
        traceback.print_exc()

async def run_exit_executor(send_alert_func):
    print("Exit executor v2 starting...")
    print(
        "ATR trailing stop: " +
        str(ATR_MULTIPLIER) + "x multiplier"
    )
    print(
        "Hard stop: " + str(int(HARD_STOP_PCT * 100)) + "%"
    )

    await ensure_exit_state_table()

    while True:
        try:
            from sniper import sniper_state

            if not sniper_state.get("enabled"):
                await asyncio.sleep(30)
                continue

            positions = await get_open_positions()

            if positions:
                print(
                    "Exit executor: monitoring " +
                    str(len(positions)) + " positions"
                )
                for position in positions:
                    try:
                        await process_position(
                            position, send_alert_func
                        )

                        await asyncio.sleep(2)
                    except Exception as e:
                        print(
                            "Position error " +
                            position.get("symbol", "") +
                            ": " + str(e)
                        )

            # Auto-cancel ghost trades with no tx_hash after 5 minutes
            await enqueue_write('''UPDATE sniper_trades
                    SET status = "cancelled", cancel_reason = "no_tx_hash",
                    closed_at = datetime("now")
                    WHERE status = "open"
                    AND (tx_hash = "" OR tx_hash IS NULL)
                    AND datetime(opened_at) < datetime("now", "-5 minutes")''')
            await asyncio.sleep(15)

        except Exception as e:
            print("Exit executor error: " + str(e))
            import traceback
            traceback.print_exc()
            await asyncio.sleep(30)


# ============================================
# STANDALONE TEST
# ============================================

if __name__ == "__main__":
    async def test():
        print("Exit executor v2 test")
        print("")

        await ensure_exit_state_table()

        print("EXIT LEVELS:")
        for level in EXIT_LEVELS:
            stop = level.get("new_stop_pct")
            stop_str = (
                str(round(stop * 100)) + "% from entry"
                if stop is not None
                else "LOTTERY MODE"
            )
            print(
                "  " + level["label"] +
                " → stop: " + stop_str
            )

        print("")
        print(
            "Hard stop:      " +
            str(int(HARD_STOP_PCT * 100)) + "%"
        )
        print(
            "ATR multiplier: " + str(ATR_MULTIPLIER) + "x"
        )
        print(
            "Rug velocity:   " +
            str(int(RUG_VELOCITY_DROP * 100)) +
            "% in " + str(RUG_VELOCITY_WINDOW_MINS) + " mins"
        )

        positions = await get_open_positions()
        print("")
        print("Open positions: " + str(len(positions)))

    import asyncio
    asyncio.run(test())
# ============================================
# EXIT TRACKING (moved from exit_signals.py)
# ============================================
async def add_to_exit_tracking(
    token_address: str,
    token_name: str,
    symbol: str,
    entry_price: float,
    entry_market_cap: float,
    token_type: str
):
    try:
        await enqueue_write('''
                INSERT OR IGNORE INTO exit_tracking
                (token_address, token_name, symbol, entry_price,
                 entry_market_cap, peak_price, peak_market_cap,
                 current_price, token_type, alerted_at, last_checked)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                token_address,
                token_name,
                symbol,
                entry_price,
                entry_market_cap,
                entry_price,
                entry_market_cap,
                entry_price,
                token_type,
                datetime.now().isoformat(),
                datetime.now().isoformat()
            ))
        print("Added to exit tracking: " + symbol)
    except Exception as e:
        print("Exit tracking error: " + str(e))
