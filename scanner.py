# ============================================
# SOLANA SCANNER v12 - PHASE 3 LIVE
# Changes from v11:
# - Jupiter API replaced with helius_swap.py
# - Uses lite-api.jup.ag (no API key needed)
# - Full VPS deployment ready
# - DB timeout=30 on all connections
# - Traceback logging on all errors
# ============================================

import asyncio
import os
import requests
from datetime import datetime
from dotenv import load_dotenv
from alerts import send_alert
from filters import score_token, is_rug_risk
from exit_executor import run_exit_executor
from db_writer import run_db_writer, enqueue_write, enqueue_write_sync
from pumpswap_scanner import get_pumpswap_tokens
from reentry_detector import run_reentry_detector
from shadow_tracker import run_shadow_tracker, setup_shadow_table
from paper_trader import run_paper_trader, open_paper_trade
from wash_trade_detector import check_token_wash_trades, save_wash_result
from developer_graph import (
    get_token_deployer, save_token_deployer,
    check_developer_reputation, init_developer_graph
)
from prime_paper_trader import run_prime_paper_trader, open_prime_trade
# from twitter_poster import run_twitter_reporter
from telegram_poster import run_channel_poster
from market_regime import run_market_regime_monitor, tag_trade_with_regime, get_current_regime
from trading_session_tracker import run_trading_session_tracker, get_current_session_signal
from ml_l1_predictor import predict_l1, run_l1_trainer, setup_l1_tables
from database import (
    init_db,
    save_token,
    was_recently_alerted,
    save_alert_history
)
from wallets import check_smart_money, get_early_buyers
from performance import (
    save_alert_for_tracking,
    update_performance,
    format_stats_report,
    get_sol_price
)
from reputation import (
    init_reputation,
    check_wallets_reputation,
)
from commands import run_command_bot, scanner_state
from exit_executor import add_to_exit_tracking
from wallet_monitor import run_wallet_monitor
from rugcheck import (
    check_rugcheck,
    is_rug_by_rugcheck,
    get_rugcheck_score_adjustment,
    format_rugcheck_summary
)
from market_conditions import (
    run_market_monitor,
    is_market_safe,
    get_threshold_adjustment,
    current_market_state
)
from bundle_detector import (
    init_bundle_tracking,
    save_token_buyers,
    check_bundle_pattern,
    save_bundle_record,
)
from accumulation import check_accumulation_distribution
from rug_cluster import (
    get_cluster_threshold_adjustment,
    is_cluster_active,
    format_cluster_status
)
from sniper import (
    init_sniper_db,
    snipe_token,
    sniper_state,
    monitor_helius_credits,
    monitor_vps_health,
    format_pnl_report,
)
from wallet_finder_auto import run_wallet_finder_loop
from config import (
    MIN_SCORE_ALERT,
    GRADUATION_MIN_SCORE,
    MOMENTUM_MIN_SCORE,
    LOW_CAP_MIN_SCORE,
    SCAN_INTERVAL_SECONDS,
    SMART_MONEY_WALLETS,
    BLOCKED_HOURS,
    PREFERRED_HOURS,
    SNIPER_MIN_MC,
    SNIPER_MAX_MC,
    SNIPER_MIN_LIQUIDITY,
    SNIPER_MAX_LIQUIDITY,
    VOL_LIQ_MAX_RATIO,
    BLOCK_SCORE_RANGE,
)

load_dotenv()

HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL")
SHYFT_API_KEY = os.getenv("SHYFT_API_KEY")
PUMP_FUN_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
SOL_PRICE = 80.0

wallet_pump_counts = {}


# ============================================
# SOL PRICE
# ============================================

async def refresh_sol_price():
    global SOL_PRICE
    while True:
        try:
            price = get_sol_price()
            if price > 0:
                SOL_PRICE = price
                scanner_state["sol_price"] = price
                sniper_state["sol_price"] = price
                print("SOL: $" + str(round(SOL_PRICE, 2)))
        except Exception as e:
            print("SOL price error: " + str(e))
        await asyncio.sleep(600)


# ============================================
# PUMP.FUN SCANNER
# ============================================

def get_pumpfun_tokens():
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [PUMP_FUN_PROGRAM, {"limit": 10}]
        }
        headers = {"Content-Type": "application/json"}
        response = requests.post(
            HELIUS_RPC_URL,
            json=payload,
            headers=headers,
            timeout=30
        )
        if response.status_code != 200:
            return []

        signatures = response.json().get("result", [])
        tokens = []
        seen_mints = set()

        for sig in signatures:
            try:
                signature = sig.get("signature", "")
                if not signature:
                    continue
                tx_payload = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "getTransaction",
                    "params": [
                        signature,
                        {
                            "encoding": "jsonParsed",
                            "maxSupportedTransactionVersion": 0
                        }
                    ]
                }
                tx_response = requests.post(
                    HELIUS_RPC_URL,
                    json=tx_payload,
                    headers=headers,
                    timeout=30
                )
                if tx_response.status_code != 200:
                    continue
                tx_data = tx_response.json().get("result")
                if not tx_data:
                    continue
                mint = extract_pump_mint(tx_data)
                if mint and mint not in seen_mints:
                    seen_mints.add(mint)
                    name, symbol = get_pump_token_info(mint)
                    tokens.append({
                        "mint": mint,
                        "name": name,
                        "symbol": symbol
                    })
            except Exception:
                continue

        print("Pump.fun: " + str(len(tokens)))
        return tokens

    except Exception as e:
        print("Pump.fun error: " + str(e))
        return []


