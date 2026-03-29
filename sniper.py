# ============================================
# SOLANA SCANNER - SNIPER v1
# ============================================

import asyncio
import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import requests
import os
import json
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

# ============================================
# CONFIG
# ============================================

SNIPER_ENABLED = os.getenv("SNIPER_ENABLED", "false").lower() == "true"
SNIPER_PRIVATE_KEY = os.getenv("SNIPER_PRIVATE_KEY", "")
SNIPER_WALLET_ADDRESS = os.getenv("SNIPER_WALLET_ADDRESS", "")
JUPITER_API_KEY = os.getenv("JUPITER_API_KEY", "")
HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL", "")
HELIUS_SENDER_URL = os.getenv('HELIUS_RPC_URL', '')

# SOL mint address
SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

# Position sizing — flat $5, max 3 open trades
# Data: fees + slippage need bigger position to profit
POSITION_SIZES = {
    "ELITE": 5.0,       # flat $5 — consistent sizing
    "HIGH": 5.0,
    "score_80": 5.0,
    "score_60": 5.0,
    "default": 5.0,
}
PRIME_POSITION_SIZE = 5.0
MAX_OPEN_TRADES = 3     # never more than 3 concurrent positions

def get_dynamic_position_size(base_size: float) -> float:
    """Scale position size based on daily trade volume.
    Low volume = bigger size (L1 selective = higher quality signals)
    High volume = smaller size (spread risk)
    """
    try:
        import sqlite3 as _sq
        conn = _sq.connect('/root/solana-scanner/scanner.db', timeout=10)
        trades_today = conn.execute("""
            SELECT COUNT(*) FROM sniper_trades
            WHERE entry_time >= datetime('now', 'start of day')
        """).fetchone()[0]
        conn.close()
        if trades_today < 5:
            multiplier = 2.0    # < 5 trades/day → 2x size
        elif trades_today < 15:
            multiplier = 1.5    # 5-15 trades/day → 1.5x
        elif trades_today < 30:
            multiplier = 1.0    # 15-30 trades/day → normal
        else:
            multiplier = 0.75   # 30+ trades/day → reduce
        return round(base_size * multiplier, 1)
    except:
        return base_size

# Slippage by liquidity
SLIPPAGE_CONFIG = {
    "high": 100,        # 1% = 100 bps
    "medium": 1000,      # 10% = 1000 bps
    "low": 500,         # 5% = 500 bps
}

# Priority fees by tier (in SOL)
PRIORITY_FEES = {
    "ELITE": 0.001,
    "HIGH": 0.001,
    "default": 0.001,  # 0.001 SOL = ~$0.09 (was 0.005 = $0.45)
}

# Safety limits
MAX_POSITION_SIZE = float(os.getenv("MAX_POSITION_SIZE", "20"))  # $20 hard cap
DAILY_LOSS_LIMIT = float(os.getenv("DAILY_LOSS_LIMIT", "10"))  # $10 max daily loss
MAX_CONSECUTIVE_LOSSES = 5   # stop after 5 losses in a row
CANCEL_WINDOW_SECONDS = 0
SNIPER_MAX_MC = int(os.getenv("SNIPER_MAX_MC", "300000"))  # data: sweet spot 120k-300k
SNIPER_MIN_MC = 70000       # lowered: catch runners, exit system protects

# Database
DB_PATH = "scanner.db"


# ============================================
# SNIPER STATE
# ============================================

sniper_state = {
    "enabled": SNIPER_ENABLED,
    "daily_loss": 0.0,
    "daily_trades": 0,
    "consecutive_losses": 0,
    "total_profit": 0.0,
    "total_trades": 0,
    "wins": 0,
    "losses": 0,
    "last_reset": datetime.now().strftime("%Y-%m-%d"),
    "pending_trade": None,
    "open_positions": {},
}


# ============================================
# DATABASE SETUP
# ============================================

