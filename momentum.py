# ============================================
# SOLANA SCANNER - MOMENTUM SCANNER
# ============================================

import os
import requests
from datetime import datetime
from dotenv import load_dotenv
from database import save_token
from filters import score_token, is_rug_risk
from config import (
    MOMENTUM_MIN_VOLUME_SPIKE,
    MOMENTUM_MIN_LIQUIDITY,
    MOMENTUM_MIN_PRICE_CHANGE,
    MOMENTUM_MAX_MARKET_CAP,
    MOMENTUM_MIN_MARKET_CAP,
    MOMENTUM_MIN_HOLDER_COUNT,
    MIN_SCORE_ALERT
)

load_dotenv()

SHYFT_API_KEY = os.getenv("SHYFT_API_KEY")


# ---- FETCH TRENDING SOLANA TOKENS ----
def get_trending_tokens():
    try:
        url = "https://api.dexscreener.com/latest/dex/tokens/solana"
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            print("Trending fetch error: " + str(response.status_code))
            return []

        data = response.json()
        pairs = data.get("pairs", [])
        return pairs

    except Exception as e:
        print("Trending tokens error: " + str(e))
        return []


# ---- FETCH TOP GAINERS FROM DEX SCREENER ----
def get_top_gainers():
    try:
        # Use DEX screener search for top Solana pairs by volume
        url = "https://api.dexscreener.com/latest/dex/search?q=solana"
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return []

        data = response.json()
        pairs = data.get("pairs", [])

        # Filter for Solana only
        solana_pairs = [p for p in pairs if p.get("chainId") == "solana"]
        return solana_pairs

    except Exception as e:
        print("Top gainers error: " + str(e))
        return []


# ---- CHECK FOR VOLUME SPIKE ----
def has_volume_spike(pair: dict) -> bool:
    try:
        vol_1hr = float(pair.get("volume", {}).get("h1", 0))
        vol_6hr = float(pair.get("volume", {}).get("h6", 0))
        vol_24hr = float(pair.get("volume", {}).get("h24", 0))

        if vol_6hr == 0 or vol_24hr == 0:
            return False

        # Average hourly volume over 24hrs
        avg_hourly = vol_24hr / 24

        # Check if current 1hr volume is significantly higher than average
        if avg_hourly > 0 and vol_1hr >= avg_hourly * MOMENTUM_MIN_VOLUME_SPIKE:
            return True

        return False

    except Exception as e:
        print("Volume spike check error: " + str(e))
        return False


# ---- SCORE MOMENTUM TOKEN ----
def score_momentum(pair: dict) -> tuple:
    score = 0
    flags = []

    try:
        # Price change checks
        price_1hr = float(pair.get("priceChange", {}).get("h1", 0))
        price_6hr = float(pair.get("priceChange", {}).get("h6", 0))
        price_24hr = float(pair.get("priceChange", {}).get("h24", 0))

        if price_1hr >= MOMENTUM_MIN_PRICE_CHANGE:
            score += 20
            flags.append("Strong 1hr move: +" + str(price_1hr) + "%")
        else:
            flags.append("Weak 1hr move: " + str(price_1hr) + "%")

        if price_6hr > 0:
            score += 10
            flags.append("Positive 6hr: +" + str(price_6hr) + "%")

        if price_24hr > 0:
            score += 10
            flags.append("Positive 24hr: +" + str(price_24hr) + "%")

        # Volume spike
        if has_volume_spike(pair):
            score += 25
            flags.append("VOLUME SPIKE DETECTED")
        else:
            flags.append("No volume spike")

        # Liquidity check
        liquidity = float(pair.get("liquidity", {}).get("usd", 0))
        if liquidity >= MOMENTUM_MIN_LIQUIDITY:
            score += 15
            flags.append("Good liquidity: $" + "{:,.0f}".format(liquidity))
        else:
            flags.append("Low liquidity: $" + "{:,.0f}".format(liquidity))

        # Market cap sweet spot
        market_cap = float(pair.get("marketCap", 0))
        if MOMENTUM_MIN_MARKET_CAP <= market_cap <= MOMENTUM_MAX_MARKET_CAP:
            score += 20
            flags.append("Good market cap: $" + "{:,.0f}".format(market_cap))
        elif market_cap > MOMENTUM_MAX_MARKET_CAP:
            flags.append("Market cap too high: $" + "{:,.0f}".format(market_cap))
        else:
            flags.append("Market cap too low: $" + "{:,.0f}".format(market_cap))

        # Buy/sell ratio
        buys = pair.get("txns", {}).get("h1", {}).get("buys", 0)
        sells = pair.get("txns", {}).get("h1", {}).get("sells", 0)
        total = buys + sells
        buy_ratio = buys / total if total > 0 else 0

        if buy_ratio >= 0.6:
            score += 10
            flags.append("Strong buy pressure: " + str(int(buy_ratio * 100)) + "% buys")
        else:
            flags.append("Weak buy pressure: " + str(int(buy_ratio * 100)) + "% buys")

        return score, flags

    except Exception as e:
        print("Momentum scoring error: " + str(e))
        return 0, []