def extract_pump_mint(tx_data: dict) -> str:
    try:
        post_balances = (
            tx_data.get("meta", {}).get("postTokenBalances", [])
        )
        pre_balances = (
            tx_data.get("meta", {}).get("preTokenBalances", [])
        )
        pre_mints = set(b.get("mint", "") for b in pre_balances)

        for balance in post_balances:
            mint = balance.get("mint", "")
            if mint and mint not in pre_mints:
                return mint

        inner_instructions = (
            tx_data.get("meta", {}).get("innerInstructions", [])
        )
        for inner in inner_instructions:
            for ix in inner.get("instructions", []):
                parsed = ix.get("parsed", {})
                if isinstance(parsed, dict):
                    if parsed.get("type", "") == "initializeMint":
                        mint = (
                            parsed.get("info", {}).get("mint", "")
                        )
                        if mint:
                            return mint

        account_keys = (
            tx_data.get("transaction", {})
            .get("message", {})
            .get("accountKeys", [])
        )
        for key in account_keys:
            if isinstance(key, dict):
                pubkey = key.get("pubkey", "")
                if pubkey and pubkey != PUMP_FUN_PROGRAM:
                    return pubkey
        return ""
    except Exception:
        return ""


def get_pump_token_info(mint_address: str) -> tuple:
    try:
        url = (
            "https://api.dexscreener.com/latest/dex/tokens/" +
            mint_address
        )
        response = requests.get(url, timeout=10)
        if response.status_code == 200:
            pairs = response.json().get("pairs", [])
            if pairs:
                base = pairs[0].get("baseToken", {})
                name = base.get("name", "Unknown")
                symbol = base.get("symbol", "???")
                if name != "Unknown":
                    return name, symbol

        url = (
            "https://frontend-api.pump.fun/coins/" +
            mint_address
        )
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
            "Referer": "https://pump.fun/"
        }
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            data = response.json()
            return (
                data.get("name", "Unknown"),
                data.get("symbol", "???")
            )
        return "PumpFun Token", "PUMP"
    except Exception:
        return "PumpFun Token", "PUMP"


# ============================================
# RAYDIUM SCANNER
# ============================================
import time as _time
_dex_cache = {}
_dex_cache_ttl = {}
DEX_CACHE_SECONDS = 120  # 2 min cache — reduces rate limit hits

def dex_get(url, timeout=10):
    now = _time.time()
    if url in _dex_cache and now < _dex_cache_ttl.get(url, 0):
        return _dex_cache[url]
    try:
        pass  # removed blocking sleep
        r = requests.get(url, timeout=timeout)
        if r.status_code == 429:
            print("DEX RATE LIMITED - using cache")
            return _dex_cache.get(url)
        if r.status_code == 200:
            data = r.json()
            _dex_cache[url] = data
            _dex_cache_ttl[url] = now + DEX_CACHE_SECONDS
            return data
    except Exception as e:
        print(f"DEX error: {e}")
        return _dex_cache.get(url)
    return None

def get_raydium_graduations():
    try:
        url = "https://api.dexscreener.com/token-profiles/latest/v1"
        tokens = dex_get(url)
        if not tokens:
            return []
        if not isinstance(tokens, list):
            return []
        return [t for t in tokens if t.get("chainId") == "solana"]
    except Exception as e:
        print("Raydium error: " + str(e))
        return []


# ============================================
# MOMENTUM SCANNER
# ============================================

def get_momentum_tokens():
    try:
        url = "https://api.dexscreener.com/token-boosts/latest/v1"
        tokens = dex_get(url)
        if tokens is not None:
            if isinstance(tokens, list):
                solana = [
                    t for t in tokens
                    if t.get("chainId") == "solana"
                ]
                if solana:
                    return solana

        url = (
            "https://api.dexscreener.com/latest/dex/search?q=solana"
        )
        data = dex_get(url)
        if not data:
            return []
        pairs = data.get("pairs", [])
        momentum = []
        for pair in pairs:
            if pair.get("chainId") != "solana":
                continue
            vol_1hr = float(
                pair.get("volume", {}).get("h1", 0)
            )
            vol_24hr = float(
                pair.get("volume", {}).get("h24", 0)
            )
            if vol_24hr == 0:
                continue
            avg_hourly = vol_24hr / 24
            if avg_hourly > 0 and vol_1hr >= avg_hourly * 2.5:
                token_address = (
                    pair.get("baseToken", {}).get("address", "")
                )
                if token_address:
                    momentum.append({"tokenAddress": token_address})
        return momentum
    except Exception as e:
        print("Momentum error: " + str(e))
        return []


# ============================================
# TOKEN AGE
# ============================================

def get_token_age_hours(token_address: str) -> float:
    try:
        url = (
            "https://api.dexscreener.com/latest/dex/tokens/" +
            token_address
        )
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return 0
        pairs = response.json().get("pairs", [])
        if not pairs:
            return 0
        pair = max(
            pairs,
            key=lambda x: float(
                x.get("liquidity", {}).get("usd", 0)
            )
        )
        created_at = pair.get("pairCreatedAt", 0)
        if not created_at:
            return 0
        age_hours = (
            datetime.now().timestamp() - created_at / 1000
        ) / 3600
        return round(age_hours, 2)
    except Exception:
        return 0


# ============================================
# TOKEN METRICS
# ============================================