async def init_sniper_db():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS sniper_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                symbol TEXT,
                token_type TEXT,
                entry_price REAL,
                entry_mc REAL,
                position_size_usd REAL,
                position_size_sol REAL,
                tokens_received REAL,
                slippage_bps INTEGER,
                priority_fee REAL,
                tx_hash TEXT,
                status TEXT DEFAULT "open",
                exit_price REAL,
                exit_reason TEXT,
                profit_usd REAL,
                roi_pct REAL,
                opened_at TEXT,
                closed_at TEXT,
                smart_money_tier TEXT,
                score INTEGER,
                accumulation_signal TEXT,
                cancelled INTEGER DEFAULT 0,
                cancel_reason TEXT
            )
        ''')

        await db.execute('''
            CREATE TABLE IF NOT EXISTS sniper_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT UNIQUE,
                total_trades INTEGER DEFAULT 0,
                wins INTEGER DEFAULT 0,
                losses INTEGER DEFAULT 0,
                total_invested REAL DEFAULT 0,
                total_returned REAL DEFAULT 0,
                profit_loss REAL DEFAULT 0,
                win_rate REAL DEFAULT 0,
                best_trade REAL DEFAULT 0,
                worst_trade REAL DEFAULT 0
            )
        ''')

        print("Sniper database initialized")


# ============================================
# DAILY RESET
# ============================================

def check_daily_reset():
    today = datetime.now().strftime("%Y-%m-%d")
    if sniper_state["last_reset"] != today:
        sniper_state["daily_loss"] = 0.0
        sniper_state["daily_trades"] = 0
        sniper_state["consecutive_losses"] = 0
        sniper_state["last_reset"] = today
        print("Sniper daily stats reset for " + today)


# ============================================
# SAFETY CHECKS
# ============================================

def can_trade() -> tuple:
    check_daily_reset()

    if not sniper_state["enabled"]:
        return False, "Sniper disabled"

    if sniper_state["daily_loss"] >= DAILY_LOSS_LIMIT:
        return False, (
            "Daily loss limit hit $" +
            str(round(sniper_state["daily_loss"], 2)) +
            "/" + str(DAILY_LOSS_LIMIT)
        )

    if sniper_state["consecutive_losses"] >= MAX_CONSECUTIVE_LOSSES:
        return False, (
            str(MAX_CONSECUTIVE_LOSSES) +
            " consecutive losses - paused until tomorrow"
        )

    # Multi-trade allowed - pending_trade check removed

    return True, "OK"


# ============================================
# POSITION SIZING
# ============================================

def calculate_position_size(
    smart_money_tier: str,
    score: int,
    sol_price: float
) -> tuple:
    if smart_money_tier == "ELITE":
        usd_size = POSITION_SIZES["ELITE"]
    elif smart_money_tier == "HIGH":
        usd_size = POSITION_SIZES["HIGH"]
    elif score >= 80:
        usd_size = POSITION_SIZES["score_80"]
    elif score >= 60:
        usd_size = POSITION_SIZES["score_60"]
    else:
        usd_size = POSITION_SIZES["default"]

    usd_size = get_dynamic_position_size(usd_size)
    usd_size = min(usd_size, MAX_POSITION_SIZE)
    sol_size = usd_size / sol_price if sol_price > 0 else 0

    return usd_size, sol_size


# ============================================
# SLIPPAGE CALCULATION
# ============================================

def calculate_slippage(liquidity_usd: float) -> int:
    if liquidity_usd >= 50000:
        return SLIPPAGE_CONFIG["high"]      # 1%
    elif liquidity_usd >= 20000:
        return SLIPPAGE_CONFIG["medium"]    # 3%
    else:
        return SLIPPAGE_CONFIG["low"]       # 5%


# ============================================
# PRIORITY FEE CALCULATION
# ============================================

def calculate_priority_fee(smart_money_tier: str) -> float:
    if smart_money_tier == "ELITE":
        return PRIORITY_FEES["ELITE"]
    elif smart_money_tier == "HIGH":
        return PRIORITY_FEES["HIGH"]
    else:
        return PRIORITY_FEES["default"]


# ============================================
# JUPITER QUOTE
# ============================================

def get_jupiter_quote(
    input_mint: str,
    output_mint: str,
    amount_lamports: int,
    slippage_bps: int
) -> dict:
    try:
        url = "https://lite-api.jup.ag/swap/v1/quote"
        params = {
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": str(amount_lamports),
            "slippageBps": str(slippage_bps),
            "onlyDirectRoutes": "false",
            "asLegacyTransaction": "false",
        }

        headers = {}
        if JUPITER_API_KEY:
            headers["Authorization"] = "Bearer " + JUPITER_API_KEY

        response = requests.get(
            url,
            params=params,
            headers=headers,
            timeout=10
        )

        if response.status_code != 200:
            print("Jupiter quote error: " + str(response.status_code) + " | " + response.text[:200])
            return {}

        return response.json()

    except Exception as e:
        print("Jupiter quote error: " + str(e))
        return {}


# ============================================
# JUPITER SWAP TRANSACTION
# ============================================

def get_jupiter_swap_tx(
    quote: dict,
    wallet_address: str,
    priority_fee_lamports: int
) -> str:
    try:
        url = "https://lite-api.jup.ag/swap/v1/swap"
        payload = {
            "quoteResponse": quote,
            "userPublicKey": wallet_address,
            "wrapAndUnwrapSol": True,
            "prioritizationFeeLamports": priority_fee_lamports,
            "dynamicComputeUnitLimit": True,
        }

        headers = {"Content-Type": "application/json"}
        if JUPITER_API_KEY:
            headers["Authorization"] = "Bearer " + JUPITER_API_KEY

        response = requests.post(
            url,
            json=payload,
            headers=headers,
            timeout=10
        )

        if response.status_code != 200:
            print("Jupiter swap error: " + str(response.status_code))
            return ""

        data = response.json()
        return data.get("swapTransaction", "")

    except Exception as e:
        print("Jupiter swap tx error: " + str(e))
        return ""


# ============================================
# SIGN AND SEND TRANSACTION
# ============================================

async def sign_and_send_transaction(
    swap_tx_base64: str
) -> str:
    try:
        from solders.keypair import Keypair
        from solders.transaction import VersionedTransaction
        import base64
        import base58

        # Decode private key
        private_key_bytes = base58.b58decode(SNIPER_PRIVATE_KEY)
        keypair = Keypair.from_bytes(private_key_bytes)

        # Decode transaction
        tx_bytes = base64.b64decode(swap_tx_base64)
        tx = VersionedTransaction.from_bytes(tx_bytes)

        # Sign transaction
        signed_tx = VersionedTransaction(
            tx.message,
            [keypair]
        )

        # Serialize
        signed_bytes = bytes(signed_tx)
        signed_b64 = base64.b64encode(signed_bytes).decode()

        # Send via Helius RPC
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "sendTransaction",
            "params": [
                signed_b64,
                {
                    "encoding": "base64",
                    "skipPreflight": True,
                    "preflightCommitment": "confirmed",
                    "maxRetries": 3
                }
            ]
        }

        response = requests.post(
            HELIUS_SENDER_URL,  # Gatekeeper — MEV protected TX sending
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=30
        )

        result = response.json()
        if "error" in result:
            print("TX error: " + str(result["error"]))
            print("TX error full response: " + str(result))
            return ""
        tx_hash = result.get("result", "")
        if not tx_hash:
            print("TX empty result: " + str(result))
            return ""
        print("TX sent: " + str(tx_hash)[:20] + "...")
        return tx_hash

    except Exception as e:
        print("Sign/send error: " + str(e))
        import traceback
        traceback.print_exc()
        return ""


# ============================================
# CONFIRM TRANSACTION
# ============================================

async def confirm_transaction(
    tx_hash: str,
    max_retries: int = 20
) -> bool:
    try:
        for attempt in range(max_retries):
            payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getSignatureStatuses",
                "params": [
                    [tx_hash],
                    {"searchTransactionHistory": True}
                ]
            }

            response = requests.post(
                HELIUS_RPC_URL,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )

            result = response.json()
            statuses = (
                result.get("result", {})
                .get("value", [None])
            )

            if statuses and statuses[0]:
                status = statuses[0]
                err = status.get("err")
                conf = status.get("confirmationStatus", "")

                if err:
                    print("TX failed: " + str(err))
                    return False

                if conf in ["confirmed", "finalized"]:
                    print("TX confirmed: " + tx_hash[:16])
                    return True

            await asyncio.sleep(2)

        print("TX confirmation timeout")
        return False

    except Exception as e:
        print("Confirm error: " + str(e))
        return False


# ============================================
# SAVE TRADE
# ============================================

async def save_trade(trade_data: dict):
    try:
        await enqueue_write_sync('''
                INSERT INTO sniper_trades (
                    token_address, symbol, token_type,
                    entry_price, entry_mc, position_size_usd,
                    position_size_sol, tokens_received,
                    slippage_bps, priority_fee, tx_hash,
                    status, opened_at, smart_money_tier,
                    score, accumulation_signal, cancelled,
                    cancel_reason, entry_volume, entry_liquidity
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
            ''', (
                trade_data.get("token_address", ""),
                trade_data.get("symbol", ""),
                trade_data.get("token_type", ""),
                trade_data.get("entry_price", 0),
                trade_data.get("entry_mc", 0),
                trade_data.get("position_size_usd", 0),
                trade_data.get("position_size_sol", 0),
                trade_data.get("tokens_received", 0),
                trade_data.get("slippage_bps", 300),
                trade_data.get("priority_fee", 0),
                trade_data.get("tx_hash", ""),
                "cancelled" if trade_data.get("cancelled") else trade_data.get("status", "open"),
                datetime.now().isoformat(),
                trade_data.get("smart_money_tier", ""),
                trade_data.get("score", 0),
                trade_data.get("accumulation_signal", ""),
                1 if trade_data.get("cancelled") else 0,
                trade_data.get("cancel_reason", ""),
                trade_data.get("entry_volume", 0),
                trade_data.get("entry_liquidity", 0),
            ))
        print("Trade saved: " + trade_data.get("symbol", ""))

    except Exception as e:
        print("Save trade error: " + str(e))


# ============================================
# UPDATE TRADE ON CLOSE
# ============================================

async def close_trade(
    token_address: str,
    exit_price: float,
    exit_reason: str,
    profit_usd: float,
    roi_pct: float
):
    try:
        await enqueue_write_sync('''
                UPDATE sniper_trades
                SET
                    exit_price = ?,
                    exit_reason = ?,
                    profit_usd = ?,
                    roi_pct = ?,
                    status = "closed",
                    closed_at = ?
                WHERE token_address = ?
                AND status IN ("open", "pending_close")
            ''', (
                exit_price,
                exit_reason,
                profit_usd,
                roi_pct,
                datetime.now().isoformat(),
                token_address
            ))

        # Update sniper state
        sniper_state["total_trades"] += 1
        sniper_state["total_profit"] += profit_usd
        sniper_state["daily_trades"] += 1

        if profit_usd > 0:
            sniper_state["wins"] += 1
            sniper_state["consecutive_losses"] = 0
        else:
            sniper_state["losses"] += 1
            sniper_state["consecutive_losses"] += 1
            sniper_state["daily_loss"] += abs(profit_usd)

        # Remove from open positions
        if token_address in sniper_state["open_positions"]:
            del sniper_state["open_positions"][token_address]

        print(
            "Trade closed: " + token_address[:8] +
            " | ROI: " + str(round(roi_pct, 1)) + "%" +
            " | PnL: $" + str(round(profit_usd, 2))
        )

    except Exception as e:
        print("Close trade error: " + str(e))


# ============================================
# UPDATE DAILY STATS
# ============================================

async def update_daily_stats():
    try:
        today = datetime.now().strftime("%Y-%m-%d")
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute('''
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN profit_usd > 0 THEN 1 ELSE 0 END) as wins,
                    SUM(CASE WHEN profit_usd <= 0 THEN 1 ELSE 0 END) as losses,
                    SUM(position_size_usd) as invested,
                    SUM(position_size_usd + profit_usd) as returned,
                    SUM(profit_usd) as pnl,
                    MAX(profit_usd) as best,
                    MIN(profit_usd) as worst
                FROM sniper_trades
                WHERE DATE(opened_at) = ?
                AND cancelled = 0
                AND status = "closed"
            ''', (today,))

            row = await cursor.fetchone()
            if not row or not row[0]:
                return

            total = row[0] or 0
            wins = row[1] or 0
            losses = row[2] or 0
            invested = row[3] or 0
            returned = row[4] or 0
            pnl = row[5] or 0
            best = row[6] or 0
            worst = row[7] or 0
            win_rate = round(wins / total * 100, 1) if total > 0 else 0

            await enqueue_write('''
                INSERT OR REPLACE INTO sniper_daily (
                    date, total_trades, wins, losses,
                    total_invested, total_returned,
                    profit_loss, win_rate, best_trade, worst_trade
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                today, total, wins, losses,
                invested, returned, pnl,
                win_rate, best, worst
            ))

    except Exception as e:
        print("Daily stats error: " + str(e))


