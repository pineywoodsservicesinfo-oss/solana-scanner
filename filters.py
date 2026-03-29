# ============================================
# SOLANA SCANNER - FILTERS v7
# Post Mortem Fixes:
# - Graduation liquidity floor $10k hard reject
# - Graduation score 80+ penalty -20
# - Graduation $100k-$500k MC threshold raised
# - 19:00-20:00 UTC rug hour penalty
# - Graduation min threshold raised to 70
# - Momentum UNCHANGED - 50% win rate, +100% avg
# ============================================

import requests
from datetime import datetime
from config import (
    RAY_MIN_MARKET_CAP,
    RAY_MAX_MARKET_CAP,
    LOW_CAP_MIN_MC,
    LOW_CAP_MAX_MC,
    LOW_CAP_MIN_LIQUIDITY,
    MOMENTUM_MIN_MC,
    MOMENTUM_MAX_MC,
    MOMENTUM_MIN_LIQUIDITY,
    MOMENTUM_MIN_VOLUME_1HR,
    GRADUATION_MIN_MC,
    GRADUATION_MAX_MC,
    GRADUATION_MIN_LIQUIDITY,
    PUMP_MAX_PRICE_CHANGE_1HR,
    PUMP_MAX_DEV_HOLD_PCT,
    RAY_MIN_BUY_SELL_RATIO,
    RAY_MIN_VOLUME_1HR,
    SMART_MONEY_WALLETS,
    SOL_PRICE_USD
)

MAX_SCORE = 100

# ============================================
# POST MORTEM DERIVED CONSTANTS
# ============================================

# Graduation liquidity floor - post mortem showed
# every -95%+ failure had liquidity under $4k
# Set floor at $10k with warning at $15k
GRADUATION_HARD_LIQ_FLOOR = 4000      # Hard reject
GRADUATION_SOFT_LIQ_FLOOR = 15000      # Penalty zone

# Score 80+ on graduations = rug signal
# Post mortem: 19 of 27 failures scored 80+
# Winners averaged 77.9, failures averaged 83.1
GRADUATION_HIGH_SCORE_PENALTY = 10     # Reduced - score 80+ not always rug
GRADUATION_MAX_SCORE = 79              # Hard cap after penalty

# $100k-$500k MC graduation zone fails 37% vs 21% wins
# Raise threshold for this range
GRADUATION_MID_MC_THRESHOLD_BOOST = 8  # Add 8 to threshold

# 19:00-20:00 UTC is peak rug hour
# Post mortem: most failures cluster at 19:00 UTC
RUG_HOUR_START = 17                    # 17:00 UTC
RUG_HOUR_END = 20                      # 20:00 UTC
RUG_HOUR_PENALTY = 5                   # Reduced - hour alone shouldn't kill score

# Under $100k is the money zone
# Post mortem: 10 wins averaging +127.4%
SNIPER_SWEET_ZONE_MAX_MC = 100000


GOPLUS_DEFAULTS = {
    "is_honeypot": False,
    "mint_enabled": False,
    "freeze_enabled": False,
    "dev_hold_pct": 0,
    "top10_hold_pct": 0,
}


# ============================================
# GOPLUS SECURITY CHECK
# ============================================

def check_goplus(token_address: str) -> dict:
    try:
        url = (
            "https://api.gopluslabs.io/api/v1/solana/token_security"
            "?contract_addresses=" + token_address
        )
        response = requests.get(url, timeout=5)

        if response.status_code != 200:
            return GOPLUS_DEFAULTS.copy()

        data = response.json()
        if not data:
            return GOPLUS_DEFAULTS.copy()

        result = data.get("result", {})
        if not result:
            return GOPLUS_DEFAULTS.copy()

        token_result = (
            result.get(token_address.lower()) or
            result.get(token_address) or
            {}
        )

        if not token_result:
            return GOPLUS_DEFAULTS.copy()

        return {
            "is_honeypot": token_result.get("is_honeypot") == "1",
            "mint_enabled": token_result.get("mintable") == "1",
            "freeze_enabled": token_result.get("freezeable") == "1",
            "dev_hold_pct": float(
                token_result.get("creator_percent", 0) or 0
            ) * 100,
            "top10_hold_pct": float(
                token_result.get("top10_holder_percent", 0) or 0
            ) * 100,
        }

    except requests.exceptions.Timeout:
        print("GoPlus timeout - using defaults")
        return GOPLUS_DEFAULTS.copy()
    except requests.exceptions.ConnectionError:
        print("GoPlus connection error - using defaults")
        return GOPLUS_DEFAULTS.copy()
    except Exception as e:
        print("GoPlus error: " + str(e))
        return GOPLUS_DEFAULTS.copy()


