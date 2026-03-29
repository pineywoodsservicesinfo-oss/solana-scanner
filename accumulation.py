# ============================================
# SOLANA SCANNER - ACCUMULATION DETECTOR v1
# ============================================

import requests
from datetime import datetime

# Signal thresholds
MIN_BUY_RATIO_ACCUM = 0.65       # 65%+ buys = accumulation
MIN_BUY_RATIO_DIST = 0.45        # Below 45% = distribution
VOLUME_GROWTH_THRESHOLD = 1.2    # 20%+ volume growth = building
PRICE_HIGHER_LOW_PCT = -0.05     # Max 5% pullback = higher low
MC_VOLUME_MIN_RATIO = 0.3        # 24hr vol must be 30%+ of MC
LIQUIDITY_IMPACT_MAX = 5.0       # Max 5% price impact on $1k buy
VELOCITY_STRONG = 20.0           # 20%+ MC growth per hour = strong
VELOCITY_MODERATE = 10.0         # 10%+ = moderate


# ============================================
# FETCH MULTI-TIMEFRAME DATA
# ============================================

def get_token_data(token_address: str) -> dict:
    try:
        url = (
            "https://api.dexscreener.com/latest/dex/tokens/" +
            token_address
        )
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return {}

        pairs = response.json().get("pairs", [])
        if not pairs:
            return {}

        pair = max(
            pairs,
            key=lambda x: float(x.get("liquidity", {}).get("usd", 0))
        )

        buys_1hr = pair.get("txns", {}).get("h1", {}).get("buys", 0)
        sells_1hr = pair.get("txns", {}).get("h1", {}).get("sells", 0)
        buys_6hr = pair.get("txns", {}).get("h6", {}).get("buys", 0)
        sells_6hr = pair.get("txns", {}).get("h6", {}).get("sells", 0)
        buys_24hr = pair.get("txns", {}).get("h24", {}).get("buys", 0)
        sells_24hr = pair.get("txns", {}).get("h24", {}).get("sells", 0)

        total_1hr = buys_1hr + sells_1hr
        total_6hr = buys_6hr + sells_6hr
        total_24hr = buys_24hr + sells_24hr

        vol_1hr = float(pair.get("volume", {}).get("h1", 0) or 0)
        vol_6hr = float(pair.get("volume", {}).get("h6", 0) or 0)
        vol_24hr = float(pair.get("volume", {}).get("h24", 0) or 0)

        price_1hr = float(
            pair.get("priceChange", {}).get("h1", 0) or 0
        )
        price_6hr = float(
            pair.get("priceChange", {}).get("h6", 0) or 0
        )
        price_24hr = float(
            pair.get("priceChange", {}).get("h24", 0) or 0
        )

        market_cap = float(pair.get("marketCap", 0) or 0)
        liquidity_usd = float(
            pair.get("liquidity", {}).get("usd", 0) or 0
        )

        return {
            "market_cap": market_cap,
            "liquidity_usd": liquidity_usd,
            "vol_1hr": vol_1hr,
            "vol_6hr": vol_6hr,
            "vol_24hr": vol_24hr,
            "price_1hr": price_1hr,
            "price_6hr": price_6hr,
            "price_24hr": price_24hr,
            "buy_ratio_1hr": buys_1hr / total_1hr if total_1hr > 0 else 0,
            "buy_ratio_6hr": buys_6hr / total_6hr if total_6hr > 0 else 0,
            "buy_ratio_24hr": (
                buys_24hr / total_24hr if total_24hr > 0 else 0
            ),
            "buys_1hr": buys_1hr,
            "sells_1hr": sells_1hr,
            "total_txns_1hr": total_1hr,
            "total_txns_24hr": total_24hr,
        }

    except Exception as e:
        print("Token data error: " + str(e))
        return {}


# ============================================
# SIGNAL 1 - VOLUME PATTERN
# ============================================

