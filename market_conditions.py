# ============================================
# SOLANA SCANNER - MARKET CONDITIONS v2
# Relaxed Thresholds - Prevent Over-Pausing
# ============================================
import requests
import asyncio
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# ============================================
# MARKET STATE DEFINITIONS
# ============================================
MARKET_BULL = "BULL"
MARKET_CAUTION = "CAUTION"
MARKET_BEAR = "BEAR"
MARKET_DANGER = "DANGER"

# ============================================
# THRESHOLDS - RELAXED FROM v1
# ============================================
# DANGER: Raised from -5% to -8% (crypto is volatile)
BTC_DANGER_DROP = -8.0
SOL_DANGER_DROP = -8.0

# BEAR: Raised from -3% to -5%
BTC_BEAR_DROP = -5.0
SOL_BEAR_DROP = -5.0

# BULL: Lowered from +2%/+3% to +1.5%/+2%
BTC_BULL_GAIN = 1.5
SOL_BULL_GAIN = 2.0

# ============================================
# THRESHOLD ADJUSTMENTS - LESS EXTREME
# ============================================
THRESHOLD_ADJUSTMENTS = {
    MARKET_BULL: -5,        # Same - be aggressive
    MARKET_CAUTION: +5,     # Reduced from +10
    MARKET_BEAR: +10,       # Reduced from +20
    MARKET_DANGER: +50,     # Reduced from +999 (never fully pause)
}

# Never completely pause - just make it very hard
# This prevents 0 calls during normal market dips
HARD_PAUSE_THRESHOLD = 100  # Score threshold when DANGER

# ============================================
# GLOBAL MARKET STATE
# ============================================
current_market_state = {
    "state": MARKET_BULL,
    "btc_change_1hr": 0,
    "btc_change_24hr": 0,
    "sol_change_1hr": 0,
    "sol_change_24hr": 0,
    "btc_price": 0,
    "sol_price": 0,
    "dex_volume_24hr": 0,
    "last_updated": None,
    "pause_reason": "",
    "consecutive_danger_checks": 0,
}

# ============================================
# FETCH BTC PRICE AND CHANGE
# ============================================
def get_btc_data() -> dict:
    try:
        # Kraken API - accessible, real 1hr OHLC
        url = "https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=60"
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            result = data.get("result", {})
            key = [k for k in result.keys() if k != "last"][0]
            candles = result[key]
            if len(candles) >= 25:
                curr = candles[-1]
                prev = candles[-2]
                day_ago = candles[-25]
                curr_close = float(curr[4])
                prev_close = float(prev[4])
                day_close = float(day_ago[4])
                change_1hr = ((curr_close - prev_close) / prev_close) * 100
                change_24hr = ((curr_close - day_close) / day_close) * 100
                return {
                    "price": round(curr_close, 2),
                    "change_1hr": round(change_1hr, 2),
                    "change_24hr": round(change_24hr, 2),
                }
        return {}
    except Exception as e:
        print("BTC data error: " + str(e))
        return {}

# ============================================
# FETCH SOL PRICE AND CHANGE
# ============================================
def get_sol_market_data() -> dict:
    try:
        # Kraken API - accessible, real 1hr OHLC
        url = "https://api.kraken.com/0/public/OHLC?pair=SOLUSD&interval=60"
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            data = response.json()
            result = data.get("result", {})
            key = [k for k in result.keys() if k != "last"][0]
            candles = result[key]
            if len(candles) >= 25:
                curr = candles[-1]
                prev = candles[-2]
                day_ago = candles[-25]
                curr_close = float(curr[4])
                prev_close = float(prev[4])
                day_close = float(day_ago[4])
                change_1hr = ((curr_close - prev_close) / prev_close) * 100
                change_24hr = ((curr_close - day_close) / day_close) * 100
                return {
                    "price": round(curr_close, 2),
                    "change_1hr": round(change_1hr, 2),
                    "change_24hr": round(change_24hr, 2),
                }
        return {}
    except Exception as e:
        print("SOL market data error: " + str(e))
        return {}