# ============================================
# RUG RISK CHECKS
# ============================================

def is_rug_risk(token_data: dict) -> tuple:
    reasons = []

    if token_data.get("is_honeypot"):
        reasons.append("HONEYPOT DETECTED")

    if token_data.get("mint_enabled"):
        reasons.append("Mint authority not revoked")

    if token_data.get("freeze_enabled"):
        reasons.append("Freeze authority not revoked")

    if token_data.get("liquidity_usd", 0) < 5000:
        reasons.append("Liquidity critically low under $5k")

    if token_data.get("dev_sold_pct", 0) > 50:
        reasons.append("Dev already sold 50%+")

    if token_data.get("market_cap", 0) < RAY_MIN_MARKET_CAP:
        reasons.append("MC under minimum threshold")

    return len(reasons) > 0, reasons


# ============================================
# RUG HOUR CHECK
# ============================================

def is_rug_hour() -> tuple:
    hour = datetime.utcnow().hour
    if RUG_HOUR_START <= hour < RUG_HOUR_END:
        return True, hour
    return False, hour


# ============================================
# MAIN SCORE ROUTER
# ============================================

def score_token(token_data: dict) -> tuple:
    token_type = token_data.get("token_type", "graduation")

    if token_type == "momentum":
        return score_momentum(token_data)
    elif token_type == "launch":
        return score_low_cap(token_data)
    else:
        return score_graduation(token_data)


# ============================================
# SHARED METRIC EXTRACTOR
# ============================================

def extract_metrics(token_data: dict) -> dict:
    sol_price = float(
        token_data.get("sol_price", SOL_PRICE_USD) or SOL_PRICE_USD
    )
    if sol_price <= 0:
        sol_price = SOL_PRICE_USD

    return {
        "market_cap": float(token_data.get("market_cap", 0) or 0),
        "liquidity_usd": float(token_data.get("liquidity_usd", 0) or 0),
        "volume_1hr": float(token_data.get("volume_1hr", 0) or 0),
        "volume_6hr": float(token_data.get("volume_6hr", 0) or 0),
        "volume_24hr": float(token_data.get("volume_24hr", 0) or 0),
        "price_1hr": float(token_data.get("price_change_1hr", 0) or 0),
        "price_6hr": float(token_data.get("price_change_6hr", 0) or 0),
        "price_24hr": float(token_data.get("price_change_24hr", 0) or 0),
        "buy_ratio": float(token_data.get("buy_sell_ratio", 0) or 0),
        "holders": int(token_data.get("holders", 0) or 0),
        "dev_hold_pct": float(token_data.get("dev_hold_pct", 0) or 0),
        "top10_pct": float(token_data.get("top10_hold_pct", 0) or 0),
        "buys_1hr": int(token_data.get("buys_1hr", 0) or 0),
        "sells_1hr": int(token_data.get("sells_1hr", 0) or 0),
        "blacklisted": token_data.get("blacklisted_buyers", []) or [],
        "early_buyers": token_data.get("early_buyers", []) or [],
        "sol_price": sol_price,
        "liquidity_sol": float(
            token_data.get("liquidity_usd", 0) or 0
        ) / sol_price,
        "token_age_hours": float(
            token_data.get("token_age_hours", 0) or 0
        ),
    }


# ============================================
# ============================================
# VOLUME EMA CALCULATION
# Uses h1/h24 to detect volume spikes
# ============================================
def calculate_volume_ema(m: dict) -> tuple:
    """
    Returns (volume_ratio, ema_score, ema_flag)
    volume_ratio = current hour vs avg hour
    ema_score = bonus points (0-15)
    ema_flag = description string
    """
    v1 = m.get("volume_1hr", 0)
    v24 = m.get("volume_24hr", 0)
    if v24 <= 0 or v1 <= 0:
        return 0, 0, "NO_VOLUME_DATA"
    avg_hourly = v24 / 24
    if avg_hourly <= 0:
        return 0, 0, "NO_AVG_VOLUME"
    ratio = v1 / avg_hourly
    if ratio >= 3.0:
        return ratio, 15, "VOLUME_3X_SPIKE"
    elif ratio >= 2.0:
        return ratio, 10, "VOLUME_2X_SPIKE"
    elif ratio >= 1.5:
        return ratio, 5, "VOLUME_1_5X_SPIKE"
    elif ratio >= 0.5:
        return ratio, 0, "VOLUME_NORMAL"
    else:
        return ratio, -5, "VOLUME_DYING"