# ============================================
# GET WALLET BALANCE
# ============================================

async def get_wallet_balance() -> float:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getBalance",
            "params": [SNIPER_WALLET_ADDRESS]
        }

        response = requests.post(
            HELIUS_RPC_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10
        )

        result = response.json()
        lamports = result.get("result", {}).get("value", 0)
        sol_balance = lamports / 1e9
        return sol_balance

    except Exception as e:
        print("Balance error: " + str(e))
        return 0


# ============================================
# FORMAT PNL REPORT
# ============================================

async def format_pnl_report() -> str:
    try:
        today = datetime.now().strftime("%Y-%m-%d")
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:

            # Today stats
            cursor = await db.execute('''
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN profit_usd > 0 THEN 1 ELSE 0 END) as wins,
                    SUM(profit_usd) as pnl,
                    MAX(profit_usd) as best,
                    MIN(profit_usd) as worst
                FROM sniper_trades
                WHERE DATE(opened_at) = ?
                AND cancelled = 0
                AND status = "closed"
            ''', (today,))

            today_row = await cursor.fetchone()

            # All time stats
            cursor = await db.execute('''
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN profit_usd > 0 THEN 1 ELSE 0 END) as wins,
                    SUM(profit_usd) as pnl,
                    MAX(profit_usd) as best,
                    MIN(profit_usd) as worst
                FROM sniper_trades
                WHERE cancelled = 0
                AND status = "closed"
            ''')

            all_row = await cursor.fetchone()

            # Open positions
            cursor = await db.execute('''
                SELECT symbol, entry_price, position_size_usd,
                       opened_at, token_address
                FROM sniper_trades
                WHERE status = "open"
                AND cancelled = 0
            ''')
            open_trades = await cursor.fetchall()

            # Recent trades
            cursor = await db.execute('''
                SELECT symbol, roi_pct, profit_usd,
                       exit_reason, closed_at
                FROM sniper_trades
                WHERE status = "closed"
                AND cancelled = 0
                ORDER BY closed_at DESC
                LIMIT 5
            ''')
            recent = await cursor.fetchall()

        # Get wallet balance
        sol_balance = await get_wallet_balance()
        sol_price = sniper_state.get("sol_price", 80)
        wallet_usd = sol_balance * sol_price

        # Build report
        today_total = today_row[0] or 0
        today_wins = today_row[1] or 0
        today_pnl = today_row[2] or 0
        today_wr = round(
            today_wins / today_total * 100, 1
        ) if today_total > 0 else 0

        all_total = all_row[0] or 0
        all_wins = all_row[1] or 0
        all_pnl = all_row[2] or 0
        all_wr = round(
            all_wins / all_total * 100, 1
        ) if all_total > 0 else 0

        lines = [
            "--- SNIPER PNL REPORT ---",
            "",
            "Wallet: " + str(round(sol_balance, 4)) +
            " SOL ($" + str(round(wallet_usd, 2)) + ")",
            "Daily loss used: $" +
            str(round(sniper_state["daily_loss"], 2)) +
            "/$" + str(DAILY_LOSS_LIMIT),
            "Consecutive losses: " +
            str(sniper_state["consecutive_losses"]) +
            "/" + str(MAX_CONSECUTIVE_LOSSES),
            "",
            "--- TODAY ---",
            "Trades: " + str(today_total),
            "Win rate: " + str(today_wr) + "%",
            "PnL: $" + str(round(today_pnl, 2)),
            "",
            "--- ALL TIME ---",
            "Trades: " + str(all_total),
            "Win rate: " + str(all_wr) + "%",
            "Total PnL: $" + str(round(all_pnl, 2)),
        ]

        if open_trades:
            lines.append("")
            lines.append("--- OPEN POSITIONS ---")
            for trade in open_trades:
                symbol, entry, size, opened, addr = trade
                lines.append(
                    symbol + " | $" + str(round(size, 2)) +
                    " | " + str(opened)[:16]
                )

        if recent:
            lines.append("")
            lines.append("--- RECENT TRADES ---")
            for trade in recent:
                symbol, roi, profit, reason, closed = trade
                sign = "+" if profit > 0 else ""
                lines.append(
                    symbol + " | " + sign +
                    str(round(roi or 0, 1)) + "%" +
                    " | " + sign + "$" +
                    str(round(profit or 0, 2)) +
                    " | " + str(reason or "")
                )

        return "\n".join(lines)

    except Exception as e:
        return "PnL report error: " + str(e)