# ============================================
# DETERMINE MARKET STATE
# ============================================
def determine_market_state(
    btc_1hr: float,
    btc_24hr: float,
    sol_1hr: float,
    sol_24hr: float
) -> tuple:
    
    # DANGER - both must drop 8%+ (was 5%)
    if btc_1hr <= BTC_DANGER_DROP and sol_1hr <= SOL_DANGER_DROP:
        return MARKET_DANGER, "BTC " + str(round(btc_1hr, 2)) + "% SOL " + str(round(sol_1hr, 2)) + "% crash"
    
    # BEAR - both must drop 5%+ (was 3%)
    if btc_1hr <= BTC_BEAR_DROP and sol_1hr <= SOL_BEAR_DROP:
        return MARKET_BEAR, "BTC " + str(round(btc_1hr, 2)) + "% SOL " + str(round(sol_1hr, 2)) + "% both dropping"
    
    # CAUTION - one negative OR 24hr trend
    if btc_1hr <= BTC_BEAR_DROP or sol_1hr <= SOL_BEAR_DROP:
        return MARKET_CAUTION, "One dropping: BTC " + str(round(btc_1hr, 2)) + "% SOL " + str(round(sol_1hr, 2)) + "%"
    
    if btc_24hr < -8 or sol_24hr < -8:
        return MARKET_CAUTION, "24hr trend negative"
    
    # BULL - both positive
    if btc_1hr >= BTC_BULL_GAIN and sol_1hr >= SOL_BULL_GAIN:
        return MARKET_BULL, "BTC +" + str(round(btc_1hr, 2)) + "% SOL +" + str(round(sol_1hr, 2)) + "% both strong"
    
    # Default BULL if no strong negative signals
    return MARKET_BULL, "Normal conditions"

# ============================================
# UPDATE MARKET CONDITIONS
# ============================================
async def update_market_conditions():
    global current_market_state
    
    btc = get_btc_data()
    sol = get_sol_market_data()
    
    if not btc or not sol:
        print("Market data unavailable - keeping current state")
        return current_market_state, current_market_state["state"]
    
    btc_1hr = btc.get("change_1hr", 0)
    btc_24hr = btc.get("change_24hr", 0)
    sol_1hr = sol.get("change_1hr", 0)
    sol_24hr = sol.get("change_24hr", 0)
    
    state, reason = determine_market_state(
        btc_1hr, btc_24hr, sol_1hr, sol_24hr
    )
    
    previous_state = current_market_state["state"]
    
    # Track consecutive danger checks for recovery logic
    if state == MARKET_DANGER:
        current_market_state["consecutive_danger_checks"] += 1
    else:
        current_market_state["consecutive_danger_checks"] = 0
    
    current_market_state = {
        "state": state,
        "btc_change_1hr": btc_1hr,
        "btc_change_24hr": btc_24hr,
        "sol_change_1hr": sol_1hr,
        "sol_change_24hr": sol_24hr,
        "btc_price": btc.get("price", 0),
        "sol_price": sol.get("price", 0),
        "last_updated": datetime.now().isoformat(),
        "pause_reason": reason,
        "consecutive_danger_checks": current_market_state["consecutive_danger_checks"],
    }
    
    print(
        "Market state: " + state +
        " | BTC 1hr: " + str(round(btc_1hr, 2)) + "%" +
        " | SOL 1hr: " + str(round(sol_1hr, 2)) + "%"
    )
    
    return current_market_state, previous_state

# ============================================
# GET THRESHOLD ADJUSTMENT
# ============================================
def get_threshold_adjustment() -> int:
    state = current_market_state.get("state", MARKET_BULL)
    return THRESHOLD_ADJUSTMENTS.get(state, 0)

# ============================================
# IS MARKET SAFE TO TRADE
# ============================================
def is_market_safe() -> tuple:
    """
    v2: Never fully return False unless catastrophic
    Instead, return high threshold that still allows exceptional trades
    """
    state = current_market_state.get("state", MARKET_BULL)
    reason = current_market_state.get("pause_reason", "")
    
    # Only block if truly catastrophic (both -10%+)
    if state == MARKET_DANGER:
        btc_1hr = current_market_state.get("btc_change_1hr", 0)
        sol_1hr = current_market_state.get("sol_change_1hr", 0)
        
        if btc_1hr <= -10 and sol_1hr <= -10:
            return False, "Market crash - both -10%+"
    
    # Allow trading with elevated thresholds
    return True, reason

