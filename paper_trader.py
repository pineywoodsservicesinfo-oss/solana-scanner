# ============================================
# SOLANA SCANNER - PAPER TRADER v1
# ============================================
# Simulates every alert as a real trade
# Uses ATR trailing stop for accurate P&L
# Runs parallel to scanner - no real money
# 
# HOW IT WORKS:
# 1. Every alert triggers open_paper_trade()
# 2. Background loop checks all open trades
# 3. ATR calculated from DexScreener candles
# 4. Trailing stop moves up as price rises
# 5. Trade closes when stop hit or level reached
# 6. Daily summary sent to Telegram
# ============================================

import asyncio
import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import requests
from datetime import datetime, timedelta
from database import DB_PATH


# ============================================
# SETTINGS
# ============================================

# Position sizes mirror real sniper
PAPER_POSITION_SIZES = {
    "ELITE":    10.0,   # $10 per trade
    "HIGH":     7.0,    # $7 per trade
    "MODERATE": 5.0,    # $5 per trade
    "DEFAULT":  3.0,    # $3 default
}

def get_dynamic_position_size(base_size: float) -> float:
    """Scale position size based on daily trade volume.
    Low volume = bigger size per trade (L1 is being selective = higher quality)
    High volume = smaller size per trade (spread risk)
    """
    try:
        import sqlite3
        conn = sqlite3.connect(DB_PATH, timeout=30)
        trades_today = conn.execute("""
            SELECT COUNT(*) FROM paper_trades
            WHERE opened_at >= datetime('now', 'start of day')
        """).fetchone()[0]
        conn.close()
        if trades_today < 5:
            multiplier = 2.0    # < 5 trades/day → 2x size (very selective)
        elif trades_today < 15:
            multiplier = 1.5    # 5-15 trades/day → 1.5x size
        elif trades_today < 30:
            multiplier = 1.0    # 15-30 trades/day → normal size
        else:
            multiplier = 0.75   # 30+ trades/day → reduce size
        return round(base_size * multiplier, 1)
    except:
        return base_size

# ATR settings
ATR_PERIOD = 14             # 14 candle ATR
ATR_MULTIPLIER = 1.5        # Flat 1.5x — aligned with exit_executor

# Hard stop before ATR takes over
HARD_STOP_PCT = -0.30       # -30% hard stop

# ============================================
# GRADUATION-SPECIFIC SETTINGS
# Data: 120 trades hit hard stop (WR 4%) vs
#       105 hit ATR stop (WR 56%) - too tight!
# Graduation tokens shake out early then run
# ============================================
GRAD_HARD_STOP_PCT  = -0.30  # tightened — moon or out, no -97% rides
GRAD_ATR_MULTIPLIER = 1.5    # Flat 1.5x — no dynamic loosening

# Profit levels - mirrors real exit executor
PAPER_EXIT_LEVELS = [
    {
        "name": "level1",
        "multiplier": 2.0,
        "sell_pct": 1.0,        # sell 100% at 2x — clean exit
        "new_stop_pct": None,
        "label": "2x - sell 100%, clean exit"
    },
]

# How often to check open paper trades
CHECK_INTERVAL_SECONDS = 20  # tightened — catch fast rugs before -90%

# Max time to hold a paper trade
MAX_HOLD_HOURS = 24


# ============================================
# DB SETUP
# ============================================