def get_token_metrics(token_address):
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
            key=lambda x: float(
                x.get("liquidity", {}).get("usd", 0)
            )
        )
        buys = pair.get("txns", {}).get("h1", {}).get("buys", 0)
        sells = pair.get("txns", {}).get("h1", {}).get("sells", 0)
        total = buys + sells
        buy_ratio = buys / total if total > 0 else 0

        price_change_1hr = float(
            pair.get("priceChange", {}).get("h1", 0) or 0
        )
        price_change_6hr = float(
            pair.get("priceChange", {}).get("h6", 0) or 0
        )
        price_change_24hr = float(
            pair.get("priceChange", {}).get("h24", 0) or 0
        )
        market_cap = float(pair.get("marketCap", 0) or 0)
        liquidity_usd = float(
            pair.get("liquidity", {}).get("usd", 0) or 0
        )
        volume_1hr = float(
            pair.get("volume", {}).get("h1", 0) or 0
        )
        volume_6hr = float(
            pair.get("volume", {}).get("h6", 0) or 0
        )
        volume_24hr = float(
            pair.get("volume", {}).get("h24", 0) or 0
        )

        if price_change_1hr > 500 and volume_1hr < market_cap * 0.05:
            print("DEX glitch: " + token_address[:8])
            price_change_1hr = 0

        if (price_change_1hr > 300 and
                price_change_24hr > 500 and
                volume_1hr < 50000):
            return {"single_candle_pump": True}

        return {
            "liquidity_usd": liquidity_usd,
            "volume_1hr": volume_1hr,
            "volume_6hr": volume_6hr,
            "volume_24hr": volume_24hr,
            "price_change_1hr": price_change_1hr,
            "price_change_6hr": price_change_6hr,
            "price_change_24hr": price_change_24hr,
            "buy_sell_ratio": buy_ratio,
            "market_cap": market_cap,
            "price_usd": float(pair.get("priceUsd", 0) or 0),
            "dex": pair.get("dexId", "unknown"),
            "pair_address": pair.get("pairAddress", ""),
            "buys_1hr": buys,
            "sells_1hr": sells,
            "single_candle_pump": False,
        }
    except Exception as e:
        print("Metrics error: " + str(e))
        return {}


# ============================================
# HOLDER COUNT
# ============================================

def get_holder_count(token_address):
    try:
        url = "https://api.shyft.to/sol/v1/token/holders"
        headers = {"x-api-key": SHYFT_API_KEY}
        params = {
            "network": "mainnet-beta",
            "token_address": token_address
        }
        response = requests.get(
            url, headers=headers, params=params, timeout=10
        )
        return (
            response.json()
            .get("result", {})
            .get("total_holders", 0)
        )
    except:
        return 0


# ============================================
# MANIPULATION DETECTION
# ============================================

def is_manipulated(token_data: dict) -> tuple:
    reasons = []
    market_cap = token_data.get("market_cap", 0)
    liquidity_usd = token_data.get("liquidity_usd", 0)
    volume_1hr = token_data.get("volume_1hr", 0)
    price_1hr = token_data.get("price_change_1hr", 0)
    price_24hr = token_data.get("price_change_24hr", 0)
    buys_1hr = token_data.get("buys_1hr", 0)
    sells_1hr = token_data.get("sells_1hr", 0)
    total_txns = buys_1hr + sells_1hr

    if token_data.get("single_candle_pump"):
        reasons.append("Single candle pump")
    if price_1hr > 500 and volume_1hr < 10000:
        reasons.append("Price glitch")
    if price_24hr > 800 and total_txns < 50:
        reasons.append("Unnatural pump")
    if market_cap > 100000 and liquidity_usd < 5000:
        reasons.append("MC/Liquidity mismatch")
    if liquidity_usd > 0 and volume_1hr > liquidity_usd * 50:
        reasons.append("Suspicious vol/liq ratio")

    return len(reasons) > 0, reasons


# ============================================
# SMART BLACKLIST
# ============================================

async def record_pump_wallet(
    wallet: str, symbol: str, reason: str
):
    global wallet_pump_counts
    if wallet not in wallet_pump_counts:
        wallet_pump_counts[wallet] = {"count": 0, "tokens": []}

    wallet_pump_counts[wallet]["count"] += 1
    wallet_pump_counts[wallet]["tokens"].append(symbol)
    count = wallet_pump_counts[wallet]["count"]

    if count >= 3:
        try:
            from reputation import blacklist_wallet
            await blacklist_wallet(
                wallet,
                category="confirmed_pumper",
                notes=(
                    "Auto blacklisted after " + str(count) +
                    " pump events: " +
                    ", ".join(
                        wallet_pump_counts[wallet]["tokens"][-5:]
                    )
                )
            )
            print("PUMPER BLACKLISTED: " + wallet[:8])
        except Exception as e:
            print("Blacklist error: " + str(e))


async def auto_blacklist_wallets(
    token_address: str, symbol: str, reason: str
):
    try:
        buyers = get_early_buyers(token_address)
        if not buyers:
            return
        newly_blacklisted = []
        for wallet in buyers:
            await record_pump_wallet(wallet, symbol, reason)
            count = wallet_pump_counts.get(
                wallet, {}
            ).get("count", 0)
            if count >= 3:
                newly_blacklisted.append(wallet)
        if newly_blacklisted:
            pass  # alert silenced
