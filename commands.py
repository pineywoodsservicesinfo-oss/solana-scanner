# ============================================
# SOLANA SCANNER - COMMANDS v4 - PHASE 3
# ============================================

import asyncio
import os
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

scanner_state = {
    "running": True,
    "paused": False,
    "start_time": None,
    "total_scans": 0,
    "total_alerts": 0,
    "sol_price": 80.0,
    "min_score": 60,
}

_app = None


def is_authorized(update) -> bool:
    return str(update.effective_chat.id) == str(TELEGRAM_CHAT_ID)


# ============================================
# COMMANDS
# ============================================

async def cmd_start(update, context):
    if not is_authorized(update):
        return
    msg = (
        "SOLANA SCANNER v11\n\n"
        "--- SCANNER ---\n"
        "/status - scanner health\n"
        "/stats - performance report\n"
        "/market - market conditions\n"
        "/pause - pause alerts\n"
        "/resume - resume alerts\n"
        "/threshold <n> - change min score\n"
        "/cluster - rug cluster status\n"
        "\n--- SNIPER ---\n"
        "/sniper - sniper status\n"
        "/enable - enable sniper\n"
        "/disable - disable sniper\n"
        "/cancel - cancel pending trade\n"
        "/pnl - profit and loss report\n"
        "/positions - open positions\n"
        "\n--- ANALYSIS ---\n"
        "/score <ca> - score token\n"
        "/rugcheck <ca> - rugcheck token\n"
        "/accumulation <ca> - acc/dist check\n"
        "/wallets - smart money wallets\n"
        "/walletfinder - run wallet finder now\n"
        "/bundles - bundle report\n"
        "/backtest - run backtest\n"
        "\n--- OTHER ---\n"
        "/blacklist <wallet> - blacklist wallet\n"
        "/whitelist <wallet> - whitelist wallet\n"
        "/sol - SOL price\n"
        "/start - show this menu\n"
    )
    await update.message.reply_text(msg)