async def ensure_paper_tables():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute("PRAGMA busy_timeout=30000")
        # Main paper trades table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS paper_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                symbol TEXT,
                token_type TEXT,
                score INTEGER,
                smart_money_tier TEXT,
                position_size_usd REAL DEFAULT 0,
                entry_price REAL DEFAULT 0,
                entry_mc REAL DEFAULT 0,
                entry_liquidity REAL DEFAULT 0,
                peak_price REAL DEFAULT 0,
                current_price REAL DEFAULT 0,
                current_stop_price REAL DEFAULT 0,
                atr_at_entry REAL DEFAULT 0,
                atr_current REAL DEFAULT 0,
                trailing_stop_price REAL DEFAULT 0,
                hard_stop_price REAL DEFAULT 0,
                level1_hit INTEGER DEFAULT 0,
                level2_hit INTEGER DEFAULT 0,
                level3_hit INTEGER DEFAULT 0,
                level4_hit INTEGER DEFAULT 0,
                pct_remaining REAL DEFAULT 1.0,
                realized_pnl_usd REAL DEFAULT 0,
                unrealized_pnl_usd REAL DEFAULT 0,
                total_pnl_usd REAL DEFAULT 0,
                roi_pct REAL DEFAULT 0,
                exit_price REAL DEFAULT 0,
                exit_reason TEXT DEFAULT "",
                status TEXT DEFAULT "open",
                opened_at TEXT,
                closed_at TEXT,
                hold_hours REAL DEFAULT 0
            )
        ''')

        # Daily summary table
        await db.execute('''
            CREATE TABLE IF NOT EXISTS paper_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT,
                total_trades INTEGER DEFAULT 0,
                winning_trades INTEGER DEFAULT 0,
                losing_trades INTEGER DEFAULT 0,
                win_rate REAL DEFAULT 0,
                total_pnl_usd REAL DEFAULT 0,
                avg_roi_pct REAL DEFAULT 0,
                best_trade TEXT DEFAULT "",
                best_roi REAL DEFAULT 0,
                worst_trade TEXT DEFAULT "",
                worst_roi REAL DEFAULT 0,
                avg_hold_hours REAL DEFAULT 0,
                created_at TEXT
            )
        ''')



# ============================================
# FETCH CANDLES FROM DEXSCREENER
# Used for ATR calculation
# ============================================

def fetch_candles(token_address: str) -> list:
    try:
        url = (
            "https://api.dexscreener.com/latest/dex/tokens/" +
            token_address
        )
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return []

        data = response.json()
        pairs = data.get("pairs", [])
        if not pairs:
            return []

        # Use highest liquidity pair
        pair = max(
            pairs,
            key=lambda x: float(
                x.get("liquidity", {}).get("usd", 0) or 0
            )
        )

        # Get price history from pair data
        # DexScreener provides priceChange data
        # We construct synthetic candles from available data
        price_usd = float(pair.get("priceUsd", 0) or 0)
        price_changes = pair.get("priceChange", {})

        m5 = float(price_changes.get("m5", 0) or 0)
        h1 = float(price_changes.get("h1", 0) or 0)
        h6 = float(price_changes.get("h6", 0) or 0)
        h24 = float(price_changes.get("h24", 0) or 0)

        if not price_usd:
            return []

        # Reconstruct approximate price levels
        # from percentage changes
        price_1h_ago = price_usd / (1 + h1 / 100) if h1 != -100 else price_usd
        price_6h_ago = price_usd / (1 + h6 / 100) if h6 != -100 else price_usd
        price_24h_ago = price_usd / (1 + h24 / 100) if h24 != -100 else price_usd
        price_5m_ago = price_usd / (1 + m5 / 100) if m5 != -100 else price_usd

        # Build synthetic candles for ATR
        candles = [
            {"high": max(price_usd, price_5m_ago),
             "low": min(price_usd, price_5m_ago),
             "close": price_usd},
            {"high": max(price_5m_ago, price_1h_ago),
             "low": min(price_5m_ago, price_1h_ago),
             "close": price_5m_ago},
            {"high": max(price_1h_ago, price_6h_ago),
             "low": min(price_1h_ago, price_6h_ago),
             "close": price_1h_ago},
            {"high": max(price_6h_ago, price_24h_ago),
             "low": min(price_6h_ago, price_24h_ago),
             "close": price_6h_ago},
        ]

        return candles

    except Exception as e:
        print("Fetch candles error: " + str(e))
        return []


# ============================================
# CALCULATE ATR
# Average True Range over N periods
# True Range = max of:
#   high - low
#   abs(high - prev_close)
#   abs(low - prev_close)
# ============================================

def calculate_atr(candles: list) -> float:
    try:
        if len(candles) < 2:
            return 0

        true_ranges = []
        for i in range(1, len(candles)):
            high = candles[i]["high"]
            low = candles[i]["low"]
            prev_close = candles[i - 1]["close"]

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

def get_price_and_atr(token_address: str) -> tuple:
    try:
        url = (
            "https://api.dexscreener.com/latest/dex/tokens/" +
            token_address
        )
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return 0, 0, 0

        data = response.json()
        pairs = data.get("pairs", [])
        if not pairs:
            return 0, 0, 0

        pair = max(
            pairs,
            key=lambda x: float(
                x.get("liquidity", {}).get("usd", 0) or 0
            )
        )

        price = float(pair.get("priceUsd", 0) or 0)
        market_cap = float(pair.get("marketCap", 0) or 0)
        liquidity = float(
            pair.get("liquidity", {}).get("usd", 0) or 0
        )

        # Calculate ATR from candles
        candles = fetch_candles(token_address)
        atr = calculate_atr(candles)

        return price, market_cap, atr

    except Exception as e:
        print("Price/ATR fetch error: " + str(e))
        return 0, 0, 0


# ============================================
# OPEN PAPER TRADE
# Called by scanner when alert fires
# ============================================

async def open_paper_trade(
    token_address: str,
    symbol: str,
    token_type: str,
    score: int,
    smart_money_tier: str = "",
    entry_price: float = 0,
    entry_mc: float = 0,
    entry_liquidity: float = 0
):
    try:
        await ensure_paper_tables()

        # Paper trader is FULLY UNFILTERED - max data for ML
        # Use small default price if missing
        if not entry_price or entry_price <= 0:
            entry_price = 0.000001

        # Determine position size based on tier
        if smart_money_tier == "ELITE":
            position_size = PAPER_POSITION_SIZES["ELITE"]
        elif smart_money_tier == "HIGH":
            position_size = PAPER_POSITION_SIZES["HIGH"]
        elif smart_money_tier == "MODERATE":
            position_size = PAPER_POSITION_SIZES["MODERATE"]
        else:
            position_size = PAPER_POSITION_SIZES["DEFAULT"]
        # Dynamic sizing — scale up when L1 is selective (low volume)
        position_size = get_dynamic_position_size(position_size)

        # Calculate ATR at entry
        candles = fetch_candles(token_address)
        atr = calculate_atr(candles)

        # Use graduation-specific stops if applicable
        # Data: grad tokens need wider stops or get shaken out
        is_grad = (token_type == "graduation")
        hard_stop_pct = GRAD_HARD_STOP_PCT  if is_grad else HARD_STOP_PCT
        atr_mult      = GRAD_ATR_MULTIPLIER if is_grad else ATR_MULTIPLIER
        if is_grad:
            print(f"GRAD STOPS: {symbol} | hard:{hard_stop_pct*100:.0f}% | ATR:{atr_mult}x")

        # Hard stop price
        hard_stop_price = entry_price * (1 + hard_stop_pct)

        # Initial trailing stop = entry - (ATR * multiplier)
        # But not worse than hard stop
        if atr > 0:
            atr_stop = entry_price - (atr * atr_mult)
            trailing_stop_price = max(atr_stop, hard_stop_price)
        else:
            trailing_stop_price = hard_stop_price

        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            # Check not already tracking this token
            cursor = await db.execute('''
                SELECT id FROM paper_trades
                WHERE token_address = ?
                AND status = "open"
            ''', (token_address,))
            existing = await cursor.fetchone()

            if existing:
                return

            await enqueue_write_sync('''
                INSERT INTO paper_trades (
                    token_address, symbol, token_type,
                    score, smart_money_tier,
                    position_size_usd,
                    entry_price, entry_mc, entry_liquidity,
                    peak_price, current_price,
                    atr_at_entry, atr_current,
                    trailing_stop_price, hard_stop_price,
                    current_stop_price,
                    pct_remaining,
                    status, opened_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?,
                          ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                token_address,
                symbol,
                token_type,
                score,
                smart_money_tier,
                position_size,
                entry_price,
                entry_mc,
                entry_liquidity,
                entry_price,    # peak starts at entry
                entry_price,    # current starts at entry
                atr,
                atr,
                trailing_stop_price,
                hard_stop_price,
                trailing_stop_price,  # current stop = trailing
                1.0,            # 100% remaining
                "open",
                datetime.now().isoformat()
            ))

        # Tag with market regime + session for shadow analysis
        try:
            from market_regime import tag_trade_with_regime
            tag_trade_with_regime(token_address, "paper_trades")
        except Exception:
            pass
        print(
            "PAPER TRADE OPENED: " + symbol +
            " | $" + str(position_size) +
            " | score " + str(score) +
            " | tier " + (smart_money_tier or "NONE") +
            " | stop $" + "{:.8f}".format(trailing_stop_price)
        )

    except Exception as e:
        print("Open paper trade error: " + str(e))
        import traceback
        traceback.print_exc()