#             await send_alert(
#                 "--- CONFIRMED PUMPERS ---\n\n"
#                 "Token: " + symbol + "\n"
#                 "Reason: " + reason + "\n"
#                 "Blacklisted: " + str(len(newly_blacklisted))
#             )
    except Exception as e:
        print("Auto blacklist error: " + str(e))


# ============================================
# ALERT FORMATTING
# ============================================

def format_alert(
    token_data, score, flags, token_type,
    accum_result=None,
    rugcheck_data=None,
    smart_wallets=None,
    bad_actors=None
):
    name = token_data.get("name", "Unknown")
    symbol = token_data.get("symbol", "???")
    address = token_data.get("address", "")
    market_cap = token_data.get("market_cap", 0)
    liquidity = token_data.get("liquidity_usd", 0)
    volume_1hr = token_data.get("volume_1hr", 0)
    volume_24hr = token_data.get("volume_24hr", 0)
    price_1hr = token_data.get("price_change_1hr", 0)
    price_6hr = token_data.get("price_change_6hr", 0)
    price_24hr = token_data.get("price_change_24hr", 0)
    holders = token_data.get("holders", 0)
    buys = token_data.get("buys_1hr", 0)
    sells = token_data.get("sells_1hr", 0)
    age_hours = token_data.get("token_age_hours", 0)

    if score >= 80:
        score_label = "HIGH POTENTIAL"
    elif score >= 65:
        score_label = "MODERATE POTENTIAL"
    else:
        score_label = "BORDERLINE"

    type_labels = {
        "graduation": "RAYDIUM GRADUATION",
        "launch": "PUMP.FUN LAUNCH",
        "momentum": "MOMENTUM ALERT"
    }
    type_label = type_labels.get(token_type, "ALERT")
    market_state = current_market_state.get("state", "BULL")

    if age_hours > 0:
        age_str = (
            str(int(age_hours * 60)) + "m"
            if age_hours < 1
            else str(round(age_hours, 1)) + "h"
        )
    else:
        age_str = "unknown"

    lines = [
        "--- " + type_label + " ---",
        name + " ($" + symbol + ")",
        "Score: " + str(score) + "/100 - " + score_label,
        "Market: " + market_state + " | Age: " + age_str,
        "",
        "MC: $" + "{:,.0f}".format(market_cap),
        "Liq: $" + "{:,.0f}".format(liquidity),
        "Vol 1hr: $" + "{:,.0f}".format(volume_1hr),
        "Vol 24hr: $" + "{:,.0f}".format(volume_24hr),
        "1hr: " + "{:+.1f}".format(price_1hr) + "%",
        "6hr: " + "{:+.1f}".format(price_6hr) + "%",
        "24hr: " + "{:+.1f}".format(price_24hr) + "%",
        "Buys: " + str(buys) + " | Sells: " + str(sells),
        "Holders: " + str(holders),
        "SOL: $" + str(round(SOL_PRICE, 2)),
    ]

    if accum_result:
        signal = accum_result.get("signal", "UNKNOWN")
        velocity = accum_result.get("velocity", "UNKNOWN")
        liq_depth = accum_result.get("liquidity_depth", "UNKNOWN")
        liq_impact = accum_result.get("liquidity_impact", 0)
        lines.append("")
        lines.append("Signal: " + signal)
        lines.append(
            "Velocity: " + velocity +
            " | Depth: " + liq_depth +
            " (" + str(liq_impact) + "%)"
        )

    lines.append("")
    lines.append("Signals:")
    for flag in flags:
        lines.append(flag)

    if rugcheck_data and rugcheck_data.get("risk_level") != "UNKNOWN":
        lines.append("")
        lines.append(format_rugcheck_summary(rugcheck_data))

    if smart_wallets:
        lines.append("")
        lines.append(
            "SMART MONEY: " + str(len(smart_wallets)) + " wallet(s)"
        )
        for w in smart_wallets:
            short = w["wallet"][:8] + "..." + w["wallet"][-4:]
            lines.append(short + " | " + str(w["wins"]) + " wins")

    if bad_actors:
        lines.append("")
        lines.append(
            "WARNING: " + str(len(bad_actors)) +
            " blacklisted wallet(s)"
        )

    lines.append("")
    lines.append(
        "DEX: https://dexscreener.com/solana/" + address
    )
    if token_type == "launch":
        lines.append("Pump: https://pump.fun/" + address)
    lines.append("CA: " + address)

    return "\n".join(lines)


# ============================================
# PROCESS TOKEN
# ============================================