# ---- FORMAT MOMENTUM ALERT ----
def format_momentum_alert(pair: dict, score: int, flags: list) -> str:
    base = pair.get("baseToken", {})
    name = base.get("name", "Unknown")
    symbol = base.get("symbol", "???")
    address = base.get("address", "")
    market_cap = float(pair.get("marketCap", 0))
    liquidity = float(pair.get("liquidity", {}).get("usd", 0))
    vol_1hr = float(pair.get("volume", {}).get("h1", 0))
    vol_24hr = float(pair.get("volume", {}).get("h24", 0))
    price_1hr = float(pair.get("priceChange", {}).get("h1", 0))
    price_24hr = float(pair.get("priceChange", {}).get("h24", 0))
    dex_url = "https://dexscreener.com/solana/" + address

    if score >= 80:
        score_label = "HIGH POTENTIAL"
    elif score >= 60:
        score_label = "MODERATE POTENTIAL"
    else:
        score_label = "LOW POTENTIAL"

    lines = [
        "--- MOMENTUM ALERT ---",
        name + " ($" + symbol + ")",
        "Score: " + str(score) + "/100 - " + score_label,
        "",
        "Market Cap: $" + "{:,.0f}".format(market_cap),
        "Liquidity: $" + "{:,.0f}".format(liquidity),
        "Volume 1hr: $" + "{:,.0f}".format(vol_1hr),
        "Volume 24hr: $" + "{:,.0f}".format(vol_24hr),
        "Price Change 1hr: " + "{:+.1f}".format(price_1hr) + "%",
        "Price Change 24hr: " + "{:+.1f}".format(price_24hr) + "%",
        "",
        "Momentum Signals:"
    ]

    for flag in flags:
        lines.append(flag)

    lines.append("")
    lines.append("DEX Screener: " + dex_url)
    lines.append("Address: " + address)

    return "\n".join(lines)


# ---- MAIN MOMENTUM SCAN ----
async def run_momentum_scan(seen_tokens: set, send_alert_func):
    try:
        print("Running momentum scan...")

        # Get trending tokens
        pairs = get_trending_tokens()
        if not pairs:
            pairs = get_top_gainers()

        print("Momentum pairs to check: " + str(len(pairs)))

        alerts_sent = 0
        for pair in pairs:
            try:
                base = pair.get("baseToken", {})
                address = base.get("address", "")
                name = base.get("name", "Unknown")
                symbol = base.get("symbol", "???")

                if not address:
                    continue

                # Skip if already alerted recently
                momentum_key = "momentum_" + address
                if momentum_key in seen_tokens:
                    continue

                # Basic filters first
                liquidity = float(pair.get("liquidity", {}).get("usd", 0))
                market_cap = float(pair.get("marketCap", 0))
                price_1hr = float(pair.get("priceChange", {}).get("h1", 0))

                if liquidity < MOMENTUM_MIN_LIQUIDITY:
                    continue
                if market_cap < MOMENTUM_MIN_MARKET_CAP:
                    continue
                if market_cap > MOMENTUM_MAX_MARKET_CAP:
                    continue
                if price_1hr < MOMENTUM_MIN_PRICE_CHANGE:
                    continue

                # Score the momentum
                score, flags = score_momentum(pair)

                if score >= MIN_SCORE_ALERT:
                    seen_tokens.add(momentum_key)
                    message = format_momentum_alert(pair, score, flags)
                    await send_alert_func(message)
                    alerts_sent += 1
                    print("Momentum alert sent: " + symbol + " scored " + str(score))

            except Exception as e:
                print("Pair processing error: " + str(e))
                continue

        print("Momentum scan complete. Alerts sent: " + str(alerts_sent))

    except Exception as e:
        print("Momentum scan error: " + str(e))