# ============================================
# UPDATE AND CHECK PAPER TRADE
# Called every 60s for each open trade
# ============================================

async def check_paper_trade(trade: dict):
    try:
        token_address = trade["token_address"]
        symbol = trade["symbol"]
        entry_price = trade["entry_price"]
        peak_price = trade["peak_price"]
        trailing_stop = trade["trailing_stop_price"]
        hard_stop = trade["hard_stop_price"]
        current_stop = trade["current_stop_price"]
        pct_remaining = trade["pct_remaining"]
        position_size = trade["position_size_usd"]
        realized_pnl = trade["realized_pnl_usd"]
        opened_at = trade["opened_at"]

        if not entry_price:
            return

        # Check max hold time
        try:
            opened_time = datetime.fromisoformat(opened_at)
            hold_hours = (
                datetime.now() - opened_time
            ).total_seconds() / 3600

            if hold_hours >= MAX_HOLD_HOURS:
                current_price, _, _ = get_price_and_atr(
                    token_address
                )
                if current_price:
                    await close_paper_trade(
                        trade, current_price,
                        "max_hold_24hr"
                    )
                return
        except Exception:
            hold_hours = 0

        # Get current price and ATR
        current_price, current_mc, current_atr = get_price_and_atr(
            token_address
        )

        if not current_price:
            return

        roi = (current_price - entry_price) / entry_price
        roi_pct = roi * 100
        multiplier = current_price / entry_price

        # CIRCUIT BREAKER — instant exit if already below hard stop
        # Catches fast rugs that dump between check cycles
        if current_price <= hard_stop:
            print(f"CIRCUIT BREAKER: {symbol} | price {current_price:.8f} <= hard stop {hard_stop:.8f} | roi:{roi_pct:.1f}%")
            await close_paper_trade(trade, current_price, "hard_stop")
            return

        # EARLY EXIT — not moving in time window
        hold_mins = hold_hours * 60
        if not trade.get("level1_hit", False):
            early_exit, early_reason = False, ""
            tok = trade.get("token_type", "graduation")
            if tok == "graduation" and hold_mins >= 3 and roi_pct <= -15:
                early_exit = True; early_reason = f"grad no momentum: {roi_pct:.1f}% at {hold_mins:.0f}mins"
            elif hold_mins >= 10 and roi_pct <= -25:
                early_exit = True; early_reason = f"no momentum: {roi_pct:.1f}% at {hold_mins:.0f}mins"
            elif hold_mins >= 30 and -5 <= roi_pct <= 5:
                early_exit = True; early_reason = f"dead money: {roi_pct:.1f}% at {hold_mins:.0f}mins"
            if early_exit:
                print(f"EARLY EXIT: {symbol} | {early_reason}")
                await close_paper_trade(trade, current_price, "early_exit")
                return
        # Update peak price if new high
        new_peak = max(peak_price, current_price)

        # Recalculate ATR trailing stop
        # Trail stop = peak - (ATR * multiplier)
        if current_atr > 0:
            # Dynamic ATR - loosens as position grows
            # Graduation tokens start with wider base multiplier
            is_grad = (trade.get("token_type") == "graduation")
            base_atr = GRAD_ATR_MULTIPLIER if is_grad else ATR_MULTIPLIER
            current_roi = (new_peak - entry_price) / entry_price if entry_price > 0 else 0
            dynamic_atr = base_atr  # flat 1.5x always
            new_atr_stop = new_peak - (
                current_atr * dynamic_atr
            )
        else:
            # Fallback: trail 25% below peak
            new_atr_stop = new_peak * 0.75

        # Trailing stop only moves UP never down
        new_trailing_stop = max(
            trailing_stop,
            new_atr_stop,
            hard_stop    # Never below hard stop
        )

        # Unrealized PnL on remaining position
        unrealized_pnl = (
            position_size * pct_remaining * roi
        )

        total_pnl = realized_pnl + unrealized_pnl

        # Update DB with current state
        await enqueue_write('''
                UPDATE paper_trades SET
                    current_price = ?,
                    peak_price = ?,
                    atr_current = ?,
                    trailing_stop_price = ?,
                    current_stop_price = ?,
                    unrealized_pnl_usd = ?,
                    total_pnl_usd = ?,
                    roi_pct = ?,
                    hold_hours = ?
                WHERE id = ?
            ''', (
                current_price,
                new_peak,
                current_atr,
                new_trailing_stop,
                new_trailing_stop,
                unrealized_pnl,
                total_pnl,
                roi_pct,
                hold_hours,
                trade["id"]
            ))

        # Update trade dict for exit checks
        trade["current_price"] = current_price
        trade["peak_price"] = new_peak
        trade["trailing_stop_price"] = new_trailing_stop
        trade["current_stop_price"] = new_trailing_stop
        trade["atr_current"] = current_atr

        # ==========================================
        # EXIT CHECKS
        # ==========================================

        # STOP LOSS - trailing stop hit
        if current_price <= new_trailing_stop:
            stop_type = (
                "hard_stop" if current_price <= hard_stop
                else "atr_trailing_stop"
            )
            await close_paper_trade(
                trade, current_price, stop_type
            )
            return

        # PROFIT LEVEL CHECKS
        for level in PAPER_EXIT_LEVELS:
            level_name = level["name"]
            already_hit = bool(trade.get(level_name + "_hit", 0))

            if already_hit:
                continue

            if multiplier >= level["multiplier"]:
                sell_pct = level["sell_pct"]
                new_stop_pct = level["new_stop_pct"]
                label = level["label"]

                # Calculate realized PnL from this partial sell
                sell_value = (
                    position_size * pct_remaining *
                    sell_pct * multiplier
                )
                sell_cost = (
                    position_size * pct_remaining * sell_pct
                )
                level_pnl = sell_value - sell_cost
                new_pct_remaining = pct_remaining * (
                    1 - sell_pct
                )
                new_realized = realized_pnl + level_pnl

                # Update stop if level has new stop
                if new_stop_pct is not None:
                    level_stop = entry_price * (
                        1 + new_stop_pct
                    )
                    level_stop = max(
                        level_stop, new_trailing_stop
                    )
                else:
                    level_stop = new_trailing_stop

                print(
                    "PAPER " + label + ": " + symbol +
                    " | +" + str(round(roi_pct, 1)) + "%" +
                    " | sold " + str(int(sell_pct * 100)) + "%" +
                    " | pnl +" + str(round(level_pnl, 2))
                )

                # Update DB
                await enqueue_write('''
                        UPDATE paper_trades SET
                            ''' + level_name + '''_hit = 1,
                            pct_remaining = ?,
                            realized_pnl_usd = ?,
                            current_stop_price = ?,
                            trailing_stop_price = ?
                        WHERE id = ?
                    ''', (
                        new_pct_remaining,
                        new_realized,
                        level_stop,
                        level_stop,
                        trade["id"]
                    ))

                # Update local state
                trade[level_name + "_hit"] = 1
                trade["pct_remaining"] = new_pct_remaining
                trade["realized_pnl_usd"] = new_realized
                trade["trailing_stop_price"] = level_stop

                # Only process one level per cycle
                break

    except Exception as e:
        print("Check paper trade error " +
              trade.get("symbol", "") + ": " + str(e))