# ============================================
# CANCEL WINDOW
# ============================================

async def run_cancel_window(
    trade_info: dict,
    send_alert_func,
    cancel_callback
) -> bool:
    symbol = trade_info.get("symbol", "???")
    size_usd = trade_info.get("position_size_usd", 0)
    score = trade_info.get("score", 0)
    signal = trade_info.get("accumulation_signal", "")
    tier = trade_info.get("smart_money_tier", "")
    token_address = trade_info.get("token_address", "")

    # Store pending trade for cancel command
    sniper_state["pending_trade"] = {
        "token_address": token_address,
        "symbol": symbol,
        "cancelled": False
    }

    await send_alert_func(
        "--- SNIPER PENDING ---\n\n"
        "Token: " + symbol + "\n"
        "Size: $" + str(round(size_usd, 2)) + "\n"
        "Score: " + str(score) + "\n"
        "Signal: " + signal + "\n"
        "Tier: " + (tier if tier else "standard") + "\n\n"
        "Executing in " + str(CANCEL_WINDOW_SECONDS) + " seconds\n"
        "Type /cancel to abort"
    )

    # Wait for cancel window
    for i in range(CANCEL_WINDOW_SECONDS):
        await asyncio.sleep(1)
        pending = sniper_state.get("pending_trade", {})
        if pending and pending.get("cancelled"):
            sniper_state["pending_trade"] = None
            await send_alert_func(
                "--- TRADE CANCELLED ---\n\n"
                "Token: " + symbol + "\n"
                "Cancelled by user"
            )
            return False

    sniper_state["pending_trade"] = None
    return True