async def process_token(
    token_address, name, symbol, token_type, seen_tokens
):
    if not token_address or token_address in seen_tokens:
        return
    if scanner_state.get("paused"):
        return

    market_safe, market_reason = is_market_safe()
    if not market_safe:
        return

    seen_tokens.add(token_address)

    if await was_recently_alerted(token_address, hours=2):
        return

    # Skip if already L1-evaluated in last 1hr — avoids re-evaluation pollution
    try:
        import sqlite3 as _sq
        from database import DB_PATH as _DB
        _conn = _sq.connect(_DB, timeout=10)
        _recent = _conn.execute("""
            SELECT COUNT(*) FROM l1_predictions
            WHERE token_address = ?
            AND predicted_at >= datetime('now', '-1 hour')
        """, (token_address,)).fetchone()[0]
        _conn.close()
        if _recent > 0:
            return
    except Exception:
        pass

    metrics = get_token_metrics(token_address)
    if not metrics:
        return

    if metrics.get("single_candle_pump"):
        print("SINGLE CANDLE: " + symbol)
        await auto_blacklist_wallets(
            token_address, symbol, "single candle pump"
        )
        return

    # MC/Volume mismatch hard reject
    market_cap = metrics.get("market_cap", 0)
    volume_24hr = metrics.get("volume_24hr", 0)

    token_age = get_token_age_hours(token_address)
    security = {}

    # Rugcheck — fetch real data early for LP lock and DANGER block
    rugcheck_data = check_rugcheck(token_address)

    is_rug_rc, rug_rc_reasons = is_rug_by_rugcheck(rugcheck_data)
    if is_rug_rc:
        print("RUGCHECK REJECT: " + symbol)
        return
    # Hard block ALL DANGER rugcheck tokens
    if rugcheck_data.get("risk_level") == "DANGER":
        print("RUGCHECK DANGER BLOCK: " + symbol)
        return

    holders = get_holder_count(token_address)

    token_data = {
        "address": token_address,
        "name": name,
        "symbol": symbol,
        "holders": holders,
        "sol_price": SOL_PRICE,
        "token_type": token_type,
        "token_age_hours": token_age,
    }
    token_data.update(metrics)

    is_rug, rug_reasons = is_rug_risk(token_data)
    if is_rug:
        print("RUG: " + symbol)
        return

    is_manip, manip_reasons = is_manipulated(token_data)
    if is_manip:
        print("MANIP: " + symbol)
        await auto_blacklist_wallets(
            token_address, symbol, str(manip_reasons[0])
        )
        return

    # Accumulation check
    accum_result = check_accumulation_distribution(
        token_address, token_data
    )

    # Distribution confirmed = reject
    if (accum_result.get("signal") == "DISTRIBUTION" and
            accum_result.get("confirmed")):
        print("DISTRIBUTION: " + symbol)
        return

    # Graduation - only reject confirmed distribution
    # Neutral and accumulation both pass
    if token_type == "graduation":
        if (accum_result.get("signal") == "DISTRIBUTION" and
                accum_result.get("confirmed")):
            print("GRADUATION DIST: " + symbol)
            return

    # Liquidity too thin
    if (accum_result.get("liquidity_depth") == "THIN" and
            accum_result.get("liquidity_impact", 0) > 10):
        print("TOO THIN: " + symbol)
        return

    early_buyers = get_early_buyers(token_address)
    reputation = await check_wallets_reputation(early_buyers)

    if len(reputation["blacklisted"]) >= 3:
        print("BLACKLIST REJECT: " + symbol)
        return

    await save_token_buyers(
        token_address=token_address,
        token_name=name,
        symbol=symbol,
        buyers=early_buyers,
        token_type=token_type
    )

    is_bundle, shared_wallets, related_tokens = (
        await check_bundle_pattern(
            token_address=token_address,
            token_name=name,
            buyers=early_buyers
        )
    )

    if is_bundle:
        print("BUNDLE: " + symbol)
        await save_bundle_record(
            token_address=token_address,
            token_name=name,
            shared_wallets=shared_wallets,
            related_tokens=related_tokens,
            auto_blacklisted=True
        )
        for wallet in shared_wallets:
            await record_pump_wallet(
                wallet, symbol, "bundle detected"
            )