# ============================================
# CLOSE PAPER TRADE
# ============================================

async def close_paper_trade(
    trade: dict,
    exit_price: float,
    exit_reason: str
):
    try:
        token_address = trade["token_address"]
        symbol = trade["symbol"]
        entry_price = trade["entry_price"]
        position_size = trade["position_size_usd"]
        pct_remaining = trade["pct_remaining"]
        realized_pnl = trade["realized_pnl_usd"]
        opened_at = trade["opened_at"]

        # Final ROI on remaining position
        if entry_price > 0:
            final_roi = (
                (exit_price - entry_price) / entry_price
            )
        else:
            final_roi = 0

        # Final PnL on remaining position
        remaining_value = (
            position_size * pct_remaining *
            (1 + final_roi)
        )
        remaining_cost = position_size * pct_remaining
        final_pnl = remaining_value - remaining_cost

        # Total PnL including all partial sells
        total_pnl = realized_pnl + final_pnl

        # Total ROI on full position
        total_roi_pct = (total_pnl / position_size) * 100

        # Hold time
        try:
            opened_time = datetime.fromisoformat(opened_at)
            hold_hours = (
                datetime.now() - opened_time
            ).total_seconds() / 3600
        except Exception:
            hold_hours = 0

        await enqueue_write('''
                UPDATE paper_trades SET
                    status = "closed",
                    exit_price = ?,
                    exit_reason = ?,
                    current_price = ?,
                    realized_pnl_usd = ?,
                    total_pnl_usd = ?,
                    roi_pct = ?,
                    hold_hours = ?,
                    closed_at = ?,
                    pct_remaining = 0
                WHERE id = ?
            ''', (
                exit_price,
                exit_reason,
                exit_price,
                total_pnl,
                total_pnl,
                total_roi_pct,
                hold_hours,
                datetime.now().isoformat(),
                trade["id"]
            ))

        # Update developer graph with outcome
        try:
            from developer_graph import update_deployer_outcome
            outcome = "win" if total_pnl > 0 else "rug" if total_roi_pct < -50 else "loss"
            asyncio.create_task(update_deployer_outcome(
                token_address, outcome, total_roi_pct
            ))
        except Exception as dev_err:
            pass
        # Update wallet outcomes — critical for tier accuracy
        try:
            from database import update_wallet_outcome
            wallet_outcome = "win" if total_pnl > 0 else "loss"
            # Get early buyers for this token and update all of them
            async with aiosqlite.connect(DB_PATH, timeout=60) as _wdb:
                await _wdb.execute("PRAGMA busy_timeout=30000")
                _wcur = await _wdb.execute(
                    "SELECT wallet_address FROM token_early_buyers WHERE token_address=?",
                    (token_address,)
                )
                _wrows = await _wcur.fetchall()
                for _wr in _wrows:
                    asyncio.create_task(
                        update_wallet_outcome(_wr[0], wallet_outcome, total_roi_pct)
                    )
        except Exception as _we:
            pass

        sign = "+" if total_pnl >= 0 else ""
        result = "WIN" if total_pnl > 0 else "LOSS"

        print(
            "PAPER TRADE CLOSED [" + result + "]: " + symbol +
            " | " + exit_reason +
            " | ROI " + sign + str(round(total_roi_pct, 1)) + "%" +
            " | PnL " + sign + "$" + str(round(total_pnl, 2)) +
            " | held " + str(round(hold_hours, 1)) + "hrs"
        )

    except Exception as e:
        print("Close paper trade error: " + str(e))