# ============================================
# MAIN SNIPE FUNCTION
# ============================================


# ============================================
# HOLD TIME ADVISOR
# Data-driven estimate based on 125 winning trades
# ============================================
def get_hold_time_estimate(entry_mc: float, atr_pct: float, score: int) -> str:
    """
    Returns hold time estimate based on paper trade analysis.
    Low MC + Low ATR = fast move (30-60min)
    Mid MC + Mid ATR = medium (1-2hrs)
    High MC + High ATR = patient (4hrs+)
    """
    try:
        # MC bucket
        if entry_mc < 100000:
            mc_signal = "fast"
        elif entry_mc < 175000:
            mc_signal = "medium"
        else:
            mc_signal = "slow"

        # ATR bucket
        if atr_pct < 28:
            atr_signal = "fast"
        elif atr_pct < 40:
            atr_signal = "medium"
        else:
            atr_signal = "slow"

        # Combined estimate
        signals = [mc_signal, atr_signal]
        fast_count = signals.count("fast")
        slow_count = signals.count("slow")

        if fast_count >= 2:
            return "⚡ FAST — expect 30-60min window | exit quickly if momentum dies"
        elif fast_count == 1 and slow_count == 0:
            return "🕐 MEDIUM-FAST — expect 1-2hr window | watch momentum closely"
        elif slow_count >= 2:
            return "🐢 SLOW BUILD — expect 4hrs+ | be patient, don't exit early"
        elif slow_count == 1 and fast_count == 0:
            return "🕐 MEDIUM-SLOW — expect 2-4hr window | hold through dips"
        else:
            return "🕐 MEDIUM — expect 1-3hr window | standard hold"
    except Exception:
        return "🕐 MEDIUM — expect 1-3hr window"

