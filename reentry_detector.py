# ============================================
# REENTRY DETECTOR v1
# Monitors tokens after stop loss exit
# Re-enters on confirmed volume + price reversal
# ============================================

import asyncio
import aiosqlite
import requests
from datetime import datetime, timedelta
from typing import Optional

# ============================================
# SETTINGS
# ============================================
DB_PATH = "scanner.db"

# Price recovery required from stop price
REENTRY_RECOVERY_PCT = 0.15      # 15% bounce from stop level

# Volume spike required vs entry volume
REENTRY_VOLUME_MULTIPLIER = 1.5  # Current volume > 1.5x entry volume

# How long to monitor after stop loss
MONITOR_WINDOW_MINUTES = 45      # Watch for 45 mins after exit

# Minimum time before re-entry allowed
MIN_REENTRY_DELAY_MINUTES = 5    # Wait at least 5 mins after stop

# Max re-entries per token per day
MAX_REENTRIES = 2

# ============================================
# REENTRY STATE
# ============================================
reentry_state = {}

# ============================================
# GET CURRENT PRICE AND VOLUME
# ============================================
def get_price_and_volume(token_address: str) -> tuple:
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{token_address}"
        response = requests.get(url, timeout=8)
        if response.status_code != 200:
            return 0, 0, 0
        data = response.json()
        pairs = data.get("pairs", [])
        if not pairs:
            return 0, 0, 0
        pair = pairs[0]
        price = float(pair.get("priceUsd", 0) or 0)
        volume = pair.get("volume", {}).get("h1", 0) or 0
        txns = pair.get("txns", {}).get("h1", {})
        buys = txns.get("buys", 0) or 0
        sells = txns.get("sells", 0) or 0
        total = buys + sells
        buy_ratio = buys / total if total > 0 else 0
        return price, volume, buy_ratio
    except Exception as e:
        print(f"Reentry price error: {e}")
        return 0, 0, 0

# ============================================
# CHECK REENTRY CONDITIONS
# ============================================
def check_reentry_conditions(token_address: str, state: dict) -> tuple:
    symbol = state.get("symbol", "???")
    stop_price = state.get("stop_price", 0)
    exit_time = state.get("exit_time")
    reentry_count = state.get("reentry_count", 0)

    if reentry_count >= MAX_REENTRIES:
        return False, "max_reentries"

    if exit_time:
        mins_since_exit = (datetime.utcnow() - exit_time).total_seconds() / 60
        if mins_since_exit < MIN_REENTRY_DELAY_MINUTES:
            return False, "too_soon"
        if mins_since_exit > MONITOR_WINDOW_MINUTES:
            return False, "window_expired"

    current_price, current_volume, buy_ratio = get_price_and_volume(token_address)
    if not current_price:
        return False, "no_price"

    entry_volume = state.get("entry_volume", 0)

    # Price must recover 15% from stop price
    if stop_price > 0:
        recovery_pct = (current_price - stop_price) / stop_price
        if recovery_pct < REENTRY_RECOVERY_PCT:
            print(f"REENTRY {symbol}: recovery {recovery_pct*100:.1f}% < {REENTRY_RECOVERY_PCT*100:.0f}% needed")
            return False, "insufficient_recovery"

    # Volume must spike 1.5x vs entry volume
    volume_ratio = 1.0
    if entry_volume > 0 and current_volume > 0:
        volume_ratio = current_volume / entry_volume
        if volume_ratio < REENTRY_VOLUME_MULTIPLIER:
            print(f"REENTRY {symbol}: volume {volume_ratio:.1f}x < {REENTRY_VOLUME_MULTIPLIER}x needed")
            return False, "insufficient_volume"

    # Buyers must be dominating
    if buy_ratio < 0.55:
        print(f"REENTRY {symbol}: buy ratio {buy_ratio:.0%} too low")
        return False, "low_buy_ratio"

    reason = (
        f"recovery +{recovery_pct*100:.1f}% | "
        f"volume {volume_ratio:.1f}x | "
        f"buys {buy_ratio:.0%}"
    )
    return True, reason