# ============================================
# GET OPEN PAPER TRADES
# ============================================

async def get_open_paper_trades() -> list:
    try:
        await ensure_paper_tables()
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            cursor = await db.execute('''
                SELECT
                    id, token_address, symbol,
                    token_type, score, smart_money_tier,
                    position_size_usd,
                    entry_price, entry_mc, entry_liquidity,
                    peak_price, current_price,
                    atr_at_entry, atr_current,
                    trailing_stop_price, hard_stop_price,
                    current_stop_price,
                    level1_hit, level2_hit,
                    level3_hit, level4_hit,
                    pct_remaining,
                    realized_pnl_usd, unrealized_pnl_usd,
                    total_pnl_usd, roi_pct,
                    opened_at
                FROM paper_trades
                WHERE status = "open"
                ORDER BY opened_at DESC
            ''')
            rows = await cursor.fetchall()
            trades = []
            for row in rows:
                trades.append({
                    "id": row[0],
                    "token_address": row[1],
                    "symbol": row[2],
                    "token_type": row[3],
                    "score": row[4],
                    "smart_money_tier": row[5],
                    "position_size_usd": row[6],
                    "entry_price": row[7],
                    "entry_mc": row[8],
                    "entry_liquidity": row[9],
                    "peak_price": row[10],
                    "current_price": row[11],
                    "atr_at_entry": row[12],
                    "atr_current": row[13],
                    "trailing_stop_price": row[14],
                    "hard_stop_price": row[15],
                    "current_stop_price": row[16],
                    "level1_hit": row[17],
                    "level2_hit": row[18],
                    "level3_hit": row[19],
                    "level4_hit": row[20],
                    "pct_remaining": row[21],
                    "realized_pnl_usd": row[22],
                    "unrealized_pnl_usd": row[23],
                    "total_pnl_usd": row[24],
                    "roi_pct": row[25],
                    "opened_at": row[26],
                })
            return trades
    except Exception as e:
        print("Get paper trades error: " + str(e))
        return []