async def snipe_token(
    token_address: str,
    symbol: str,
    token_type: str,
    score: int,
    entry_price: float,
    entry_mc: float,
    liquidity_usd: float,
    accumulation_signal: str,
    smart_money_tier: str,
    sol_price: float,
    send_alert_func,
    atr_at_entry: float = 0
):
    # Safety checks
    tradeable, reason = can_trade()
    if not tradeable:
        print("SNIPER BLOCKED: " + reason)
        return
    # Max open trades check — use DB as source of truth, not memory
    import sqlite3 as _sqlite3
    try:
        _c = _sqlite3.connect(DB_PATH, timeout=30)
        _c.execute("PRAGMA busy_timeout=30000")
        _c.execute("PRAGMA busy_timeout=10000")
        _open = _c.execute(
            "SELECT COUNT(*) FROM sniper_trades WHERE status='open' AND cancelled=0"
        ).fetchone()[0]
        _c.close()
        open_count = _open
    except Exception:
        open_count = len([p for p in sniper_state.get("open_positions", {}).values()])
    if open_count >= MAX_OPEN_TRADES:
        print(f"SNIPER BLOCKED: max {MAX_OPEN_TRADES} open trades reached ({open_count} open)")
        return

    # MC filter - only under $100k
    if entry_mc > SNIPER_MAX_MC:
        print(
            "SNIPER MC FILTER: " + symbol +
            " MC $" + "{:,.0f}".format(entry_mc) +
            " over limit"
        )
        return

    if entry_mc < SNIPER_MIN_MC:
        print("SNIPER MC TOO LOW: " + symbol)
        return

    # Accumulation filter REMOVED - trade all signals

    # Score filter REMOVED — data shows zero predictive power
    # Score still used as ML feature but not as hard gate
    print(f"SNIPER SCORE (info only): {symbol} score:{score}")

    # Calculate position
    usd_size, sol_size = calculate_position_size(
        smart_money_tier, score, sol_price
    )
    slippage_bps = calculate_slippage(liquidity_usd)
    priority_fee = calculate_priority_fee(smart_money_tier)
    priority_fee_lamports = int(priority_fee * 1e9)
    sol_lamports = int(sol_size * 1e9)

    trade_info = {
        "token_address": token_address,
        "symbol": symbol,
        "token_type": token_type,
        "score": score,
        "position_size_usd": usd_size,
        "position_size_sol": sol_size,
        "accumulation_signal": accumulation_signal,
        "smart_money_tier": smart_money_tier,
        "entry_price": entry_price,
        "entry_mc": entry_mc,
        "slippage_bps": slippage_bps,
        "priority_fee": priority_fee,
        "entry_volume": liquidity_usd * 2 if liquidity_usd else 0,
        "entry_liquidity": liquidity_usd,
        "atr_at_entry": atr_at_entry,
    }

    # Run cancel window
    confirmed = await run_cancel_window(
        trade_info, send_alert_func, None
    )
    if not confirmed:
        await save_trade({**trade_info, "cancelled": True,
                         "cancel_reason": "user_cancelled"})
        return

    try:
        await send_alert_func(
            "--- EXECUTING SNIPE ---\n\n"
            "Token: " + symbol + "\n"
            "Size: $" + str(round(usd_size, 2)) +
            " (" + str(round(sol_size, 4)) + " SOL)\n"
            "Slippage: " + str(slippage_bps / 100) + "%\n"
            "Priority: " + str(priority_fee) + " SOL"
        )

        # Get Jupiter quote
        quote = get_jupiter_quote(
            input_mint=SOL_MINT,
            output_mint=token_address,
            amount_lamports=sol_lamports,
            slippage_bps=slippage_bps
        )

        if not quote:
            await send_alert_func(
                "SNIPER FAILED: Could not get Jupiter quote\n"
                "Token: " + symbol
            )
            await save_trade({
                **trade_info,
                "cancelled": True,
                "cancel_reason": "jupiter_quote_failed"
            })
            return

        tokens_out = int(
            quote.get("outAmount", 0)
        )

        # Get swap transaction
        swap_tx = get_jupiter_swap_tx(
            quote=quote,
            wallet_address=SNIPER_WALLET_ADDRESS,
            priority_fee_lamports=priority_fee_lamports
        )

        if not swap_tx:
            await send_alert_func(
                "SNIPER FAILED: Could not build transaction\n"
                "Token: " + symbol
            )
            await save_trade({
                **trade_info,
                "cancelled": True,
                "cancel_reason": "swap_tx_failed"
            })
            return

        # Sign and send
        tx_hash = await sign_and_send_transaction(swap_tx)

        if not tx_hash:
            await send_alert_func(
                "SNIPER FAILED: Transaction rejected\n"
                "Token: " + symbol
            )
            await save_trade({
                **trade_info,
                "cancelled": True,
                "cancel_reason": "tx_rejected"
            })
            return

        # Confirm on chain
        confirmed_on_chain = await confirm_transaction(tx_hash)

        if not confirmed_on_chain:
            await send_alert_func(
                "SNIPER WARNING: TX unconfirmed\n"
                "Token: " + symbol + "\n"
                "TX: " + tx_hash[:20] + "...\n"
                "Check manually on Solscan"
            )

        # Save trade
        trade_data = {
            **trade_info,
            "tx_hash": tx_hash,
            "tokens_received": tokens_out,
            "status": "open",
        }
        await save_trade(trade_data)

        # Add to open positions
        sniper_state["open_positions"][token_address] = {
            "symbol": symbol,
            "entry_price": entry_price,
            "position_size_usd": usd_size,
            "tokens_received": tokens_out,
            "opened_at": datetime.now().isoformat(),
        }

        # Hold time estimate
        _atr_pct = (atr_at_entry / entry_price * 100) if entry_price > 0 and atr_at_entry > 0 else 0
        _hold_est = get_hold_time_estimate(entry_mc, _atr_pct, score)

        await send_alert_func(
            "--- SNIPE EXECUTED ---\n\n"
            "Token: " + symbol + "\n"
            "Spent: $" + str(round(usd_size, 2)) +
            " (" + str(round(sol_size, 4)) + " SOL)\n"
            "Entry MC: $" + "{:,.0f}".format(entry_mc) + "\n"
            "TX: " + tx_hash[:20] + "...\n"
            "https://solscan.io/tx/" + tx_hash + "\n\n"
            "Hold estimate: " + _hold_est + "\n\n"
            "Exit: 2x = 100% | -30% stop loss | ATR trailing"
        )
        print(
            "SNIPED: " + symbol +
            " | $" + str(round(usd_size, 2)) +
            " | TX: " + tx_hash[:16]
        )

    except Exception as e:
        print("Snipe error: " + str(e))
        await send_alert_func(
            "SNIPER ERROR: " + str(e) + "\n"
            "Token: " + symbol
        )


