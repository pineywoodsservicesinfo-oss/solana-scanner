# ============================================
# SOLANA SCANNER - REAL TIME WALLET MONITOR v2
# ============================================

import asyncio
import json
import os
import requests
import websockets
from datetime import datetime
from dotenv import load_dotenv
from filters import score_token, is_rug_risk

load_dotenv()

HELIUS_API_KEY = os.getenv("HELIUS_API_KEY")
HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL")
HELIUS_WS_URL = "wss://mainnet.helius-rpc.com/?api-key=" + HELIUS_API_KEY

# SMART_MONEY_WALLETS removed — fully DB-driven now
from exit_executor import add_to_exit_tracking
from convergence_detector import (
    record_wallet_buy, format_convergence_alert,
    save_convergence_event, cleanup_old_tracking,
)

# ============================================
# WALLET TIER SYSTEM
# ============================================

# Score thresholds per tier
ELITE_MIN_SCORE    = 0   # Bypass all filters - data proven
HIGH_MIN_SCORE     = 30  # Light filter
MODERATE_MIN_SCORE = 55  # Standard filter
WATCH_MIN_SCORE    = 65  # Full filter

# Legacy empty lists - wallets now loaded from DB
ELITE_WALLETS    = []
HIGH_WALLETS     = []
MODERATE_WALLETS = []

# In-memory cache refreshed every 30 mins
_wallet_cache = {"ELITE": [], "HIGH": [], "MODERATE": [], "WATCH": []}
_cache_loaded_at = 0

def load_wallet_tiers_from_db() -> dict:
    import sqlite3, time
    from database import DB_PATH
    global _wallet_cache, _cache_loaded_at
    if time.time() - _cache_loaded_at < 1800 and any(_wallet_cache.values()):
        return _wallet_cache
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute("""
            SELECT address, wins, losses,
                   CAST(wins AS FLOAT)/(wins+losses) as wr
            FROM wallets
            WHERE wins + losses >= 5 AND wins >= 3 AND is_smart_money = 1
            ORDER BY wr DESC, wins DESC
        """).fetchall()
        conn.close()
        tiers = {"ELITE": [], "HIGH": [], "MODERATE": [], "WATCH": []}
        for address, wins, losses, wr in rows:
            total = wins + losses
            if wr >= 0.60 and wins >= 10:
                tiers["ELITE"].append(address)
            elif wr >= 0.50 and wins >= 7:
                tiers["HIGH"].append(address)
            elif wr >= 0.40 and wins >= 5:
                tiers["MODERATE"].append(address)
            elif total >= 5:
                tiers["WATCH"].append(address)
        _wallet_cache = tiers
        _cache_loaded_at = time.time()
        total = sum(len(v) for v in tiers.values())
        print(f"Wallet tiers: ELITE:{len(tiers['ELITE'])} HIGH:{len(tiers['HIGH'])} MOD:{len(tiers['MODERATE'])} WATCH:{len(tiers['WATCH'])} ({total} total)")
        return tiers
    except Exception as e:
        print(f"Wallet tier load error: {e}")
        return _wallet_cache

def get_wallet_tier(wallet_address: str) -> tuple:
    tiers = load_wallet_tiers_from_db()
    if wallet_address in tiers["ELITE"]:
        return "ELITE", ELITE_MIN_SCORE
    elif wallet_address in tiers["HIGH"]:
        return "HIGH", HIGH_MIN_SCORE
    elif wallet_address in tiers["MODERATE"]:
        return "MODERATE", MODERATE_MIN_SCORE
    elif wallet_address in tiers["WATCH"]:
        return "WATCH", WATCH_MIN_SCORE
    else:
        return "UNKNOWN", 100

def get_all_monitored_wallets() -> list:
    # Fully DB-driven — no hardcoded wallets
    tiers = load_wallet_tiers_from_db()
    all_wallets = []
    for tier_list in tiers.values():
        all_wallets.extend(tier_list)
    return all_wallets


# ============================================
# GET TRANSACTION TOKEN
# ============================================