# ============================================
# GENERATE DAILY SUMMARY
# ============================================

async def generate_daily_summary() -> dict:
    try:
        await ensure_paper_tables()
        today = datetime.now().strftime("%Y-%m-%d")
        yesterday = (
            datetime.now() - timedelta(days=1)
        ).strftime("%Y-%m-%d")

        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            # Get all trades closed today
            cursor = await db.execute('''
                SELECT
                    symbol, roi_pct, total_pnl_usd,
                    exit_reason, hold_hours,
                    token_type, score
                FROM paper_trades
                WHERE status = "closed"
                AND closed_at >= ?
                ORDER BY total_pnl_usd DESC
            ''', (yesterday + "T00:00:00",))
            rows = await cursor.fetchall()

            if not rows:
                return {}

            total = len(rows)
            wins = sum(1 for r in rows if r[2] > 0)
            losses = sum(1 for r in rows if r[2] <= 0)
            total_pnl = sum(r[2] for r in rows)
            avg_roi = sum(r[1] for r in rows) / total
            avg_hold = sum(r[4] for r in rows) / total
            win_rate = (wins / total * 100) if total > 0 else 0

            best = rows[0] if rows else None
            worst = rows[-1] if rows else None

            # Also get open trades summary
            cursor = await db.execute('''
                SELECT COUNT(*), SUM(total_pnl_usd),
                       AVG(roi_pct)
                FROM paper_trades
                WHERE status = "open"
            ''')
            open_row = await cursor.fetchone()
            open_count = open_row[0] or 0
            open_pnl = open_row[1] or 0
            open_avg_roi = open_row[2] or 0

            summary = {
                "date": today,
                "total_trades": total,
                "wins": wins,
                "losses": losses,
                "win_rate": round(win_rate, 1),
                "total_pnl": round(total_pnl, 2),
                "avg_roi": round(avg_roi, 1),
                "avg_hold_hours": round(avg_hold, 1),
                "best_symbol": best[0] if best else "",
                "best_roi": round(best[1], 1) if best else 0,
                "best_pnl": round(best[2], 2) if best else 0,
                "worst_symbol": worst[0] if worst else "",
                "worst_roi": round(worst[1], 1) if worst else 0,
                "open_trades": open_count,
                "open_unrealized_pnl": round(open_pnl, 2),
            }
            return summary

    except Exception as e:
        print("Daily summary error: " + str(e))
        return {}