# ============================================
# HELIUS CREDITS MONITOR
# ============================================

async def monitor_vps_health(send_alert_func):
    """Monitor RAM and disk usage — alert if getting tight"""
    import psutil
    while True:
        try:
            await asyncio.sleep(1800)  # check every 30 mins
            ram = psutil.virtual_memory()
            disk = psutil.disk_usage('/')
            swap = psutil.swap_memory()
            ram_pct = ram.percent
            disk_pct = disk.percent
            ram_avail_mb = ram.available / 1024 / 1024

            print(f"VPS: RAM {ram_pct:.1f}% | Disk {disk_pct:.1f}% | Avail {ram_avail_mb:.0f}MB")

            if ram_pct >= 85:
                await send_alert_func(
                    "⚠️ VPS RAM WARNING\n\n"
                    "RAM used: " + str(round(ram_pct, 1)) + "%\n"
                    "Available: " + str(round(ram_avail_mb)) + "MB\n"
                    "Swap used: " + str(round(swap.percent, 1)) + "%\n\n"
                    "Consider restarting scanner or upgrading VPS",
                    personal_only=True
                )
            if disk_pct >= 80:
                await send_alert_func(
                    "⚠️ VPS DISK WARNING\n\n"
                    "Disk used: " + str(round(disk_pct, 1)) + "%\n"
                    "Free: " + str(round(disk.free/1024/1024/1024, 1)) + "GB",
                    personal_only=True
                )
        except Exception as e:
            print(f"VPS health monitor error: {e}")
        await asyncio.sleep(1800)