def check_volume_signal(data: dict) -> tuple:
    vol_1hr = data.get("vol_1hr", 0)
    vol_6hr = data.get("vol_6hr", 0)
    vol_24hr = data.get("vol_24hr", 0)

    if vol_6hr <= 0 or vol_24hr <= 0:
        return "NEUTRAL", "Volume data unavailable"

    avg_6hr_hourly = vol_6hr / 6
    avg_24hr_hourly = vol_24hr / 24

    # Volume building = accumulation
    if (vol_1hr >= avg_6hr_hourly * VOLUME_GROWTH_THRESHOLD and
            avg_6hr_hourly >= avg_24hr_hourly * 1.1):
        return "ACCUMULATION", (
            "Volume building: 1hr $" +
            "{:,.0f}".format(vol_1hr) +
            " vs 6hr avg $" +
            "{:,.0f}".format(avg_6hr_hourly)
        )

    # Volume declining after spike = distribution
    if (vol_1hr < avg_6hr_hourly * 0.7 and
            avg_6hr_hourly > avg_24hr_hourly * 1.5):
        return "DISTRIBUTION", (
            "Volume declining after spike: 1hr $" +
            "{:,.0f}".format(vol_1hr) +
            " vs 6hr avg $" +
            "{:,.0f}".format(avg_6hr_hourly)
        )

    return "NEUTRAL", (
        "Volume neutral: 1hr $" + "{:,.0f}".format(vol_1hr)
    )


# ============================================
# SIGNAL 2 - BUY PRESSURE
# ============================================

def check_buy_pressure_signal(data: dict) -> tuple:
    buy_1hr = data.get("buy_ratio_1hr", 0)
    buy_6hr = data.get("buy_ratio_6hr", 0)

    if buy_1hr <= 0:
        return "NEUTRAL", "Buy pressure data unavailable"

    # Strong sustained buying = accumulation
    if buy_1hr >= MIN_BUY_RATIO_ACCUM and buy_6hr >= 0.55:
        return "ACCUMULATION", (
            "Strong sustained buys: 1hr " +
            str(int(buy_1hr * 100)) + "%" +
            " 6hr " + str(int(buy_6hr * 100)) + "%"
        )

    # Selling pressure = distribution
    if buy_1hr < MIN_BUY_RATIO_DIST:
        return "DISTRIBUTION", (
            "Selling pressure: " +
            str(int(buy_1hr * 100)) + "% buys"
        )

    # Buy ratio dropping = distribution starting
    if buy_1hr < buy_6hr * 0.8 and buy_6hr > 0.6:
        return "DISTRIBUTION", (
            "Buy ratio dropping: was " +
            str(int(buy_6hr * 100)) + "% now " +
            str(int(buy_1hr * 100)) + "%"
        )

    return "NEUTRAL", (
        "Buy pressure neutral: " +
        str(int(buy_1hr * 100)) + "% buys"
    )


# ============================================
# SIGNAL 3 - PRICE STRUCTURE
# ============================================

def check_price_structure_signal(data: dict) -> tuple:
    price_1hr = data.get("price_1hr", 0)
    price_6hr = data.get("price_6hr", 0)
    price_24hr = data.get("price_24hr", 0)

    # Higher lows pattern = accumulation
    # Price positive short term recovering from dip
    if price_1hr > 5 and price_6hr > 0 and price_24hr > 0:
        return "ACCUMULATION", (
            "Price structure strong: 1hr +" +
            str(round(price_1hr, 1)) + "%" +
            " 6hr +" + str(round(price_6hr, 1)) + "%" +
            " 24hr +" + str(round(price_24hr, 1)) + "%"
        )

    # Recovering from dip = potential accumulation
    if price_24hr < -15 and price_1hr > 10 and price_6hr > 0:
        return "ACCUMULATION", (
            "Recovery pattern: down " +
            str(round(price_24hr, 1)) + "% 24hr" +
            " now +" + str(round(price_1hr, 1)) + "% 1hr"
        )

    # Lower highs = distribution
    if price_1hr < -5 and price_6hr < 0 and price_24hr > 10:
        return "DISTRIBUTION", (
            "Lower highs pattern: was +" +
            str(round(price_24hr, 1)) + "% 24hr" +
            " now " + str(round(price_1hr, 1)) + "% 1hr"
        )

    # Dumping = distribution
    if price_1hr < -10 and price_6hr < -10:
        return "DISTRIBUTION", (
            "Consistent decline: 1hr " +
            str(round(price_1hr, 1)) + "%" +
            " 6hr " + str(round(price_6hr, 1)) + "%"
        )

    return "NEUTRAL", (
        "Price neutral: 1hr " + str(round(price_1hr, 1)) + "%"
    )


# ============================================
# MC/VOLUME MISMATCH CHECK
# ============================================