# ============================================
# GET EFFECTIVE THRESHOLD
# ============================================
def get_effective_threshold(base_threshold: int) -> int:
    """
    Returns the effective threshold after market adjustments
    v2: Caps maximum threshold to prevent 0 calls
    """
    adjustment = get_threshold_adjustment()
    state = current_market_state.get("state", MARKET_BULL)
    
    effective = base_threshold + adjustment
    
    # Cap at 100 during DANGER (was +999 = impossible)
    if state == MARKET_DANGER:
        effective = min(effective, HARD_PAUSE_THRESHOLD)
    
    return effective

# ============================================
# FORMAT MARKET REPORT
# ============================================
def format_market_report() -> str:
    m = current_market_state
    state = m.get("state", "UNKNOWN")
    
    state_labels = {
        MARKET_BULL: "BULL - Trading normally",
        MARKET_CAUTION: "CAUTION - Thresholds +5",
        MARKET_BEAR: "BEAR - Thresholds +10",
        MARKET_DANGER: "DANGER - Thresholds +50 (not paused)",
    }
    
    lines = [
        "--- MARKET CONDITIONS ---",
        " ",
        "State: " + state_labels.get(state, state),
        "Reason: " + m.get("pause_reason", "Normal"),
        " ",
        "BTC: $" + "{:,.0f}".format(m.get("btc_price", 0)),
        "BTC 1hr: " + "{:+.2f}".format(m.get("btc_change_1hr", 0)) + "%",
        "BTC 24hr: " + "{:+.2f}".format(m.get("btc_change_24hr", 0)) + "%",
        " ",
        "SOL: $" + "{:.2f}".format(m.get("sol_price", 0)),
        "SOL 1hr: " + "{:+.2f}".format(m.get("sol_change_1hr", 0)) + "%",
        "SOL 24hr: " + "{:+.2f}".format(m.get("sol_change_24hr", 0)) + "%",
        " ",
        "Threshold adjustment: " + "{:+d}".format(get_threshold_adjustment()),
        "Last updated: " + str(m.get("last_updated", "Never"))[:19],
    ]
    
    return "\n".join(lines)

# ============================================
# MARKET MONITOR LOOP
# ============================================
async def run_market_monitor(send_alert_func):
    print("Market conditions monitor starting...")
    previous_state = MARKET_BULL
    
    while True:
        try:
            result = await update_market_conditions()
            if not result:
                await asyncio.sleep(300)
                continue
            
            market_state, prev = result
            new_state = market_state["state"]
            
            # Alert on state change
            if new_state != previous_state:
                print("Market state changed: " + previous_state + " -> " + new_state)
                report = format_market_report()
                
                # Only alert on DANGER (most critical)
                if new_state == MARKET_DANGER and previous_state != MARKET_DANGER:
                    await send_alert_func(
                        "--- MARKET DANGER ---\n\n" +
                        "Thresholds raised +50 (not paused)\n\n" +
                        report
                    )
                elif new_state == MARKET_BULL and previous_state == MARKET_DANGER:
                    await send_alert_func(
                        "--- MARKET RECOVERING ---\n\n" +
                        "Returning to normal thresholds\n\n" +
                        report
                    )
                
                previous_state = new_state
        
        except Exception as e:
            print("Market monitor error: " + str(e))
        
        # Check every 5 minutes
        await asyncio.sleep(300)

# ============================================
# STANDALONE TEST
# ============================================
if __name__ == "__main__":
    print("Testing market conditions v2...")
    btc = get_btc_data()
    sol = get_sol_market_data()
    
    print("BTC: $" + "{:,.0f}".format(btc.get("price", 0)))
    print("BTC 1hr: " + str(round(btc.get("change_1hr", 0), 2)) + "%")
    print("SOL: $" + "{:.2f}".format(sol.get("price", 0)))
    print("SOL 1hr: " + str(round(sol.get("change_1hr", 0), 2)) + "%")
    
    state, reason = determine_market_state(
        btc.get("change_1hr", 0),
        btc.get("change_24hr", 0),
        sol.get("change_1hr", 0),
        sol.get("change_24hr", 0)
    )
    
    print("\nState: " + state)
    print("Reason: " + reason)
    print("Threshold adjustment: " + str(get_threshold_adjustment()))