async def monitor_helius_credits(send_alert_func):
    while True:
        try:
            await asyncio.sleep(3600)  # Check every hour

            api_key = os.getenv("HELIUS_API_KEY", "")
            if not api_key:
                # Extract from RPC URL
                rpc_url = HELIUS_RPC_URL
                if "api-key=" in rpc_url:
                    api_key = rpc_url.split("api-key=")[-1]

            if not api_key:
                continue

            url = (
                "https://api.helius.xyz/v0/api-usage?" +
                "api-key=" + api_key
            )
            response = requests.get(url, timeout=10)

            if response.status_code != 200:
                continue

            data = response.json()
            used = data.get("used", 0)
            limit = data.get("limit", 0)

            if limit <= 0:
                continue

            remaining_pct = (
                (limit - used) / limit * 100
            )

            print(
                "Helius credits: " +
                str(round(remaining_pct, 1)) + "% remaining"
            )

            if remaining_pct <= 20:
                await send_alert_func(
                    "--- HELIUS CREDITS WARNING ---\n\n"
                    "Credits remaining: " +
                    str(round(remaining_pct, 1)) + "%\n"
                    "Used: " + str(used) + "/" + str(limit) + "\n\n"
                    "Consider upgrading at:\n"
                    "https://dashboard.helius.dev"
                )

            if remaining_pct <= 5:
                await send_alert_func(
                    "CRITICAL: Helius credits at " +
                    str(round(remaining_pct, 1)) + "%\n"
                    "Scanner may stop working soon"
                )

        except Exception as e:
            print("Credits monitor error: " + str(e))


# ============================================
# STANDALONE TEST
# ============================================

if __name__ == "__main__":
    async def test():
        await init_sniper_db()
        print("Sniper initialized")
        print("Enabled: " + str(sniper_state["enabled"]))
        print("Daily loss limit: $" + str(DAILY_LOSS_LIMIT))
        print("Max position: $" + str(MAX_POSITION_SIZE))
        print("Cancel window: " + str(CANCEL_WINDOW_SECONDS) + "s")
        print("MC cap: $" + str(SNIPER_MAX_MC))
        print("")

        # Test safety checks
        tradeable, reason = can_trade()
        print("Can trade: " + str(tradeable) + " | " + reason)

        # Test position sizing
        usd, sol = calculate_position_size("ELITE", 75, 130)
        print("ELITE position: $" + str(usd) + " / " + str(round(sol, 4)) + " SOL")

        usd, sol = calculate_position_size("", 65, 130)
        print("Score 65 position: $" + str(usd) + " / " + str(round(sol, 4)) + " SOL")

        # Test slippage
        print("Slippage $10k liq: " + str(calculate_slippage(10000)) + " bps")
        print("Slippage $30k liq: " + str(calculate_slippage(30000)) + " bps")
        print("Slippage $60k liq: " + str(calculate_slippage(60000)) + " bps")

        # Test PnL report
        report = await format_pnl_report()
        print("")
        print(report)

    asyncio.run(test())