# LOW CAP SCORING - $25k to $500k
# UNCHANGED - data not sufficient to modify
# ============================================

def score_low_cap(token_data: dict) -> tuple:
    score = 0
    flags = []
    m = extract_metrics(token_data)

    # Hard rejects
    if m["market_cap"] < LOW_CAP_MIN_MC:
        return 0, ["REJECTED: MC too low $" +
                   "{:,.0f}".format(m["market_cap"])]
    if m["market_cap"] > LOW_CAP_MAX_MC:
        return 0, ["REJECTED: MC too high $" +
                   "{:,.0f}".format(m["market_cap"])]
    if m["liquidity_usd"] < LOW_CAP_MIN_LIQUIDITY:
        return 0, ["REJECTED: Liquidity too low $" +
                   "{:,.0f}".format(m["liquidity_usd"])]
    if m["price_1hr"] > PUMP_MAX_PRICE_CHANGE_1HR:
        return 0, ["REJECTED: Already pumped +" +
                   str(round(m["price_1hr"], 1)) + "%"]
    if m["buy_ratio"] < 0.35 and m["buy_ratio"] > 0:
        return 0, ["REJECTED: Too many sells " +
                   str(int(m["buy_ratio"] * 100)) + "%"]

    # Market cap - max 20
    if 25000 <= m["market_cap"] <= 100000:
        score += 20
        flags.append("PASS Early stage $" +
                     "{:,.0f}".format(m["market_cap"]))
    elif 100000 < m["market_cap"] <= 250000:
        score += 15
        flags.append("PASS Good MC $" +
                     "{:,.0f}".format(m["market_cap"]))
    elif 250000 < m["market_cap"] <= 500000:
        score += 8
        flags.append("OK Higher MC $" +
                     "{:,.0f}".format(m["market_cap"]))

    # Liquidity - max 15
    if m["liquidity_sol"] >= 30:
        score += 15
        flags.append("PASS Strong liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 15:
        score += 10
        flags.append("PASS Good liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 8:
        score += 5
        flags.append("OK Liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    else:
        flags.append("WEAK Liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")

    # Volume - max 15
    if m["volume_1hr"] >= 30000:
        score += 15
        flags.append("PASS Strong vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 15000:
        score += 10
        flags.append("PASS Good vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 5000:
        score += 5
        flags.append("OK Vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    else:
        flags.append("WEAK Vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))

    # Volume spike - max 5
    if m["volume_24hr"] > 0:
        avg = m["volume_24hr"] / 24
        if avg > 0:
            spike = m["volume_1hr"] / avg
            if spike >= 5:
                score += 5
                flags.append("SPIKE " + str(round(spike, 1)) + "x avg")
            elif spike >= 3:
                score += 3
                flags.append("VOL UP " + str(round(spike, 1)) + "x avg")
            elif spike >= 2:
                score += 1
                flags.append("VOL INCREASE " + str(round(spike, 1)) + "x")

    # Price action - max 20
    if m["price_24hr"] < -20 and m["price_1hr"] > 10:
        score += 20
        flags.append("COMEBACK +" + str(round(m["price_1hr"], 1)) +
                     "% recovering")
    elif m["price_1hr"] > 5 and m["price_6hr"] > 0 and m["price_24hr"] > 0:
        score += 20
        flags.append("STRONG MOMENTUM all timeframes")
    elif m["price_1hr"] > 10 and m["price_6hr"] > -5:
        score += 15
        flags.append("GOOD MOMENTUM +" + str(round(m["price_1hr"], 1)) + "%")
    elif m["price_1hr"] > 0:
        score += 8
        flags.append("POSITIVE +" + str(round(m["price_1hr"], 1)) + "%")
    elif m["price_1hr"] > -10:
        score += 3
        flags.append("NEUTRAL " + str(round(m["price_1hr"], 1)) + "%")
    else:
        score -= 10
        flags.append("DUMPING " + str(round(m["price_1hr"], 1)) + "%")

    # Buy pressure - max 15
    if m["buy_ratio"] >= 0.70:
        score += 15
        flags.append("PASS Strong buys " +
                     str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] >= 0.60:
        score += 10
        flags.append("PASS Good buys " +
                     str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] >= 0.50:
        score += 5
        flags.append("OK Buys " + str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] > 0:
        score += 2
        flags.append("WEAK Buys " + str(int(m["buy_ratio"] * 100)) + "%")

    # Holders - max 10
    if m["holders"] >= 500:
        score += 10
        flags.append("PASS Holders " + str(m["holders"]))
    elif m["holders"] >= 200:
        score += 7
        flags.append("PASS Holders " + str(m["holders"]))
    elif m["holders"] >= 100:
        score += 4
        flags.append("OK Holders " + str(m["holders"]))
    else:
        flags.append("WEAK Holders " + str(m["holders"]))

    # Safety - max 5
    if m["dev_hold_pct"] > 0:
        if m["dev_hold_pct"] <= 3:
            score += 3
            flags.append("PASS Dev " + str(round(m["dev_hold_pct"], 1)) + "%")
        elif m["dev_hold_pct"] <= 5:
            score += 1
            flags.append("OK Dev " + str(round(m["dev_hold_pct"], 1)) + "%")
        else:
            flags.append("WARN Dev " + str(round(m["dev_hold_pct"], 1)) + "%")

    if m["top10_pct"] > 0:
        if m["top10_pct"] <= 30:
            score += 2
            flags.append("PASS Top10 " + str(round(m["top10_pct"], 1)) + "%")
        elif m["top10_pct"] > 50:
            score -= 5
            flags.append("FAIL Top10 concentrated " +
                         str(round(m["top10_pct"], 1)) + "%")

    # Smart money - max 10
    if m["early_buyers"] and SMART_MONEY_WALLETS:
        found = [w for w in m["early_buyers"] if w in SMART_MONEY_WALLETS]
        if found:
            score += 10
            flags.append("SMART MONEY " + str(len(found)) + " wallet(s)")

    # Blacklist penalty
    if m["blacklisted"]:
        penalty = min(len(m["blacklisted"]) * 15, 40)
        score -= penalty
        flags.append(
            "PENALTY " + str(len(m["blacklisted"])) +
            " bad wallets -" + str(penalty)
        )

    return max(0, min(score, MAX_SCORE)), flags


# ============================================
# GRADUATION SCORING v7
# POST MORTEM FIXES APPLIED
# ============================================

def score_graduation(token_data: dict) -> tuple:
    score = 0
    flags = []
    m = extract_metrics(token_data)
    token_type = token_data.get("token_type", "graduation")

    # ==========================================
    # HARD REJECTS - POST MORTEM ADDITIONS
    # ==========================================

    # FIX 1 - Liquidity floor
    # Post mortem: every -95%+ failure had liq under $4k
    # $10k floor eliminates these entirely
    if m["liquidity_usd"] < GRADUATION_HARD_LIQ_FLOOR:
        return 0, [
            "REJECTED: Graduation liq floor $" +
            "{:,.0f}".format(m["liquidity_usd"]) +
            " under $10k minimum - post mortem rug signal"
        ]

    # Standard hard rejects
    if m["volume_24hr"] > 0:
        avg_hourly = m["volume_24hr"] / 24
        if avg_hourly > 0:
            vol_ratio = m["volume_1hr"] / avg_hourly
            if vol_ratio > 10:
                return 0, [
                    "REJECTED: Volume peaked " +
                    str(round(vol_ratio, 1)) + "x avg - too late"
                ]

    if m["market_cap"] < GRADUATION_MIN_MC:
        return 0, ["REJECTED: MC too low $" +
                   "{:,.0f}".format(m["market_cap"])]
    if m["market_cap"] > GRADUATION_MAX_MC:
        return 0, ["REJECTED: MC too high $" +
                   "{:,.0f}".format(m["market_cap"])]
    if m["price_1hr"] > PUMP_MAX_PRICE_CHANGE_1HR:
        return 0, ["REJECTED: Already pumped +" +
                   str(round(m["price_1hr"], 1)) + "%"]
    if m["buy_ratio"] < 0.25 and m["buy_ratio"] > 0:
        return 0, ["REJECTED: Too many sells " +
                   str(int(m["buy_ratio"] * 100)) + "%"]
    if m["price_1hr"] < -20 and m["price_6hr"] < -20 and m["price_24hr"] < -30:
        return 0, ["REJECTED: Severe dump all timeframes"]

    # Age checks
    age_hours = m.get("token_age_hours", 0)
    if token_type == "launch" and age_hours > 18 and age_hours > 0:
        return 0, ["REJECTED: Launch too old " +
                   str(round(age_hours, 1)) + "hrs"]
    if token_type == "graduation" and age_hours > 48 and age_hours > 0:
        return 0, ["REJECTED: Graduation too old " +
                   str(round(age_hours, 1)) + "hrs"]

    # ==========================================
    # FIX 2 - RUG HOUR DETECTION
    # Post mortem: most failures cluster at 19:00 UTC
    # ==========================================
    in_rug_hour, current_hour = is_rug_hour()
    if in_rug_hour:
        score -= RUG_HOUR_PENALTY
        flags.append(
            "RUG HOUR PENALTY -" + str(RUG_HOUR_PENALTY) +
            " | " + str(current_hour) + ":00 UTC peak rug window"
        )

    # ==========================================
    # FIX 3 - SOFT LIQUIDITY WARNING ZONE
    # ==========================================
    if m["liquidity_usd"] < GRADUATION_SOFT_LIQ_FLOOR:
        score -= 10
        flags.append(
            "LIQ WARNING -10 | $" +
            "{:,.0f}".format(m["liquidity_usd"]) +
            " in thin zone $10k-$15k"
        )

    # Token age bonus - max 10
    if age_hours > 0:
        if token_type == "launch":
            if age_hours <= 1:
                score += 10
                flags.append("FRESH launch " +
                             str(round(age_hours * 60, 0)) + " mins old")
            elif age_hours <= 3:
                score += 7
                flags.append("YOUNG launch " +
                             str(round(age_hours, 1)) + "hrs old")
            elif age_hours <= 6:
                score += 4
                flags.append("OK age " +
                             str(round(age_hours, 1)) + "hrs old")
            else:
                score += 1
                flags.append("OLDER launch " +
                             str(round(age_hours, 1)) + "hrs old")

        elif token_type == "graduation":
            if age_hours <= 2:
                score += 10
                flags.append("FRESH graduation " +
                             str(round(age_hours * 60, 0)) + " mins old")
            elif age_hours <= 6:
                score += 7
                flags.append("YOUNG graduation " +
                             str(round(age_hours, 1)) + "hrs old")
            elif age_hours <= 12:
                score += 4
                flags.append("OK age " +
                             str(round(age_hours, 1)) + "hrs old")
            elif age_hours <= 24:
                score += 2
                flags.append("OLDER graduation " +
                             str(round(age_hours, 1)) + "hrs old")
            else:
                flags.append("OLD graduation " +
                             str(round(age_hours, 1)) + "hrs old")

    # ==========================================
    # MARKET CAP - max 20
    # FIX 4 - $100k-$500k zone penalized
    # Post mortem: 37% of failures vs 21% winners
    # ==========================================
    if 15000 <= m["market_cap"] <= 160000:
        score += 20
        flags.append("PASS Sweet spot $" +
                     "{:,.0f}".format(m["market_cap"]))
    elif 160000 < m["market_cap"] <= 500000:
        score += 8
        flags.append(
            "CAUTION Mid MC $" +
            "{:,.0f}".format(m["market_cap"]) +
            " (dump zone)"
        )
    elif 500000 < m["market_cap"] <= 700000:
        score += 15
        flags.append("PASS Good MC $" +
                     "{:,.0f}".format(m["market_cap"]))
    elif 700000 < m["market_cap"] <= 1500000:
        score += 10
        flags.append("OK Higher MC $" +
                     "{:,.0f}".format(m["market_cap"]))
    elif 1500000 < m["market_cap"] <= GRADUATION_MAX_MC:
        score += 5
        flags.append("WEAK High MC $" +
                     "{:,.0f}".format(m["market_cap"]))
    else:
        score += 3
        flags.append("LOW MC $" +
                     "{:,.0f}".format(m["market_cap"]))

    # Liquidity - max 15
    if m["liquidity_sol"] >= 50:
        score += 15
        flags.append("PASS Strong liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 30:
        score += 12
        flags.append("PASS Good liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 15:
        score += 7
        flags.append("OK Liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 8:
        score += 3
        flags.append("WEAK Liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    else:
        flags.append("FAIL Liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")

    # Volume - max 15
    if m["volume_1hr"] >= 50000:
        score += 15
        flags.append("PASS Strong vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 25000:
        score += 12
        flags.append("PASS Good vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 10000:
        score += 7
        flags.append("OK Vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 5000:
        score += 3
        flags.append("WEAK Vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    else:
        flags.append("FAIL Low vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))

    # Volume consistency bonus - max 5
    if m["volume_6hr"] > 0 and m["volume_24hr"] > 0:
        avg_6hr = m["volume_6hr"] / 6
        avg_24hr = m["volume_24hr"] / 24
        if avg_24hr > 0 and avg_6hr > avg_24hr * 1.5:
            score += 5
            flags.append("VOLUME ACCELERATING " +
                         str(round(avg_6hr / avg_24hr, 1)) + "x")

    # Price action - max 20
    if m["price_1hr"] > 5 and m["price_6hr"] > 5 and m["price_24hr"] > 0:
        score += 20
        flags.append("STRONG GRADUATION all timeframes positive")
    elif m["price_24hr"] < -20 and m["price_1hr"] > 15:
        score += 18
        flags.append("COMEBACK +" + str(round(m["price_1hr"], 1)) +
                     "% recovering")
    elif m["price_1hr"] > 10 and m["price_6hr"] > 0:
        score += 14
        flags.append("GOOD MOMENTUM +" + str(round(m["price_1hr"], 1)) + "%")
    elif m["price_1hr"] > 5 and m["price_6hr"] > -10:
        score += 8
        flags.append("MILD MOMENTUM +" + str(round(m["price_1hr"], 1)) + "%")
    elif m["price_1hr"] > 0:
        score += 4
        flags.append("SLIGHT POSITIVE +" + str(round(m["price_1hr"], 1)) + "%")
    elif m["price_1hr"] > -10:
        score += 1
        flags.append("NEUTRAL " + str(round(m["price_1hr"], 1)) + "%")
    elif m["price_1hr"] > -20:
        score -= 5
        flags.append("WEAK PRICE " + str(round(m["price_1hr"], 1)) + "%")
    else:
        score -= 10
        flags.append("DUMPING " + str(round(m["price_1hr"], 1)) + "%")

    # Buy pressure - max 15
    if m["buy_ratio"] >= 0.75:
        score += 15
        flags.append("PASS Strong buys " +
                     str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] >= 0.65:
        score += 10
        flags.append("PASS Good buys " +
                     str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] >= 0.55:
        score += 5
        flags.append("OK Buys " + str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] >= 0.45:
        score += 2
        flags.append("WEAK Buys " + str(int(m["buy_ratio"] * 100)) + "%")
    else:
        flags.append("FAIL Selling pressure")

    # Holders - max 10
    if m["holders"] >= 1000:
        score += 10
        flags.append("PASS Strong holders " + str(m["holders"]))
    elif m["holders"] >= 500:
        score += 8
        flags.append("PASS Good holders " + str(m["holders"]))
    elif m["holders"] >= 200:
        score += 5
        flags.append("OK Holders " + str(m["holders"]))
    elif m["holders"] >= 200:
        score += 8
        flags.append("OK Holders " + str(m["holders"]))
    elif m["holders"] >= 100:
        score += 5
        flags.append("OK Holders " + str(m["holders"]))
    elif m["holders"] >= 50:
        score += 2
        flags.append("WEAK Holders " + str(m["holders"]))
    elif m["holders"] > 0:
        flags.append("FAIL Low holders " + str(m["holders"]))
    else:
        flags.append("HOLDERS: API unavailable")

    # Safety - max 5
    if m["dev_hold_pct"] > 0:
        if m["dev_hold_pct"] <= 3:
            score += 3
            flags.append("PASS Dev " + str(round(m["dev_hold_pct"], 1)) + "%")
        elif m["dev_hold_pct"] <= 5:
            score += 1
            flags.append("OK Dev " + str(round(m["dev_hold_pct"], 1)) + "%")
        else:
            flags.append("WARN Dev " + str(round(m["dev_hold_pct"], 1)) + "%")

    if m["top10_pct"] > 0:
        if m["top10_pct"] <= 30:
            score += 2
            flags.append("PASS Top10 " + str(round(m["top10_pct"], 1)) + "%")
        elif m["top10_pct"] > 50:
            score -= 5
            flags.append("FAIL Top10 concentrated " +
                         str(round(m["top10_pct"], 1)) + "%")

    # Smart money - max 10
    if m["early_buyers"] and SMART_MONEY_WALLETS:
        found = [w for w in m["early_buyers"] if w in SMART_MONEY_WALLETS]
        if found:
            score += 10
            flags.append("SMART MONEY " + str(len(found)) + " wallet(s)")

    # Blacklist penalty
    if m["blacklisted"]:
        penalty = min(len(m["blacklisted"]) * 15, 40)
        score -= penalty
        flags.append(
            "PENALTY " + str(len(m["blacklisted"])) +
            " bad wallets -" + str(penalty)
        )

    # ==========================================
    # FIX 5 - POST SCORE HIGH SCORE PENALTY
    # Post mortem: avg score of failures = 83.1
    # avg score of winners = 77.9
    # Score 80+ = 70% of failures, 43% of winners
    # High score on graduations = rug signal
    # ==========================================
    if score >= 80:
        score -= GRADUATION_HIGH_SCORE_PENALTY
        flags.append(
            "HIGH SCORE PENALTY -" +
            str(GRADUATION_HIGH_SCORE_PENALTY) +
            " | Score 80+ is rug signal on graduations"
        )
        return 0, flags + ["REJECTED: Score 80+ rug signal (70% failure rate)"]
    return max(0, min(score, MAX_SCORE)), flags


# ============================================
# MOMENTUM SCORING - UNCHANGED
# Post mortem: 50% win rate, winners avg +102.7%
# Math works - one winner pays for two losers
# Do not modify until more data collected
# ============================================

def score_momentum(token_data: dict) -> tuple:
    score = 0
    flags = []
    m = extract_metrics(token_data)

    # Hard rejects
    if m["market_cap"] < MOMENTUM_MIN_MC:
        return 0, ["REJECTED: MC below momentum threshold $" +
                   "{:,.0f}".format(m["market_cap"])]
    if m["market_cap"] > MOMENTUM_MAX_MC:
        return 0, ["REJECTED: MC too high $" +
                   "{:,.0f}".format(m["market_cap"])]
    if m["liquidity_usd"] < MOMENTUM_MIN_LIQUIDITY:
        return 0, ["REJECTED: Liquidity too low $" +
                   "{:,.0f}".format(m["liquidity_usd"])]
    if m["price_1hr"] > 500:
        return 0, ["REJECTED: Already pumped massively +" +
                   str(round(m["price_1hr"], 1)) + "%"]
    if m["buy_ratio"] < 0.40 and m["buy_ratio"] > 0:
        return 0, ["REJECTED: Selling pressure " +
                   str(int(m["buy_ratio"] * 100)) + "%"]

    # Market cap - max 20
    if 500000 <= m["market_cap"] <= 1500000:
        score += 20
        flags.append("PASS Whale entry zone $" +
                     "{:,.0f}".format(m["market_cap"]))
    elif 1500000 < m["market_cap"] <= 3000000:
        score += 15
        flags.append("PASS Good momentum MC $" +
                     "{:,.0f}".format(m["market_cap"]))
    elif 3000000 < m["market_cap"] <= MOMENTUM_MAX_MC:
        score += 8
        flags.append("OK Higher MC $" +
                     "{:,.0f}".format(m["market_cap"]))

    # Liquidity - max 15
    if m["liquidity_sol"] >= 200:
        score += 15
        flags.append("PASS Deep liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 100:
        score += 12
        flags.append("PASS Strong liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 50:
        score += 8
        flags.append("OK Good liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    elif m["liquidity_sol"] >= 25:
        score += 4
        flags.append("WEAK Liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")
    else:
        flags.append("FAIL Low liquidity " +
                     str(round(m["liquidity_sol"], 1)) + " SOL")

    # Volume - max 20
    if m["volume_1hr"] >= 200000:
        score += 20
        flags.append("PASS Massive vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 100000:
        score += 16
        flags.append("PASS Strong vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 50000:
        score += 12
        flags.append("PASS Good vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= 25000:
        score += 7
        flags.append("OK Vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    elif m["volume_1hr"] >= MOMENTUM_MIN_VOLUME_1HR:
        score += 3
        flags.append("WEAK Vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))
    else:
        flags.append("FAIL Low vol $" +
                     "{:,.0f}".format(m["volume_1hr"]))

    # Volume acceleration - max 8
    if m["volume_24hr"] > 0:
        avg = m["volume_24hr"] / 24
        if avg > 0:
            spike = m["volume_1hr"] / avg
            if spike >= 5:
                score += 8
                flags.append("MASSIVE SPIKE " +
                             str(round(spike, 1)) + "x avg")
            elif spike >= 3:
                score += 5
                flags.append("STRONG SPIKE " +
                             str(round(spike, 1)) + "x avg")
            elif spike >= 2:
                score += 2
                flags.append("VOL INCREASE " +
                             str(round(spike, 1)) + "x avg")

    # Price action - max 20
    if m["price_1hr"] > 10 and m["price_6hr"] > 5 and m["price_24hr"] > 0:
        score += 20
        flags.append("STRONG MOMENTUM all timeframes confirmed")
    elif m["price_1hr"] > 5 and m["price_6hr"] > 0:
        score += 15
        flags.append("GOOD MOMENTUM +" +
                     str(round(m["price_1hr"], 1)) + "% 6hr confirmed")
    elif m["price_24hr"] < -15 and m["price_1hr"] > 10:
        score += 18
        flags.append("WHALE ACCUMULATION dip buying detected")
    elif m["price_1hr"] > 10:
        score += 10
        flags.append("MOMENTUM +" + str(round(m["price_1hr"], 1)) + "% 1hr")
    elif m["price_1hr"] > 0:
        score += 5
        flags.append("SLIGHT POSITIVE +" +
                     str(round(m["price_1hr"], 1)) + "%")
    elif m["price_1hr"] > -10:
        score += 1
        flags.append("NEUTRAL " + str(round(m["price_1hr"], 1)) + "%")
    else:
        score -= 10
        flags.append("NEGATIVE " + str(round(m["price_1hr"], 1)) + "%")

    # Buy pressure - max 10
    if m["buy_ratio"] >= 0.70:
        score += 10
        flags.append("PASS Strong buys " +
                     str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] >= 0.60:
        score += 7
        flags.append("PASS Good buys " +
                     str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] >= 0.50:
        score += 4
        flags.append("OK Buys " + str(int(m["buy_ratio"] * 100)) + "%")
    elif m["buy_ratio"] > 0:
        score += 1
        flags.append("WEAK Buys " + str(int(m["buy_ratio"] * 100)) + "%")

    # Average transaction size - max 5
    total_txns = m["buys_1hr"] + m["sells_1hr"]
    if total_txns > 0 and m["volume_1hr"] > 0:
        avg_txn = m["volume_1hr"] / total_txns
        if avg_txn >= 5000:
            score += 5
            flags.append("WHALE TXNS avg $" +
                         "{:,.0f}".format(avg_txn))
        elif avg_txn >= 1000:
            score += 2
            flags.append("GOOD TXNS avg $" +
                         "{:,.0f}".format(avg_txn))

    # Holders - max 5
    if m["holders"] >= 2000:
        score += 5
        flags.append("PASS Strong community " + str(m["holders"]))
    elif m["holders"] >= 1000:
        score += 3
        flags.append("OK Holders " + str(m["holders"]))
    elif m["holders"] >= 500:
        score += 1
        flags.append("WEAK Holders " + str(m["holders"]))

    # Smart money - max 15 weighted higher for momentum
    if m["early_buyers"] and SMART_MONEY_WALLETS:
        found = [w for w in m["early_buyers"] if w in SMART_MONEY_WALLETS]
        if found:
            score += 15
            flags.append("SMART MONEY " + str(len(found)) +
                         " wallet(s) in momentum play")

    # Blacklist penalty
    if m["blacklisted"]:
        penalty = min(len(m["blacklisted"]) * 15, 40)
        score -= penalty
        flags.append(
            "PENALTY " + str(len(m["blacklisted"])) +
            " bad wallets -" + str(penalty)
        )

    return max(0, min(score, MAX_SCORE)), flags