# ============================================
# FORMAT DAILY SUMMARY FOR TELEGRAM
# ============================================

def format_daily_summary(summary: dict) -> str:
    if not summary:
        return "No paper trades closed today"

    sign = "+" if summary["total_pnl"] >= 0 else ""
    lines = [
        "--- PAPER TRADING DAILY SUMMARY ---",
        "",
        "Date: " + summary["date"],
        "Trades closed: " + str(summary["total_trades"]),
        "Win rate: " + str(summary["win_rate"]) + "%",
        "W/L: " + str(summary["wins"]) +
        "/" + str(summary["losses"]),
        "",
        "Total PnL: " + sign +
        "$" + str(summary["total_pnl"]),
        "Avg ROI: " + "{:+.1f}".format(summary["avg_roi"]) + "%",
        "Avg hold: " + str(summary["avg_hold_hours"]) + "hrs",
        "",
    ]

    if summary.get("best_symbol"):
        lines += [
            "Best: " + summary["best_symbol"] +
            " +" + str(summary["best_roi"]) + "%" +
            " ($+" + str(summary["best_pnl"]) + ")",
        ]

    if summary.get("worst_symbol"):
        lines += [
            "Worst: " + summary["worst_symbol"] +
            " " + "{:+.1f}".format(summary["worst_roi"]) + "%",
        ]

    if summary.get("open_trades", 0) > 0:
        open_sign = (
            "+" if summary["open_unrealized_pnl"] >= 0 else ""
        )
        lines += [
            "",
            "Open positions: " + str(summary["open_trades"]),
            "Unrealized: " + open_sign +
            "$" + str(summary["open_unrealized_pnl"]),
        ]

    lines += [
        "",
        "* Simulated trades only - no real money"
    ]

    return "\n".join(lines)