#         await send_alert(
#             "--- BUNDLE DETECTED ---\n\n"
#             "Token: " + name + " ($" + symbol + ")\n"
#             "Shared wallets: " + str(len(shared_wallets)) + "\n"
#             "CA: " + token_address
#         )
        pass  # return silenced

    token_data["blacklisted_buyers"] = [
        w["wallet"] for w in reputation["blacklisted"]
    ]
    token_data["early_buyers"] = early_buyers

    score, flags = score_token(token_data)

    # Accumulation score adjustment
    accum_adjustment = accum_result.get("score_adjustment", 0)
    score = max(0, min(score + accum_adjustment, 100))
    if accum_adjustment != 0:
        adj_str = (
            "+" if accum_adjustment > 0 else ""
        ) + str(accum_adjustment)
        flags.append(
            "ACCUM: " + adj_str +
            " (" + accum_result.get("signal", "") + ")"
        )

    # PEAKED removed — DANGER SCORE 80+ handles this below

    # RugCheck adjustment
    rc_adjustment, rc_flags = get_rugcheck_score_adjustment(
        rugcheck_data
    )
    score = max(0, min(score + rc_adjustment, 100))
    flags.extend(rc_flags)

    # Smart money check
    smart_wallets = await check_smart_money(
        token_address, token_data.get("market_cap", 0)
    )

    # ============================================
    # Paper trade runs AFTER all filters below
    # ============================================
    from datetime import datetime as _dt, timezone
    current_hour = _dt.now(timezone.utc).hour

    # Block confirmed dead hours — type-specific (data-driven)
    from config import GRADUATION_BLOCKED_HOURS, MOMENTUM_BLOCKED_HOURS
    if token_type == "graduation" and current_hour in GRADUATION_BLOCKED_HOURS:
        print(f"BLOCKED HOUR (grad) {current_hour}: {symbol}")
        return
    if token_type == "momentum" and current_hour in MOMENTUM_BLOCKED_HOURS:
        print(f"BLOCKED HOUR (mom) {current_hour}: {symbol}")
        return
    if token_type not in ("graduation","momentum") and current_hour in BLOCKED_HOURS:
        print(f"BLOCKED HOUR {current_hour}: {symbol}")
        return
        return

    # ── L1 PREDICTOR — primary gate ──
    try:
        from datetime import timezone as _tz
        _regime = token_data.get("market_regime", "SIDEWAYS")
        _session = token_data.get("trading_session", "")
        if not _session:
            from trading_session_tracker import get_trading_session
            _session = get_trading_session()
        l1_data = {
            "score": score,
            "entry_mc": token_data.get("market_cap", 0),
            "entry_liquidity": token_data.get("liquidity_usd", 0),
            "token_type": token_type,
            "trading_session": _session,
            "market_regime": _regime,
            "smart_money_tier": smart_wallets[0].get("tier", "") if smart_wallets else "",
            "atr_at_entry": token_data.get("atr", 0),
            "entry_price": token_data.get("price_usd", 0),
            "opened_at": _dt.now(_tz.utc).isoformat(),
            "token_address": token_address, "symbol": symbol,
        }
        l1_result = predict_l1(l1_data)
        l1_signal = l1_result.get("signal", "NEUTRAL")
        l1_prob   = l1_result.get("l1_prob", 0.15)
        print(f"L1 | {symbol} | {l1_signal} | {l1_prob:.1%}")

        # SHADOW TRACKER — register every token we see, before any block
        try:
            from shadow_tracker import register_shadow
            register_shadow(
                token_address=token_address,
                symbol=symbol,
                token_type=token_type,
                signal=l1_signal,
                l1_prob=l1_prob,
                score=score,
                entry_mc=token_data.get("market_cap", 0),
                entry_liquidity=token_data.get("liquidity_usd", 0),
                trading_session=token_data.get("trading_session", ""),
                market_regime=token_data.get("market_regime", ""),
                current_price=token_data.get("price_usd", 0),
            )
        except Exception as _se:
            pass  # never block on shadow tracker

        if l1_signal in ("STRONG_AVOID", "AVOID", "NEUTRAL"):
            print(f"L1 BLOCK: {symbol} | {l1_signal} {l1_prob:.1%} chance of 2x")
            return
        # Momentum needs STRONG_BUY — BUY alone not reliable (WR 25%, avg -5%)
        if token_type == "momentum" and l1_signal != "STRONG_BUY":
            print(f"L1 BLOCK MOMENTUM: {symbol} | needs STRONG_BUY, got {l1_signal} {l1_prob:.1%}")
            return
    except Exception as _l1e:
        print(f"L1 ERROR: {_l1e}")


    # MC RANGE FILTER — enforce sweet spot after L1
    _mc = token_data.get("market_cap", 0)
    if token_type == "graduation":
        if _mc < 70000:
            print(f"MC TOO LOW ${_mc:,.0f}: {symbol}")
            return
        if _mc > 300000:
            print(f"MC TOO HIGH ${_mc:,.0f}: {symbol}")
            return
    elif token_type == "momentum":
        if _mc < 25000:
            print(f"MC TOO LOW ${_mc:,.0f}: {symbol}")
            return
        if _mc > 2000000:
            print(f"MC TOO HIGH ${_mc:,.0f}: {symbol}")
            return

    # FUNDING FINGERPRINT — run after L1 passes
    # Detects insider clusters buying same token
    try:
        from funding_fingerprint import fingerprint_detector
        _buyers = token_data.get("early_buyers", [])
        if _buyers and len(_buyers) >= 2:
            asyncio.create_task(
                fingerprint_detector.analyze_token_buyers(
                    token_address=token_address,
                    buyer_wallets=[b.get("wallet", b) if isinstance(b, dict) else b for b in _buyers[:10]],
                    send_alert_func=send_alert
                )
            )
    except Exception as _ffe:
        pass  # never block on fingerprint
    # MC filter - separate limits for graduation vs momentum
    # Graduation data: over $200k = 48.6% WR (best bucket)
    # MC/score filters removed — L1 is primary gate
    token_mc  = token_data.get("market_cap", 0)
    token_liq = token_data.get("liquidity_usd", 0)
    token_type = token_data.get("token_type", "momentum")
    if token_liq < 1000:
        print(f"LIQ TOO LOW ${token_liq:,.0f}: {symbol}")
        return
    if token_mc < 5000:
        print(f"MC TOO LOW ${token_mc:,.0f}: {symbol}")
        return

    # RugCheck already called at top of process_token

    # Determine threshold
    if token_type == "graduation":
        base_threshold = scanner_state.get(
            "min_score", GRADUATION_MIN_SCORE
        )
    elif token_type == "momentum":
        base_threshold = scanner_state.get(
            "min_score", MOMENTUM_MIN_SCORE
        )
    else:
        base_threshold = scanner_state.get(
            "min_score", LOW_CAP_MIN_SCORE
        )

    market_adjustment = get_threshold_adjustment()
    cluster_adjustment = get_cluster_threshold_adjustment()
    current_threshold = min(
        base_threshold + market_adjustment + cluster_adjustment,
        100
    )

    if cluster_adjustment > 0:
        print(
            "CLUSTER PENALTY: +" + str(cluster_adjustment) +
            " threshold now " + str(current_threshold)
        )

    alerted = score >= current_threshold
    await save_token(token_data, score, token_type, alerted)
    # ============================================
    # DEVELOPER GRAPH - fetch deployer + check rep
    # ============================================
    try:
        deployer = get_token_deployer(token_address)
        if deployer:
            token_data["deployer_wallet"] = deployer  # wire to wash detector
            await save_token_deployer(
                token_address, deployer, name, symbol,
                deployed_at=token_data.get("created_at", "")
            )
            dev_rep = await check_developer_reputation(token_address)
            dev_adjustment = dev_rep.get("score_adjustment", 0)
            if dev_adjustment <= -999:
                print(f"DEV BLOCK: {symbol} | " + dev_rep["flags"][0])
                return
            if dev_adjustment != 0:
                score = max(0, min(score + dev_adjustment, 100))
                for f in dev_rep.get("flags", []):
                    flags.append(f)
                print(f"DEV ADJ {dev_adjustment:+d}: {symbol} | {dev_rep['risk_level']}")
    except Exception as dev_err:
        print(f"Dev graph error: {dev_err}")

    # L1 check already done above
    # Wash trade detection
    try:
        deployer = token_data.get("deployer_wallet", "")
        early_buyers = token_data.get("early_buyers", [])
        if deployer and early_buyers:
            wash_result = check_token_wash_trades(token_address, deployer, early_buyers)
            if wash_result["score_adjustment"] <= -999:
                print(f"WASH BLOCK: {symbol} | {wash_result['wash_pct']}% fake buyers")
                await save_wash_result(token_address, wash_result)
                return
            elif wash_result["score_adjustment"] != 0:
                score = max(0, min(score + wash_result["score_adjustment"], 100))
                flags.append(f"WASH:{wash_result['wash_pct']}%")
            await save_wash_result(token_address, wash_result)
    except Exception as wash_err:
        print(f"Wash trade error: {wash_err}")

    # Paper trade runs AFTER all filters below
    # L1 is primary gate — only hard block is score 80+ (confirmed rug signal)
    if score >= 80 and not smart_wallets:
        print(f"DANGER SCORE {score}: {symbol}")
        return
    if True:
        print(
            "ALERT: " + symbol +
            " | Score: " + str(score) +
            " | " + token_type +
            " | " + accum_result.get("signal", "UNKNOWN") +
            " | Age: " + str(round(token_age, 1)) + "h"
        )

        message = format_alert(
            token_data, score, flags, token_type,
            accum_result=accum_result,
            rugcheck_data=rugcheck_data,
            smart_wallets=smart_wallets,
            bad_actors=(
                reputation["blacklisted"]
                if reputation["blacklisted"] else None
            )
        )
        # SILENCED: token call alert
        # await send_alert(message)

        scanner_state["total_alerts"] = (
            scanner_state.get("total_alerts", 0) + 1
        )

        await save_alert_history(
            token_address=token_address,
            token_name=name,
            symbol=symbol,
            score=score,
            token_type=token_type,
            market_cap=token_data.get("market_cap", 0)
        )

        await save_alert_for_tracking(
            token_address=token_address,
            token_name=name,
            symbol=symbol,
            score=score,
            market_cap=token_data.get("market_cap", 0),
            price_usd=token_data.get("price_usd", 0),
            token_type=token_type,
            liquidity_usd=token_data.get("liquidity_usd", 0),
            buy_ratio=token_data.get("buy_ratio", 0),
            volume_1hr=token_data.get("volume_1hr", 0),
            smart_money_tier=smart_wallets[0].get("tier", "") if smart_wallets else "",
            smart_money_count=len(smart_wallets) if smart_wallets else 0
        )

        await add_to_exit_tracking(
            token_address=token_address,
            token_name=name,
            symbol=symbol,
            entry_price=token_data.get("price_usd", 0),
            entry_market_cap=token_data.get("market_cap", 0),
            token_type=token_type
        )

        # Shadow ML (single call below)
        # 1. SNIPER FIRST — real money
        if sniper_state.get("enabled"):
            asyncio.create_task(snipe_token(
                token_address=token_address,
                symbol=symbol,
                token_type=token_type,
                score=score,
                entry_price=token_data.get("price_usd", 0),
                entry_mc=market_cap,
                liquidity_usd=token_data.get("liquidity_usd", 0),
                accumulation_signal=accum_result.get("signal", "UNKNOWN"),
                smart_money_tier=smart_wallets[0].get("tier", "") if smart_wallets else "",
                sol_price=SOL_PRICE,
                send_alert_func=send_alert,
                atr_at_entry=token_data.get("atr", 0)
            ))

        # 2. PAPER TRADE — mirrors sniper, tracks performance
        await open_paper_trade(
            token_address=token_address,
            symbol=symbol,
            token_type=token_type,
            score=score,
            smart_money_tier=smart_wallets[0].get("tier", "") if smart_wallets else "",
            entry_price=token_data.get("price_usd", 0),
            entry_mc=token_data.get("market_cap", 0),
            entry_liquidity=token_data.get("liquidity_usd", 0)
        )

        # 3. PRIME TRADE — convergence/smart money
        asyncio.create_task(open_prime_trade(
            token_address=token_address,
            symbol=symbol,
            token_type=token_type,
            score=score,
            smart_money_tier=smart_wallets[0].get("tier", "") if smart_wallets else "",
            smart_money_wallet=smart_wallets[0].get("address", "") if smart_wallets else "",
            entry_price=token_data.get("price_usd", 0),
            entry_mc=token_data.get("market_cap", 0),
        ))