def get_transaction_token(signature: str) -> dict:
    try:
        payload = {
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
        headers = {"Content-Type": "application/json"}
        response = requests.post(
            HELIUS_RPC_URL,
            json=payload,
            headers=headers,
            timeout=30
        )

        if response.status_code != 200:
            return {}

        result = response.json().get("result")
        if not result:
            return {}
        # Detect sells - pre_amount > post_amount
        for mint, pre in pre_mints.items():
            post = next((b for b in post_balances if b.get("mint") == mint), {})
            pre_amt = float(pre.get("uiTokenAmount", {}).get("uiAmount", 0) or 0)
            post_amt = float(post.get("uiTokenAmount", {}).get("uiAmount", 0) or 0) if post else 0
            if pre_amt > 0 and post_amt < pre_amt:
                sell_pct = (pre_amt - post_amt) / pre_amt
                return {
                    "mint": mint,
                    "action": "sell",
                    "sell_pct": sell_pct,
                    "pre_amount": pre_amt,
                    "post_amount": post_amt,
                    "signature": signature
                }
            return {}

        post_balances = result.get("meta", {}).get("postTokenBalances", [])
        pre_balances = result.get("meta", {}).get("preTokenBalances", [])
        pre_mints = {b.get("mint", ""): b for b in pre_balances}

        for balance in post_balances:
            mint = balance.get("mint", "")
            if not mint:
                continue

            pre = pre_mints.get(mint, {})
            pre_amount = float(
                pre.get("uiTokenAmount", {}).get("uiAmount", 0) or 0
            )
            post_amount = float(
                balance.get("uiTokenAmount", {}).get("uiAmount", 0) or 0
            )

            if post_amount > pre_amount:
                return {
                    "mint": mint,
                    "action": "buy",
                    "amount_bought": post_amount - pre_amount,
                    "signature": signature
                }

        return {}

    except Exception as e:
        print("TX analysis error: " + str(e))
        return {}


# ============================================
# GET TOKEN METRICS
# ============================================

def get_token_quick_metrics(token_address: str) -> dict:
    try:
        url = "https://api.dexscreener.com/latest/dex/tokens/" + token_address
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
        base = pair.get("baseToken", {})

        buys = pair.get("txns", {}).get("h1", {}).get("buys", 0)
        sells = pair.get("txns", {}).get("h1", {}).get("sells", 0)
        total = buys + sells
        buy_ratio = buys / total if total > 0 else 0.5

        return {
            "name": base.get("name", "Unknown"),
            "symbol": base.get("symbol", "???"),
            "market_cap": float(pair.get("marketCap", 0)),
            "liquidity_usd": float(pair.get("liquidity", {}).get("usd", 0)),
            "price_usd": float(pair.get("priceUsd", 0)),
            "volume_1hr": float(pair.get("volume", {}).get("h1", 0)),
            "volume_6hr": float(pair.get("volume", {}).get("h6", 0)),
            "volume_24hr": float(pair.get("volume", {}).get("h24", 0)),
            "price_change_1hr": float(pair.get("priceChange", {}).get("h1", 0)),
            "price_change_6hr": float(pair.get("priceChange", {}).get("h6", 0)),
            "price_change_24hr": float(pair.get("priceChange", {}).get("h24", 0)),
            "buy_sell_ratio": buy_ratio,
            "buys_1hr": buys,
            "sells_1hr": sells,
            "dex_url": "https://dexscreener.com/solana/" + token_address,
            "pump_url": "https://pump.fun/" + token_address,
            "dex_id": pair.get("dexId", "unknown"),
        }

    except Exception as e:
        print("Quick metrics error: " + str(e))
        return {}


# ============================================
# BUILD TOKEN DATA FOR SCORING
# ============================================

def build_token_data(token_address: str, metrics: dict) -> dict:
    return {
        "address": token_address,
        "name": metrics.get("name", "Unknown"),
        "symbol": metrics.get("symbol", "???"),
        "market_cap": metrics.get("market_cap", 0),
        "liquidity_usd": metrics.get("liquidity_usd", 0),
        "volume_1hr": metrics.get("volume_1hr", 0),
        "volume_6hr": metrics.get("volume_6hr", 0),
        "volume_24hr": metrics.get("volume_24hr", 0),
        "price_change_1hr": metrics.get("price_change_1hr", 0),
        "price_change_6hr": metrics.get("price_change_6hr", 0),
        "price_change_24hr": metrics.get("price_change_24hr", 0),
        "buy_sell_ratio": metrics.get("buy_sell_ratio", 0.5),
        "buys_1hr": metrics.get("buys_1hr", 0),
        "sells_1hr": metrics.get("sells_1hr", 0),
        "holders": 0,
        "dev_hold_pct": 0,
        "top10_hold_pct": 0,
        "blacklisted_buyers": [],
        "early_buyers": [],
        "sol_price": 80,
    }


# ============================================
# FORMAT WALLET ALERT
# ============================================

def format_wallet_alert(
    wallet_address: str,
    token_address: str,
    metrics: dict,
    tier: str,
    score: int,
    flags: list
) -> str:
    name = metrics.get("name", "Unknown")
    symbol = metrics.get("symbol", "???")
    market_cap = metrics.get("market_cap", 0)
    liquidity = metrics.get("liquidity_usd", 0)
    volume_1hr = metrics.get("volume_1hr", 0)
    volume_24hr = metrics.get("volume_24hr", 0)
    price_1hr = metrics.get("price_change_1hr", 0)
    price_24hr = metrics.get("price_change_24hr", 0)
    buys = metrics.get("buys_1hr", 0)
    sells = metrics.get("sells_1hr", 0)
    dex_url = metrics.get("dex_url", "")

    short_wallet = wallet_address[:8] + "..." + wallet_address[-4:]

    if tier == "ELITE":
        header = "--- ELITE SMART MONEY BUYING ---"
    elif tier == "HIGH":
        header = "--- HIGH CONFIDENCE SMART MONEY ---"
    else:
        header = "--- SMART MONEY ALERT ---"

    lines = [
        header,
        "",
        "Wallet: " + short_wallet + " [" + tier + "]",
        "Token: " + name + " ($" + symbol + ")",
        "Score: " + str(score) + "/100",
        "",
        "MC: $" + "{:,.0f}".format(market_cap),
        "Liquidity: $" + "{:,.0f}".format(liquidity),
        "Vol 1hr: $" + "{:,.0f}".format(volume_1hr),
        "Vol 24hr: $" + "{:,.0f}".format(volume_24hr),
        "1hr: " + "{:+.1f}".format(price_1hr) + "%",
        "24hr: " + "{:+.1f}".format(price_24hr) + "%",
        "Buys: " + str(buys) + " | Sells: " + str(sells),
        "",
    ]

    if flags:
        lines.append("Signals:")
        for flag in flags[:5]:
            lines.append(flag)
        lines.append("")

    lines.append("DEX: " + dex_url)
    lines.append("CA: " + token_address)
    lines.append("Time: " + datetime.now().strftime("%H:%M:%S"))

    return "\n".join(lines)


# ============================================
# SHOULD WE ALERT FOR THIS TOKEN
# ============================================

def should_send_alert(
    token_address: str,
    metrics: dict,
    tier: str,
    min_score: int
) -> tuple:
    # ELITE bypasses everything
    if tier == "ELITE":
        token_data = build_token_data(token_address, metrics)
        score, flags = score_token(token_data)
        return True, score, flags, "ELITE bypass"

    # Build token data for scoring
    token_data = build_token_data(token_address, metrics)

    # Check rug risk first
    is_rug, rug_reasons = is_rug_risk(token_data)
    if is_rug:
        return False, 0, [], "Rug risk: " + str(rug_reasons)

    # Score it
    score, flags = score_token(token_data)

    if score >= min_score:
        return True, score, flags, "Score " + str(score) + " above threshold " + str(min_score)
    else:
        return False, score, flags, "Score " + str(score) + " below threshold " + str(min_score)


# ============================================
# PROCESS WEBSOCKET MESSAGE
# ============================================

async def process_ws_message(message: dict, send_alert_func) -> None:
    try:
        method = message.get("method", "")
        if method != "logsNotification":
            return

        params = message.get("params", {})
        result = params.get("result", {})
        value = result.get("value", {})

        signature = value.get("signature", "")
        if not signature:
            return

        logs = value.get("logs", [])
        if not logs:
            return

        # Find which smart money wallet triggered this
        triggered_wallet = None
        for wallet in get_all_monitored_wallets():
            for log in logs:
                if wallet in str(log):
                    triggered_wallet = wallet
                    break
            if triggered_wallet:
                break

        if not triggered_wallet:
            return

        tier, min_score = get_wallet_tier(triggered_wallet)
        if tier == "UNKNOWN":
            return

        print("\nSMART MONEY ACTIVITY: " + triggered_wallet[:8] +
              "... [" + tier + "]")

        # Wait for transaction to finalize
        await asyncio.sleep(2)

        # Get what was bought
        token_info = get_transaction_token(signature)
        if not token_info:
            print("Could not identify token")
            return

        token_address = token_info.get("mint", "")
        if not token_address:
            return

        print("Token: " + token_address[:8] + "...")

        # Get token metrics
        metrics = get_token_quick_metrics(token_address)
        if not metrics:
            print("No metrics available")
            return

        market_cap = metrics.get("market_cap", 0)
        name = metrics.get("name", "Unknown")
        symbol = metrics.get("symbol", "???")
        print("Name: " + name + " | MC: $" + "{:,.0f}".format(market_cap))

        # CONVERGENCE CHECK
        action = token_info.get("action", "buy")
        convergence_result = {"convergence": False, "count": 0}
        if action == "buy":
            convergence_result = record_wallet_buy(token_address, triggered_wallet, tier)
            # Wallet behavior analysis — shadow mode
            try:
                from wallet_behavior_analyzer import analyze_wallet_buy
                from market_regime import get_current_regime
                from trading_session_tracker import get_trading_session
                regime_data = get_current_regime()
                analyze_wallet_buy(
                    wallet_address=triggered_wallet,
                    token_address=token_address,
                    token_symbol=symbol,
                    token_mc=market_cap,
                    current_session=regime_data.get("session", get_trading_session()),
                    current_regime=regime_data.get("regime", "SIDEWAYS"),
                )
            except Exception as _we:
                pass
            if convergence_result.get("convergence") and not convergence_result.get("already_alerted"):
                token_data = build_token_data(token_address, metrics)
                from filters import score_token
                conv_score, _ = score_token(token_data)
                save_convergence_event(token_address, symbol,
                    convergence_result["count"],
                    convergence_result.get("tiers", []),
                    conv_score, market_cap)
                conv_text = format_convergence_alert(token_address, metrics, convergence_result, conv_score)
                await send_alert_func(conv_text)
                try:
                    from prime_paper_trader import open_prime_trade
                    await open_prime_trade(
                        token_address=token_address, token_name=name,
                        symbol=symbol, score=conv_score,
                        market_cap=market_cap,
                        liquidity_usd=metrics.get("liquidity_usd", 0),
                        token_type="convergence",
                        smart_money_tier="CONVERGENCE",
                        smart_money_wallet=triggered_wallet,
                        smart_money_count=convergence_result["count"],
                        price_usd=metrics.get("price_usd", 0),
                    )
                    print("CONVERGENCE prime trade opened: " + symbol)
                except Exception as ce:
                    print("Convergence prime trade error: " + str(ce))

        if convergence_result.get("convergence") and not convergence_result.get("already_alerted"):
            return

        # Normal single-wallet alert path
        alert, score, flags, reason = should_send_alert(
            token_address, metrics, tier, min_score
        )
        print("Alert decision: " + str(alert) + " | " + reason)

        if alert:
            message_text = format_wallet_alert(
                wallet_address=triggered_wallet,
                token_address=token_address,
                metrics=metrics,
                tier=tier,
                score=score,
                flags=flags
            )
            await send_alert_func(message_text)
            # track exits for smart money tokens
            try:
                symbol = metrics.get("symbol", "???")
                await add_to_exit_tracking(
                    token_address=token_address,
                    token_name=metrics.get("name", "Unknown"),
                    symbol=symbol,
                    entry_price=metrics.get("price_usd", 0),
                    entry_market_cap=metrics.get("market_cap", 0),
                    token_type="smart_money"
                )
            except Exception:
                pass
            print("Smart money alert sent for " + name)

            # PUMPSWAP PAPER TRADE — track smart money pumpswap buys
            try:
                from paper_trader import open_paper_trade
                import asyncio as _asyncio
                if metrics.get("dex_id", "") == "pumpswap":
                    _asyncio.create_task(open_paper_trade(
                        token_address=token_address,
                        symbol=metrics.get("symbol", "???"),
                        token_type="pumpswap",
                        score=score,
                        entry_price=metrics.get("price_usd", 0),
                        entry_mc=metrics.get("market_cap", 0),
                        liquidity_usd=metrics.get("liquidity_usd", 0),
                        smart_money_tier=tier,
                        send_alert_func=send_alert_func,
                    ))
                    print("PUMPSWAP PAPER TRADE: " + metrics.get("symbol", "???"))
            except Exception as _pse:
                print("Pumpswap paper trade error: " + str(_pse))

            # ==========================================
            # COPY TRADE - ELITE WALLETS ONLY
            # ==========================================
            COPY_TRADE_WALLETS = [
                "AgmLJBMDCqWynYnQiPCuj9ewsNNsBJXyzoUhD9LJzN51",  # 18 wins +166% ROI
                "Ge8xkdPrPU2tP22nKWBHocCZ6ezfHTLGHZzLsPmEtozH",  # 5 wins 100% WR
                "7t9kYGrqtrSbGoQ6sfhfUS2UX4wYgekKek1AKPmEnS4p",  # 5 wins 100% WR
                "CG5quEA9JhxsAZFmPtGwUApoqy25B74rmCE8sYNcTT2X",  # 6 wins 100% WR
                "5eeL1LaKApBv6wJuHkZpsTLiWJAKgGjQadj4qTsfAahC",  # 5 wins 100% WR
            ]
            action = token_info.get("action", "buy")

            all_copy_wallets = COPY_TRADE_WALLETS + load_wallet_tiers_from_db().get("ELITE", [])
            if triggered_wallet in all_copy_wallets and action == "buy":
                try:
                    from sniper import snipe_token, sniper_state
                    symbol = metrics.get("symbol", "???")
                    entry_price = metrics.get("price_usd", 0)
                    entry_mc = metrics.get("market_cap", 0)
                    liquidity = metrics.get("liquidity_usd", 0)

                    await send_alert_func(
                        "--- COPY TRADE ---\n\n"
                        "Wallet: " + triggered_wallet[:8] + "...\n"
                        "Token: " + symbol + "\n"
                        "MC: $" + "{:,.0f}".format(entry_mc) + "\n"
                        "Size: $5.00"
                    )

                    import asyncio as _asyncio
                    # MC range check — enforce sweet spot
                    if entry_mc < 70000 or entry_mc > 300000:
                        print(f"COPY TRADE MC SKIP: {symbol} MC ${entry_mc:,.0f}")
                    else:
                        snipe_tier = tier  # Use actual wallet tier
                        snipe_score = 85 if tier == "ELITE" else 75
                        _asyncio.create_task(snipe_token(
                            token_address=token_address,
                            symbol=symbol,
                            token_type="copy_trade",
                            score=snipe_score,
                            entry_price=entry_price,
                            entry_mc=entry_mc,
                            liquidity_usd=liquidity,
                            smart_money_tier=snipe_tier,
                            accumulation_signal="COPY_TRADE",
                            send_alert_func=send_alert_func,
                        ))
                        print("COPY TRADE FIRED: " + symbol)

                except Exception as ce:
                    print("Copy trade error: " + str(ce))

            elif triggered_wallet in COPY_TRADE_WALLETS and action == "sell":
                try:
                    sell_pct = token_info.get("sell_pct", 1.0)
                    symbol = metrics.get("symbol", "???")
                    print("COPY SELL DETECTED: " + symbol + " " + "{:.0%}".format(sell_pct))
                    await send_alert_func(
                        "--- COPY SELL ---\n\n"
                        "Wallet selling: " + symbol + "\n"
                        "Their sell: " + "{:.0%}".format(sell_pct)
                    )
                    # Execute mirror sell
                    from exit_executor import mirror_sell
                    await mirror_sell(
                        token_address=token_address,
                        sell_pct=sell_pct,
                        send_alert_func=send_alert_func
                    )
                except Exception as se:
                    print("Copy sell error: " + str(se))

    except Exception as e:
        print("WS message processing error: " + str(e))


# ============================================
# SUBSCRIBE TO WALLET
# ============================================

async def subscribe_to_wallet(websocket, wallet_address: str, sub_id: int):
    subscribe_msg = {
        "jsonrpc": "2.0",
        "id": sub_id,
        "method": "logsSubscribe",
        "params": [
            {"mentions": [wallet_address]},
            {"commitment": "confirmed"}
        ]
    }
    await websocket.send(json.dumps(subscribe_msg))
    print("Subscribed: " + wallet_address[:8] + "... [" +
          get_wallet_tier(wallet_address)[0] + "]")


# ============================================
# MAIN WEBSOCKET MONITOR
# ============================================

async def run_wallet_monitor(send_alert_func):
    all_wallets = get_all_monitored_wallets()
    if not all_wallets:
        print("No smart money wallets in DB yet")
        return
    tiers = load_wallet_tiers_from_db()
    print(f"Wallet monitor: {len(all_wallets)} wallets | ELITE:{len(tiers['ELITE'])} HIGH:{len(tiers['HIGH'])} MOD:{len(tiers['MODERATE'])}")

    reconnect_delay = 5

    while True:
        try:
            print("\nConnecting to Helius WebSocket...")

            async with websockets.connect(
                HELIUS_WS_URL,
                ping_interval=60,
                ping_timeout=30,
                close_timeout=10,
                max_size=10_000_000,
                open_timeout=30,
            ) as websocket:
                print("WebSocket connected!")

                # Subscribe to all wallets
                all_wallets = get_all_monitored_wallets()
                for i, wallet in enumerate(all_wallets):
                    await subscribe_to_wallet(websocket, wallet, i + 1)
                    await asyncio.sleep(0.3)

                print(f"\nAll {len(all_wallets)} wallets subscribed - monitoring active")

                # placeholder - monitoring active

                reconnect_delay = 5

                _msg_count = 0
                async for raw_message in websocket:
                    try:
                        _msg_count += 1
                        if _msg_count % 500 == 0:
                            cleanup_old_tracking()
                        message = json.loads(raw_message)
                        await process_ws_message(message, send_alert_func)
                    except json.JSONDecodeError:
                        continue
                    except Exception as e:
                        print("Message error: " + str(e))
                        continue

        except websockets.exceptions.ConnectionClosed as e:
            print("WebSocket closed: " + str(e))
            print("Reconnecting in " + str(reconnect_delay) + "s...")
            await asyncio.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, 60)

        except Exception as e:
            print("WebSocket error: " + str(e))
            print("Reconnecting in " + str(reconnect_delay) + "s...")
            await asyncio.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, 60)


if __name__ == "__main__":
    print("Wallet monitor loaded successfully")
    print("ELITE wallets: " + str(len(ELITE_WALLETS)))
    print("HIGH wallets: " + str(len(HIGH_WALLETS)))
    print("MODERATE wallets: " + str(len(MODERATE_WALLETS)))