async def cmd_status(update, context):
    if not is_authorized(update):
        return
    try:
        from sniper import sniper_state
        from rug_cluster import format_cluster_status
        from market_conditions import format_market_report

        uptime = ""
        if scanner_state.get("start_time"):
            delta = datetime.now() - scanner_state["start_time"]
            hours = int(delta.total_seconds() // 3600)
            minutes = int((delta.total_seconds() % 3600) // 60)
            uptime = str(hours) + "h " + str(minutes) + "m"

        msg = (
            "--- SCANNER STATUS ---\n\n"
            "Uptime: " + uptime + "\n"
            "Paused: " + str(scanner_state.get("paused")) + "\n"
            "Scans: " + str(scanner_state.get("total_scans", 0)) + "\n"
            "Alerts: " + str(scanner_state.get("total_alerts", 0)) + "\n"
            "Min score: " + str(scanner_state.get("min_score", 60)) + "\n"
            "SOL: $" + str(round(scanner_state.get("sol_price", 0), 2)) + "\n\n"
            "--- SNIPER ---\n"
            "Enabled: " + str(sniper_state.get("enabled")) + "\n"
            "Daily PnL: $" + str(round(
                -sniper_state.get("daily_loss", 0), 2
            )) + "\n"
            "Consecutive losses: " + str(
                sniper_state.get("consecutive_losses", 0)
            ) + "\n\n"
            + format_cluster_status() + "\n\n"
            + format_market_report()
        )
        await update.message.reply_text(msg)
    except Exception as e:
        await update.message.reply_text("Status error: " + str(e))


async def cmd_stats(update, context):
    if not is_authorized(update):
        return
    try:
        from performance import format_stats_report
        report = await format_stats_report()
        await update.message.reply_text(report)
    except Exception as e:
        await update.message.reply_text("Stats error: " + str(e))


async def cmd_market(update, context):
    if not is_authorized(update):
        return
    try:
        from market_conditions import (
            format_market_report,
            update_market_conditions
        )
        await update_market_conditions()
        report = format_market_report()
        await update.message.reply_text(report)
    except Exception as e:
        await update.message.reply_text("Market error: " + str(e))


async def cmd_sniper(update, context):
    if not is_authorized(update):
        return
    try:
        from sniper import sniper_state, DAILY_LOSS_LIMIT, MAX_CONSECUTIVE_LOSSES, SNIPER_MAX_MC
        msg = (
            "--- SNIPER STATUS ---\n\n"
            "Enabled: " + str(sniper_state.get("enabled")) + "\n"
            "MC cap: $" + "{:,.0f}".format(SNIPER_MAX_MC) + "\n"
            "Daily loss limit: $" + str(DAILY_LOSS_LIMIT) + "\n"
            "Daily loss used: $" + str(round(
                sniper_state.get("daily_loss", 0), 2
            )) + "\n"
            "Consecutive losses: " + str(
                sniper_state.get("consecutive_losses", 0)
            ) + "/" + str(MAX_CONSECUTIVE_LOSSES) + "\n"
            "Total trades: " + str(
                sniper_state.get("total_trades", 0)
            ) + "\n"
            "Wins: " + str(sniper_state.get("wins", 0)) + "\n"
            "Losses: " + str(sniper_state.get("losses", 0)) + "\n"
            "Total PnL: $" + str(round(
                sniper_state.get("total_profit", 0), 2
            )) + "\n\n"
            "Use /enable or /disable to toggle"
        )
        await update.message.reply_text(msg)
    except Exception as e:
        await update.message.reply_text("Sniper error: " + str(e))


async def cmd_enable(update, context):
    if not is_authorized(update):
        return
    try:
        from sniper import sniper_state
        sniper_state["enabled"] = True
        await update.message.reply_text(
            "SNIPER ENABLED\n\n"
            "Bot will now execute trades automatically\n"
            "30 second cancel window on each trade\n"
            "Type /disable to stop\n"
            "Type /cancel to abort pending trade"
        )
    except Exception as e:
        await update.message.reply_text("Enable error: " + str(e))


async def cmd_disable(update, context):
    if not is_authorized(update):
        return
    try:
        from sniper import sniper_state
        sniper_state["enabled"] = False
        await update.message.reply_text(
            "SNIPER DISABLED\n\n"
            "No new trades will be executed\n"
            "Open positions still being monitored\n"
            "Type /enable to restart"
        )
    except Exception as e:
        await update.message.reply_text("Disable error: " + str(e))


async def cmd_cancel(update, context):
    if not is_authorized(update):
        return
    try:
        from sniper import sniper_state
        pending = sniper_state.get("pending_trade")
        if not pending:
            await update.message.reply_text(
                "No pending trade to cancel"
            )
            return
        pending["cancelled"] = True
        symbol = pending.get("symbol", "???")
        await update.message.reply_text(
            "CANCELLING: " + symbol + "\n"
            "Trade aborted"
        )
    except Exception as e:
        await update.message.reply_text("Cancel error: " + str(e))


async def cmd_pnl(update, context):
    if not is_authorized(update):
        return
    try:
        from sniper import format_pnl_report
        report = await format_pnl_report()
        await update.message.reply_text(report)
    except Exception as e:
        await update.message.reply_text("PnL error: " + str(e))


async def cmd_positions(update, context):
    if not is_authorized(update):
        return
    try:
        from sniper import sniper_state
        positions = sniper_state.get("open_positions", {})
        if not positions:
            await update.message.reply_text("No open positions")
            return
        lines = ["--- OPEN POSITIONS ---\n"]
        for addr, pos in positions.items():
            lines.append(
                pos.get("symbol", "???") + "\n"
                "$" + str(round(pos.get("position_size_usd", 0), 2)) +
                " | " + str(pos.get("opened_at", ""))[:16]
            )
        await update.message.reply_text("\n".join(lines))
    except Exception as e:
        await update.message.reply_text("Positions error: " + str(e))


async def cmd_cluster(update, context):
    if not is_authorized(update):
        return
    try:
        from rug_cluster import format_cluster_status
        status = format_cluster_status()
        await update.message.reply_text(
            "--- CLUSTER STATUS ---\n\n" + status
        )
    except Exception as e:
        await update.message.reply_text("Cluster error: " + str(e))


async def cmd_score(update, context):
    if not is_authorized(update):
        return
    try:
        args = context.args
        if not args:
            await update.message.reply_text(
                "Usage: /score <token_address>"
            )
            return
        token_address = args[0].strip()
        await update.message.reply_text(
            "Scoring " + token_address[:8] + "..."
        )

        import requests as req
        from filters import score_token
        from rugcheck import check_rugcheck, get_rugcheck_score_adjustment

        url = (
            "https://api.dexscreener.com/latest/dex/tokens/" +
            token_address
        )
        r = req.get(url, timeout=10)
        pairs = r.json().get("pairs", [])
        if not pairs:
            await update.message.reply_text("No pairs found")
            return

        pair = max(
            pairs,
            key=lambda x: float(
                x.get("liquidity", {}).get("usd", 0)
            )
        )
        base = pair.get("baseToken", {})
        buys = pair.get("txns", {}).get("h1", {}).get("buys", 0)
        sells = pair.get("txns", {}).get("h1", {}).get("sells", 0)
        total = buys + sells

        token_data = {
            "token_type": "graduation",
            "address": token_address,
            "name": base.get("name", "Unknown"),
            "symbol": base.get("symbol", "???"),
            "market_cap": float(pair.get("marketCap", 0) or 0),
            "liquidity_usd": float(
                pair.get("liquidity", {}).get("usd", 0) or 0
            ),
            "volume_1hr": float(
                pair.get("volume", {}).get("h1", 0) or 0
            ),
            "volume_6hr": float(
                pair.get("volume", {}).get("h6", 0) or 0
            ),
            "volume_24hr": float(
                pair.get("volume", {}).get("h24", 0) or 0
            ),
            "price_change_1hr": float(
                pair.get("priceChange", {}).get("h1", 0) or 0
            ),
            "price_change_6hr": float(
                pair.get("priceChange", {}).get("h6", 0) or 0
            ),
            "price_change_24hr": float(
                pair.get("priceChange", {}).get("h24", 0) or 0
            ),
            "buy_sell_ratio": buys / total if total > 0 else 0,
            "buys_1hr": buys,
            "sells_1hr": sells,
            "holders": 0,
            "dev_hold_pct": 0,
            "top10_hold_pct": 0,
            "blacklisted_buyers": [],
            "early_buyers": [],
            "sol_price": scanner_state.get("sol_price", 80),
        }

        score, flags = score_token(token_data)
        rugcheck_data = check_rugcheck(token_address)
        rc_adj, rc_flags = get_rugcheck_score_adjustment(rugcheck_data)
        score = max(0, min(score + rc_adj, 100))
        flags.extend(rc_flags)

        msg = (
            "--- TOKEN SCORE ---\n\n"
            + token_data["name"] +
            " ($" + token_data["symbol"] + ")\n"
            "Score: " + str(score) + "/100\n"
            "RC: " + rugcheck_data.get("risk_level", "UNKNOWN") + "\n\n"
            "Signals:\n"
        )
        for flag in flags[:12]:
            msg += flag + "\n"
        await update.message.reply_text(msg)

    except Exception as e:
        await update.message.reply_text("Score error: " + str(e))


async def cmd_rugcheck(update, context):
    if not is_authorized(update):
        return
    try:
        args = context.args
        if not args:
            await update.message.reply_text(
                "Usage: /rugcheck <token_address>"
            )
            return
        token_address = args[0].strip()
        await update.message.reply_text(
            "Checking " + token_address[:8] + "..."
        )
        from rugcheck import check_rugcheck, format_rugcheck_summary
        data = check_rugcheck(token_address)
        summary = format_rugcheck_summary(data)
        risks = data.get("risks", [])
        risk_lines = ""
        if risks:
            risk_lines = "\n\nRisks:\n"
            for r in risks:
                risk_lines += (
                    r.get("level", "").upper() + ": " +
                    r.get("name", "") + "\n"
                )
        await update.message.reply_text(
            "--- RUGCHECK ---\n\n" + summary + risk_lines
        )
    except Exception as e:
        await update.message.reply_text("RugCheck error: " + str(e))


async def cmd_accumulation(update, context):
    if not is_authorized(update):
        return
    try:
        args = context.args
        if not args:
            await update.message.reply_text(
                "Usage: /accumulation <token_address>"
            )
            return
        token_address = args[0].strip()
        await update.message.reply_text(
            "Checking " + token_address[:8] + "..."
        )
        from accumulation import check_accumulation_distribution
        result = check_accumulation_distribution(token_address)
        signal = result.get("signal", "UNKNOWN")
        confirmed = result.get("confirmed", False)
        signals_met = result.get("signals_met", 0)
        details = result.get("details", [])
        msg = (
            "--- ACCUMULATION ---\n\n"
            "Signal: " + signal + "\n"
            "Confirmed: " + str(confirmed) + "\n"
            "Signals: " + str(signals_met) + "/3\n"
            "Velocity: " + result.get("velocity", "UNKNOWN") + "\n"
            "Liquidity: " + result.get("liquidity_depth", "UNKNOWN") + "\n\n"
            "Details:\n"
        )
        for d in details:
            msg += d + "\n"
        await update.message.reply_text(msg)
    except Exception as e:
        await update.message.reply_text(
            "Accumulation error: " + str(e)
        )


async def cmd_wallets(update, context):
    if not is_authorized(update):
        return
    try:
        import sqlite3
        conn = sqlite3.connect("scanner.db", timeout=30)
        cursor = conn.execute('''
            SELECT address, notes
            FROM wallet_reputation
            WHERE label = "whitelisted"
            ORDER BY added_at DESC
        ''')
        rows = cursor.fetchall()
        conn.close()

        if not rows:
            await update.message.reply_text("No whitelisted wallets")
            return

        lines = [
            "--- SMART MONEY ---",
            "Total: " + str(len(rows)) + "\n"
        ]
        for row in rows[:15]:
            addr = row[0]
            short = addr[:8] + "..." + addr[-4:]
            notes = str(row[1] or "")[:50]
            lines.append(short + "\n" + notes)

        if len(rows) > 15:
            lines.append(
                "\n...and " + str(len(rows) - 15) + " more"
            )

        await update.message.reply_text("\n".join(lines))
    except Exception as e:
        await update.message.reply_text("Wallets error: " + str(e))


async def cmd_walletfinder(update, context):
    if not is_authorized(update):
        return
    try:
        await update.message.reply_text(
            "Running wallet finder...\n"
            "This may take a few minutes"
        )
        from wallet_finder_auto import run_auto_wallet_finder
        results = await run_auto_wallet_finder(None)
        msg = (
            "--- WALLET FINDER DONE ---\n\n"
            "Winners analyzed: " +
            str(results.get("winners_analyzed", 0)) + "\n"
            "Wallets checked: " +
            str(results.get("wallets_checked", 0)) + "\n"
            "New wallets: " +
            str(len(results.get("new_wallets", []))) + "\n"
            "Promoted: " +
            str(len(results.get("promoted_wallets", []))) + "\n"
            "Demoted: " +
            str(len(results.get("demoted_wallets", [])))
        )
        await update.message.reply_text(msg)
    except Exception as e:
        await update.message.reply_text(
            "Wallet finder error: " + str(e)
        )


async def cmd_bundles(update, context):
    if not is_authorized(update):
        return
    try:
        from bundle_detector import format_bundle_report
        report = await format_bundle_report()
        await update.message.reply_text(report)
    except Exception as e:
        await update.message.reply_text("Bundles error: " + str(e))


async def cmd_backtest(update, context):
    if not is_authorized(update):
        return
    try:
        await update.message.reply_text(
            "Running backtest...\nMay take 30 seconds"
        )
        from backtest import run_backtest
        report = await run_backtest(starting_capital=100)
        if len(report) > 4000:
            chunks = [
                report[i:i+4000]
                for i in range(0, len(report), 4000)
            ]
            for chunk in chunks:
                await update.message.reply_text(chunk)
        else:
            await update.message.reply_text(report)
    except Exception as e:
        await update.message.reply_text("Backtest error: " + str(e))


async def cmd_blacklist(update, context):
    if not is_authorized(update):
        return
    try:
        args = context.args
        if not args:
            await update.message.reply_text(
                "Usage: /blacklist <wallet_address>"
            )
            return
        wallet = args[0].strip()
        from reputation import blacklist_wallet
        await blacklist_wallet(
            wallet,
            category="manual",
            notes="Manually blacklisted via Telegram"
        )
        await update.message.reply_text(
            "Blacklisted: " + wallet[:8] + "..."
        )
    except Exception as e:
        await update.message.reply_text("Blacklist error: " + str(e))


async def cmd_whitelist(update, context):
    if not is_authorized(update):
        return
    try:
        args = context.args
        if not args:
            await update.message.reply_text(
                "Usage: /whitelist <wallet_address>"
            )
            return
        wallet = args[0].strip()
        from reputation import whitelist_wallet
        await whitelist_wallet(
            wallet,
            notes="Manually whitelisted via Telegram"
        )
        await update.message.reply_text(
            "Whitelisted: " + wallet[:8] + "..."
        )
    except Exception as e:
        await update.message.reply_text("Whitelist error: " + str(e))


async def cmd_pause(update, context):
    if not is_authorized(update):
        return
    scanner_state["paused"] = True
    await update.message.reply_text(
        "Scanner PAUSED\nType /resume to restart"
    )


async def cmd_resume(update, context):
    if not is_authorized(update):
        return
    scanner_state["paused"] = False
    await update.message.reply_text("Scanner RESUMED")


async def cmd_threshold(update, context):
    if not is_authorized(update):
        return
    try:
        args = context.args
        if not args:
            await update.message.reply_text(
                "Current: " +
                str(scanner_state.get("min_score", 60)) + "\n"
                "Usage: /threshold <number>"
            )
            return
        new_threshold = int(args[0])
        if not 1 <= new_threshold <= 100:
            await update.message.reply_text("Must be 1-100")
            return
        old = scanner_state.get("min_score", 60)
        scanner_state["min_score"] = new_threshold
        await update.message.reply_text(
            "Threshold: " + str(old) + " → " + str(new_threshold)
        )
    except ValueError:
        await update.message.reply_text("Enter a valid number")
    except Exception as e:
        await update.message.reply_text("Threshold error: " + str(e))


async def cmd_sol(update, context):
    if not is_authorized(update):
        return
    sol = scanner_state.get("sol_price", 0)
    await update.message.reply_text(
        "SOL: $" + str(round(sol, 2))
    )


# ============================================
# APP SETUP
# ============================================

async def get_app():
    global _app
    if _app is not None:
        return _app

    from telegram.ext import Application, CommandHandler

    _app = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .build()
    )

    handlers = [
        ("start", cmd_start),
        ("status", cmd_status),
        ("stats", cmd_stats),
        ("market", cmd_market),
        ("sniper", cmd_sniper),
        ("enable", cmd_enable),
        ("disable", cmd_disable),
        ("cancel", cmd_cancel),
        ("pnl", cmd_pnl),
        ("positions", cmd_positions),
        ("cluster", cmd_cluster),
        ("score", cmd_score),
        ("rugcheck", cmd_rugcheck),
        ("accumulation", cmd_accumulation),
        ("wallets", cmd_wallets),
        ("walletfinder", cmd_walletfinder),
        ("bundles", cmd_bundles),
        ("backtest", cmd_backtest),
        ("blacklist", cmd_blacklist),
        ("whitelist", cmd_whitelist),
        ("pause", cmd_pause),
        ("resume", cmd_resume),
        ("threshold", cmd_threshold),
        ("sol", cmd_sol),
    ]

    for command, handler in handlers:
        _app.add_handler(CommandHandler(command, handler))

    return _app


async def run_command_bot():
    global _app
    _app = None
    app = await get_app()
    print("Command bot starting...")

    try:
        import requests as req
        token = TELEGRAM_BOT_TOKEN
        req.get(
            "https://api.telegram.org/bot" + token +
            "/deleteWebhook",
            timeout=10
        )
        print("Webhook cleared")
        await asyncio.sleep(3)

        await app.initialize()
        await app.start()
        await app.updater.start_polling(
            drop_pending_updates=True,
            allowed_updates=["message"]
        )
        print("Command bot ready")

        while True:
            await asyncio.sleep(1)

    except Exception as e:
        print("Command bot error: " + str(e))
        import traceback
        traceback.print_exc()