# ============================================
# BACKGROUND TASKS
# ============================================

async def performance_checker():
    while True:
        try:
            await update_performance()
        except Exception as e:
            print("Performance error: " + str(e))
        await asyncio.sleep(1800)


async def hourly_stats_reporter():
    while True:
        await asyncio.sleep(3600)
        try:
            report = await format_stats_report()
            await send_alert(report, personal_only=True)
        except Exception as e:
            print("Stats error: " + str(e))


# ============================================
# MAIN SCANNER LOOP
# ============================================

async def scanner_loop():
    seen_tokens = set()
    cycle = 0

    while True:
        try:
            cycle += 1
            scanner_state["total_scans"] = cycle

            print(
                "\nCycle #" + str(cycle) +
                " | " + datetime.now().strftime("%H:%M:%S") +
                " | SOL: $" + str(round(SOL_PRICE, 2)) +
                " | " + current_market_state.get("state", "BULL") +
                " | Sniper: " + (
                    "ON" if sniper_state.get("enabled")
                    else "OFF"
                )
            )

            pump_tokens = get_pumpfun_tokens()
            for token in pump_tokens:
                await process_token(
                    token_address=token.get("mint", ""),
                    name=token.get("name", "Unknown"),
                    symbol=token.get("symbol", "PUMP"),
                    token_type="launch",
                    seen_tokens=seen_tokens
                )

            ray_tokens = get_raydium_graduations()
            print("Raydium: " + str(len(ray_tokens)))
            for token in ray_tokens:
                token_address = token.get("tokenAddress", "")
                if token_address:
                    name, symbol = get_pump_token_info(
                        token_address
                    )
                    await process_token(
                        token_address=token_address,
                        name=name,
                        symbol=symbol,
                        token_type="graduation",
                        seen_tokens=seen_tokens
                    )

            # PumpSwap scanner — tokens graduating to PumpSwap DEX
            pumpswap_tokens = get_pumpswap_tokens()
            if pumpswap_tokens:
                print("PumpSwap: " + str(len(pumpswap_tokens)))
            for token in pumpswap_tokens:
                token_address = token.get("mint", "")
                if token_address:
                    await process_token(
                        token_address=token_address,
                        name=token.get("name", "Unknown"),
                        symbol=token.get("symbol", "PSWAP"),
                        token_type="graduation",
                        seen_tokens=seen_tokens
                    )

            if cycle % 4 == 0:
                momentum_tokens = get_momentum_tokens()
                print("Momentum: " + str(len(momentum_tokens)))
                for token in momentum_tokens:
                    token_address = token.get("tokenAddress", "")
                    if token_address:
                        name, symbol = get_pump_token_info(
                            token_address
                        )
                        await process_token(
                            token_address=token_address,
                            name=name,
                            symbol=symbol,
                            token_type="momentum",
                            seen_tokens=seen_tokens
                        )

            if cycle % 500 == 0:
                seen_tokens.clear()
                print("Cache cleared")

            await asyncio.sleep(SCAN_INTERVAL_SECONDS)

        except KeyboardInterrupt:
            print("\nScanner stopped")
            break
        except Exception as e:
            import traceback
            print("Scanner loop error: " + str(e))
            print(traceback.format_exc())
            await asyncio.sleep(10)