def check_mc_volume_mismatch(data: dict) -> tuple:
    market_cap = data.get("market_cap", 0)
    vol_24hr = data.get("vol_24hr", 0)
    vol_1hr = data.get("vol_1hr", 0)

    if market_cap <= 0:
        return False, "No MC data"

    reasons = []

    # 24hr volume must be reasonable relative to MC
    if market_cap > 500000 and vol_24hr < market_cap * 0.3:
        reasons.append(
            "Low 24hr volume vs MC: $" +
            "{:,.0f}".format(vol_24hr) +
            " vs MC $" + "{:,.0f}".format(market_cap)
        )

    if market_cap > 1000000 and vol_24hr < market_cap * 0.5:
        reasons.append(
            "1M+ MC with under 50% volume ratio - suspicious"
        )

    # 1hr volume check
    if market_cap > 0 and vol_1hr < market_cap * 0.01:
        reasons.append(
            "Extremely low 1hr activity: $" +
            "{:,.0f}".format(vol_1hr)
        )

    return len(reasons) > 0, reasons


# ============================================
# LIQUIDITY DEPTH CHECK
# ============================================

def check_liquidity_depth(data: dict) -> tuple:
    liquidity_usd = data.get("liquidity_usd", 0)

    if liquidity_usd <= 0:
        return "UNKNOWN", 0, "No liquidity data"

    # Simulate $1k buy price impact
    # Simple AMM approximation: impact = trade_size / liquidity
    trade_size = 1000
    impact_pct = (trade_size / liquidity_usd) * 100

    if impact_pct > LIQUIDITY_IMPACT_MAX:
        return "THIN", round(impact_pct, 2), (
            "$1k buy = " + str(round(impact_pct, 1)) +
            "% price impact - too thin"
        )
    elif impact_pct > 2:
        return "MODERATE", round(impact_pct, 2), (
            "$1k buy = " + str(round(impact_pct, 1)) +
            "% price impact - risky"
        )
    else:
        return "DEEP", round(impact_pct, 2), (
            "$1k buy = " + str(round(impact_pct, 1)) +
            "% price impact - healthy"
        )


# ============================================
# VELOCITY SCORING
# ============================================

def check_velocity(data: dict) -> tuple:
    market_cap = data.get("market_cap", 0)
    price_1hr = data.get("price_1hr", 0)

    if market_cap <= 0 or price_1hr == 0:
        return "UNKNOWN", 0, "Cannot calculate velocity"

    # Estimate MC 1hr ago
    mc_1hr_ago = market_cap / (1 + price_1hr / 100)
    if mc_1hr_ago <= 0:
        return "UNKNOWN", 0, "Invalid MC history"

    velocity = (market_cap - mc_1hr_ago) / mc_1hr_ago * 100

    if velocity >= VELOCITY_STRONG:
        return "STRONG", round(velocity, 1), (
            "Strong velocity: +" +
            str(round(velocity, 1)) + "% MC/hr"
        )
    elif velocity >= VELOCITY_MODERATE:
        return "MODERATE", round(velocity, 1), (
            "Moderate velocity: +" +
            str(round(velocity, 1)) + "% MC/hr"
        )
    elif velocity > 0:
        return "WEAK", round(velocity, 1), (
            "Weak velocity: +" +
            str(round(velocity, 1)) + "% MC/hr"
        )
    else:
        return "NEGATIVE", round(velocity, 1), (
            "Negative velocity: " +
            str(round(velocity, 1)) + "% MC/hr"
        )


# ============================================
# MAIN ACCUMULATION CHECK
# ============================================