# ============================================
# REGISTER TOKEN FOR REENTRY MONITORING
# Call this from exit_executor after stop loss
# ============================================
def register_for_reentry(
    token_address: str,
    symbol: str,
    stop_price: float,
    entry_price: float,
    position_size_usd: float,
    smart_money_tier: str,
    score: int,
    token_type: str,
    entry_volume: float = 0,
):
    existing = reentry_state.get(token_address, {})
    if existing.get("reentry_count", 0) >= MAX_REENTRIES:
        print(f"REENTRY {symbol}: max reentries reached")
        return

    reentry_state[token_address] = {
        "symbol": symbol,
        "stop_price": stop_price,
        "exit_time": datetime.utcnow(),
        "entry_price": entry_price,
        "position_size_usd": position_size_usd,
        "smart_money_tier": smart_money_tier,
        "score": score,
        "token_type": token_type,
        "reentry_count": existing.get("reentry_count", 0),
        "monitoring": True,
        "entry_volume": entry_volume,
    }
    print(f"REENTRY MONITOR: watching {symbol} for reversal ({MONITOR_WINDOW_MINUTES}min window)")

# ============================================
# MAIN REENTRY MONITOR LOOP
# ============================================
async def run_reentry_detector(send_alert_func):
    print("Reentry detector v1 starting...")
    print(
        f"Settings: {REENTRY_RECOVERY_PCT*100:.0f}% recovery | "
        f"{REENTRY_VOLUME_MULTIPLIER}x volume | "
        f"{MONITOR_WINDOW_MINUTES}min window"
    )

    await asyncio.sleep(30)

    while True:
        try:
            if not reentry_state:
                await asyncio.sleep(30)
                continue

            expired = []
            for token_address, state in list(reentry_state.items()):
                if not state.get("monitoring"):
                    expired.append(token_address)
                    continue

                symbol = state.get("symbol", "???")
                exit_time = state.get("exit_time")

                if exit_time:
                    mins = (datetime.utcnow() - exit_time).total_seconds() / 60
                    if mins > MONITOR_WINDOW_MINUTES:
                        print(f"REENTRY {symbol}: monitor window expired")
                        expired.append(token_address)
                        continue

                should_reenter, reason = check_reentry_conditions(token_address, state)

                if should_reenter:
                    print(f"REENTRY SIGNAL: {symbol} | {reason}")
                    current_price, _, _ = get_price_and_volume(token_address)

                    try:
                        from sniper import snipe_token
                        reentry_state[token_address]["reentry_count"] += 1
                        reentry_state[token_address]["monitoring"] = False

                        await send_alert_func(
                            "--- REENTRY SIGNAL ---\n\n"
                            "Token: " + symbol + "\n"
                            "Reason: " + reason + "\n"
                            "Stop was: $" + f"{state['stop_price']:.8f}" + "\n"
                            "Reentry: $" + f"{current_price:.8f}" + "\n"
                            "Size: $" + str(round(state['position_size_usd'], 2)) + "\n"
                            "Reentry #" + str(reentry_state[token_address]["reentry_count"])
                        )

                        asyncio.create_task(snipe_token(
                            token_address=token_address,
                            symbol=symbol,
                            token_type=state.get("token_type", "reentry"),
                            score=state.get("score", 50),
                            entry_price=current_price,
                            entry_mc=0,
                            liquidity_usd=0,
                            smart_money_tier=state.get("smart_money_tier", ""),
                            accumulation_signal="REENTRY",
                            send_alert_func=send_alert_func,
                        ))

                    except Exception as e:
                        print(f"Reentry snipe error {symbol}: {e}")

            for addr in expired:
                reentry_state.pop(addr, None)

            await asyncio.sleep(30)

        except Exception as e:
            print(f"Reentry detector error: {e}")
            import traceback
            traceback.print_exc()
            await asyncio.sleep(30)

# ============================================
# STANDALONE TEST
# ============================================
if __name__ == "__main__":
    print("Reentry detector v1")
    print(f"Recovery threshold: {REENTRY_RECOVERY_PCT*100:.0f}%")
    print(f"Volume multiplier: {REENTRY_VOLUME_MULTIPLIER}x")
    print(f"Monitor window: {MONITOR_WINDOW_MINUTES} minutes")
    print(f"Min delay: {MIN_REENTRY_DELAY_MINUTES} minutes")
    print(f"Max reentries: {MAX_REENTRIES}")
    print("")
    print("Step 1: Copy to ~/solana-scanner/reentry_detector.py")
    print("Step 2: Add to exit_executor.py close_position():")
    print("  from reentry_detector import register_for_reentry")
    print("  register_for_reentry(token_address, symbol, exit_price, ...)")
    print("Step 3: Add to scanner.py asyncio.gather():")
    print("  run_reentry_detector(send_alert),")