# ============================================
# MAIN
# ============================================

async def main():
    await init_db()
    await init_reputation()
    await init_bundle_tracking()
    await init_sniper_db()

    scanner_state["start_time"] = datetime.now()
    scanner_state["min_score"] = MIN_SCORE_ALERT
    scanner_state["sol_price"] = SOL_PRICE

    print("========================================")
    print("SOLANA SCANNER v12 - PHASE 3 LIVE")
    print("========================================")
    print("Sniper:      " + (
        "ENABLED" if sniper_state.get("enabled") else "DISABLED"
    ))
    print("Graduation:  " + str(GRADUATION_MIN_SCORE) + "+ score")
    print("Momentum:    " + str(MOMENTUM_MIN_SCORE) + "+ score")
    print("Low cap:     " + str(LOW_CAP_MIN_SCORE) + "+ score")
    print("Wallet finder: every 6hrs")
    print("========================================")

    await send_alert(
        "SOLANA SCANNER v12 ONLINE\n\n"
        "PHASE 3 LIVE\n\n"
        "Sniper: " + (
            "ENABLED" if sniper_state.get("enabled")
            else "DISABLED - flip SNIPER_ENABLED in config.py"
        ) + "\n"
        "Auto wallet finder: every 6hrs\n"
        "Helius monitor: active\n"
        "Cluster protection: active\n"
        "Accumulation detection: active\n\n"
        "Type /start for all commands"

    ,
        personal_only=True
    )

    await init_developer_graph()
    from funding_fingerprint import setup_fingerprint_tables as _setup_fp
    _setup_fp()

    await asyncio.gather(
        scanner_loop(),
        refresh_sol_price(),
        performance_checker(),
        hourly_stats_reporter(),
        run_command_bot(),
        run_wallet_monitor(send_alert),
        run_db_writer(),
        run_exit_executor(send_alert),
        run_reentry_detector(send_alert),
        run_paper_trader(send_alert),
        # run_prime_paper_trader(),  # PAUSED — whale tracker roadmap, focus on main sniper
        # run_twitter_reporter(),
        run_market_monitor(send_alert),
        run_wallet_finder_loop(send_alert),
        monitor_helius_credits(send_alert),
        monitor_vps_health(send_alert),
        run_channel_poster(),
        run_market_regime_monitor(),
        run_trading_session_tracker(),
        run_l1_trainer(),
        run_shadow_tracker(),
    )


if __name__ == "__main__":
    asyncio.run(main())