def check_accumulation_distribution(
    token_address: str,
    token_data: dict = None
) -> dict:
    try:
        # Fetch data if not provided
        if not token_data:
            data = get_token_data(token_address)
        else:
            data = {
                "market_cap": token_data.get("market_cap", 0),
                "liquidity_usd": token_data.get("liquidity_usd", 0),
                "vol_1hr": token_data.get("volume_1hr", 0),
                "vol_6hr": token_data.get("volume_6hr", 0),
                "vol_24hr": token_data.get("volume_24hr", 0),
                "price_1hr": token_data.get("price_change_1hr", 0),
                "price_6hr": token_data.get("price_change_6hr", 0),
                "price_24hr": token_data.get("price_change_24hr", 0),
                "buy_ratio_1hr": token_data.get("buy_sell_ratio", 0),
                "buy_ratio_6hr": token_data.get("buy_sell_ratio", 0),
                "buys_1hr": token_data.get("buys_1hr", 0),
                "sells_1hr": token_data.get("sells_1hr", 0),
                "total_txns_1hr": (
                    token_data.get("buys_1hr", 0) +
                    token_data.get("sells_1hr", 0)
                ),
                "total_txns_24hr": 0,
            }

        if not data:
            return {
                "signal": "UNKNOWN",
                "confirmed": False,
                "signals_met": 0,
                "details": ["Could not fetch token data"],
                "score_adjustment": 0,
                "mc_volume_mismatch": False,
                "liquidity_depth": "UNKNOWN",
                "velocity": "UNKNOWN",
            }
        # Tighter rules for low MC tokens - most rugs are under 100k
        market_cap = data.get("market_cap", 0)
        buy_ratio_1hr = data.get("buy_ratio_1hr", 0)

        if market_cap < 100000:
            # Under 100k requires buy ratio 50%+ as hard requirement
            if buy_ratio_1hr < 0.50:
                return {
                    "signal": "DISTRIBUTION",
                    "confirmed": True,
                    "signals_met": 0,
                    "details": [
                        "LOW MC RUG FILTER: Buy ratio " +
                        str(int(buy_ratio_1hr * 100)) +
                        "% below 50% required for sub-100k tokens"
                    ],
                    "score_adjustment": -25,
                    "mc_volume_mismatch": False,
                    "mismatch_reasons": [],
                    "liquidity_depth": "UNKNOWN",
                    "liquidity_impact": 0,
                    "velocity": "UNKNOWN",
                    "velocity_value": 0,
                    "vol_signal": "DISTRIBUTION",
                    "buy_signal": "DISTRIBUTION",
                    "price_signal": "NEUTRAL",
                }

        # Run three signals
        vol_signal, vol_detail = check_volume_signal(data)
        buy_signal, buy_detail = check_buy_pressure_signal(data)
        price_signal, price_detail = check_price_structure_signal(data)

        signals = [vol_signal, buy_signal, price_signal]
        details = [
            "Vol: " + vol_detail,
            "Buy: " + buy_detail,
            "Price: " + price_detail,
        ]

        # Count accumulation and distribution signals
        accum_count = signals.count("ACCUMULATION")
        dist_count = signals.count("DISTRIBUTION")

        # 2 of 3 required to confirm
        if accum_count >= 2:
            signal = "ACCUMULATION"
            confirmed = True
            score_adjustment = 15
        elif dist_count >= 2:
            signal = "DISTRIBUTION"
            confirmed = True
            score_adjustment = -20
        else:
            signal = "NEUTRAL"
            confirmed = False
            score_adjustment = 0

        details.append(
            "Result: " + str(accum_count) + " accum " +
            str(dist_count) + " dist signals"
        )

        # MC/Volume mismatch
        is_mismatch, mismatch_reasons = check_mc_volume_mismatch(data)
        if is_mismatch:
            details.extend(mismatch_reasons)
            score_adjustment -= 10

        # Liquidity depth
        liq_status, liq_impact, liq_detail = check_liquidity_depth(data)
        details.append("Liquidity: " + liq_detail)
        if liq_status == "THIN":
            score_adjustment -= 10
        elif liq_status == "DEEP":
            score_adjustment += 5

        # Velocity
        vel_status, vel_value, vel_detail = check_velocity(data)
        details.append("Velocity: " + vel_detail)
        if vel_status == "STRONG":
            score_adjustment += 10
        elif vel_status == "MODERATE":
            score_adjustment += 5
        elif vel_status == "NEGATIVE":
            score_adjustment -= 10

        return {
            "signal": signal,
            "confirmed": confirmed,
            "signals_met": accum_count,
            "details": details,
            "score_adjustment": score_adjustment,
            "mc_volume_mismatch": is_mismatch,
            "mismatch_reasons": mismatch_reasons if is_mismatch else [],
            "liquidity_depth": liq_status,
            "liquidity_impact": liq_impact,
            "velocity": vel_status,
            "velocity_value": vel_value,
            "vol_signal": vol_signal,
            "buy_signal": buy_signal,
            "price_signal": price_signal,
        }

    except Exception as e:
        print("Accumulation check error: " + str(e))
        return {
            "signal": "UNKNOWN",
            "confirmed": False,
            "signals_met": 0,
            "details": ["Error: " + str(e)],
            "score_adjustment": 0,
            "mc_volume_mismatch": False,
            "liquidity_depth": "UNKNOWN",
            "velocity": "UNKNOWN",
        }


# ============================================
# STANDALONE TEST
# ============================================

if __name__ == "__main__":
    test = "9S8edqWxoWz5LYLnxWUmWBJnePg35WfdYQp7HQkUpump"
    print("Testing accumulation detector...")
    result = check_accumulation_distribution(test)
    print("Signal: " + result["signal"])
    print("Confirmed: " + str(result["confirmed"]))
    print("Score adjustment: " + str(result["score_adjustment"]))
    print("MC/Volume mismatch: " + str(result["mc_volume_mismatch"]))
    print("Liquidity: " + result["liquidity_depth"])
    print("Velocity: " + result["velocity"])
    print("")
    print("Details:")
    for d in result["details"]:
        print("  " + d)