# ============================================
# BACKGROUND MONITOR LOOP
# Checks all open paper trades every 60s
# Sends daily summary at midnight UTC
# ============================================

async def run_paper_trader(send_alert_func=None):
    print("Paper trader starting...")
    print(
        "Checking open trades every " +
        str(CHECK_INTERVAL_SECONDS) + "s"
    )

    await ensure_paper_tables()
    last_summary_date = ""

    while True:
        try:
            # Check all open trades
            trades = await get_open_paper_trades()

            if trades:
                print(
                    "Paper: checking " +
                    str(len(trades)) + " open trades"
                )
                for trade in trades:
                    await check_paper_trade(trade)
                    await asyncio.sleep(1)

            # Daily summary at midnight UTC
            current_date = datetime.utcnow().strftime(
                "%Y-%m-%d"
            )
            current_hour = datetime.utcnow().hour

            if (current_hour == 0 and
                    current_date != last_summary_date):
                summary = await generate_daily_summary()
                if summary and send_alert_func:
                    msg = format_daily_summary(summary)
                    await send_alert_func(msg)
                last_summary_date = current_date

            await asyncio.sleep(CHECK_INTERVAL_SECONDS)

        except Exception as e:
            print("Paper trader loop error: " + str(e))
            import traceback
            traceback.print_exc()
            await asyncio.sleep(30)


# ============================================
# STANDALONE TEST
# ============================================

if __name__ == "__main__":
    async def test():
        print("Testing paper trader...")
        await ensure_paper_tables()
        print("Tables created")

        # Show settings
        print("")
        print("POSITION SIZES:")
        for tier, size in PAPER_POSITION_SIZES.items():
            print("  " + tier + ": $" + str(size))

        print("")
        print("EXIT LEVELS:")
        for level in PAPER_EXIT_LEVELS:
            stop = level.get("new_stop_pct")
            stop_str = (
                str(round(stop * 100)) + "% from entry"
                if stop is not None
                else "lottery mode"
            )
            print(
                "  " + level["label"] +
                " → sell " + str(int(level["sell_pct"] * 100)) +
                "% | stop: " + stop_str
            )

        print("")
        print(
            "ATR settings: " +
            str(ATR_PERIOD) + " period | " +
            str(ATR_MULTIPLIER) + "x multiplier"
        )
        print(
            "Hard stop: " +
            str(int(HARD_STOP_PCT * 100)) + "%"
        )
        print(
            "Max hold: " +
            str(MAX_HOLD_HOURS) + "hrs"
        )

        # Check open trades
        trades = await get_open_paper_trades()
        print("")
        print("Open paper trades: " + str(len(trades)))

        # Daily summary
        summary = await generate_daily_summary()
        if summary:
            print("")
            print(format_daily_summary(summary))
        else:
            print("No closed trades yet")

    import asyncio
    asyncio.run(test())
