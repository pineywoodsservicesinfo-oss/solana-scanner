# ============================================
# PINEY SNIPER - TELEGRAM AUTO POSTER
# Posts every trade to public channel
# Radical transparency - wins AND losses
# ============================================

import os
import asyncio
import sqlite3
import requests
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHANNEL = os.getenv("TELEGRAM_CHANNEL", "@piney_sniper")
DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")
SOLSCAN_URL = "https://solscan.io/tx/"
DEXSCREENER_URL = "https://dexscreener.com/solana/"

POSTER_ENABLED = bool(BOT_TOKEN)

def send_channel_message(text: str) -> bool:
    if not POSTER_ENABLED:
        print("TELEGRAM POSTER: Disabled - no bot token")
        return False
    try:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
        resp = requests.post(url, json={
            "chat_id": CHANNEL,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        }, timeout=15)
        if resp.status_code == 200:
            print("CHANNEL POST: Sent to " + CHANNEL)
            return True
        else:
            print("CHANNEL POST ERROR: " + str(resp.status_code) + " " + resp.text[:200])
            return False
    except Exception as e:
        print("CHANNEL POST ERROR: " + str(e))
        return False

def get_running_stats() -> dict:
    try:
        conn = sqlite3.connect(DB_PATH, timeout=60)
        r = conn.execute("""
            SELECT
                COUNT(*) as total,
                SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
                ROUND(SUM(profit_usd), 2) as pnl
            FROM sniper_trades
            WHERE status = 'closed' AND tokens_received > 0
        """).fetchone()
        conn.close()
        total, wins, pnl = r
        wr = (wins / total * 100) if total and total > 0 else 0
        return {"wr": wr, "total_pnl": pnl or 0, "total": total or 0, "wins": wins or 0}
    except:
        return {"wr": 0, "total_pnl": 0, "total": 0, "wins": 0}

def setup_poster_table():
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS channel_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_id INTEGER,
            post_type TEXT,
            message_text TEXT,
            posted_at TEXT,
            success INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()

def already_posted(trade_id: int, post_type: str) -> bool:
    try:
        conn = sqlite3.connect(DB_PATH, timeout=60)
        r = conn.execute("""
            SELECT id FROM channel_posts
            WHERE trade_id = ? AND post_type = ? AND success = 1
        """, (trade_id, post_type)).fetchone()
        conn.close()
        return r is not None
    except:
        return False

def record_post(trade_id: int, post_type: str, text: str, success: bool):
    try:
        conn = sqlite3.connect(DB_PATH, timeout=60)
        conn.execute("""
            INSERT INTO channel_posts (trade_id, post_type, message_text, posted_at, success)
            VALUES (?, ?, ?, datetime('now'), ?)
        """, (trade_id, post_type, text, 1 if success else 0))
        conn.commit()
        conn.close()
    except Exception as e:
        print("Record post error: " + str(e))

def format_win_post(trade: dict) -> str:
    symbol = trade.get("symbol", "???")
    roi = trade.get("roi_pct", 0)
    profit = trade.get("profit_usd", 0)
    entry_mc = trade.get("entry_mc", 0)
    exit_reason = (trade.get("exit_reason") or "").replace("_", " ").upper()
    tx_hash = trade.get("tx_hash", "")
    token_address = trade.get("token_address", "")
    stats = get_running_stats()

    msg = (
        f"🟢 <b>SNIPER WIN</b> | <b>${symbol}</b>\n\n"
        f"ROI: <b>+{roi:.1f}%</b>\n"
        f"PnL: <b>+${profit:.2f}</b>\n"
        f"Entry MC: ${entry_mc:,.0f}\n"
        f"Exit: {exit_reason}\n\n"
        f"📊 Running: {stats['wr']:.1f}% WR | "
        f"{'+' if stats['total_pnl'] >= 0 else ''}"
        f"${stats['total_pnl']:.2f} total\n"
        f"({stats['wins']}/{stats['total']} trades)\n\n"
    )
    if token_address:
        msg += f"📈 <a href='{DEXSCREENER_URL}{token_address}'>Chart</a>"
    if tx_hash:
        msg += f" | 🔗 <a href='{SOLSCAN_URL}{tx_hash}'>TX Proof</a>"
    msg += "\n\n#Solana #PineySniper"
    return msg

def format_loss_post(trade: dict) -> str:
    symbol = trade.get("symbol", "???")
    roi = trade.get("roi_pct", 0)
    profit = trade.get("profit_usd", 0)
    entry_mc = trade.get("entry_mc", 0)
    exit_reason = (trade.get("exit_reason") or "").replace("_", " ").upper()
    token_address = trade.get("token_address", "")
    stats = get_running_stats()

    msg = (
        f"🔴 <b>SNIPER LOSS</b> | <b>${symbol}</b>\n\n"
        f"ROI: <b>{roi:.1f}%</b>\n"
        f"PnL: <b>${profit:.2f}</b>\n"
        f"Entry MC: ${entry_mc:,.0f}\n"
        f"Exit: {exit_reason}\n\n"
        f"📊 Running: {stats['wr']:.1f}% WR | "
        f"{'+' if stats['total_pnl'] >= 0 else ''}"
        f"${stats['total_pnl']:.2f} total\n"
        f"({stats['wins']}/{stats['total']} trades)\n\n"
        f"<i>Losses are part of trading. Full transparency always.</i>\n\n"
    )
    if token_address:
        msg += f"📈 <a href='{DEXSCREENER_URL}{token_address}'>Chart</a>\n\n"
    msg += "#Solana #PineySniper"
    return msg

def format_daily_summary() -> str:
    conn = sqlite3.connect(DB_PATH, timeout=60)
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    r = conn.execute("""
        SELECT COUNT(*) as trades,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            SUM(CASE WHEN roi_pct <= 0 THEN 1 ELSE 0 END) as losses,
            ROUND(AVG(roi_pct), 1) as avg_roi,
            ROUND(SUM(profit_usd), 2) as pnl,
            MAX(roi_pct) as best,
            MIN(roi_pct) as worst
        FROM sniper_trades
        WHERE status = 'closed' AND tokens_received > 0
        AND DATE(closed_at) = ?
    """, (yesterday,)).fetchone()
    conn.close()
    if not r or not r[0]:
        return ""
    trades, wins, losses, avg_roi, pnl, best, worst = r
    wr = (wins / trades * 100) if trades > 0 else 0
    date_str = datetime.now(timezone.utc).strftime("%b %d")
    emoji = "📈" if pnl >= 0 else "📉"
    return (
        f"{emoji} <b>DAILY REPORT</b> | {date_str}\n\n"
        f"Trades: {trades} | {wins}W / {losses}L\n"
        f"Win Rate: <b>{wr:.1f}%</b>\n"
        f"PnL: <b>{'+' if pnl >= 0 else ''}${pnl:.2f}</b>\n"
        f"Avg ROI: {'+' if avg_roi >= 0 else ''}{avg_roi:.1f}%\n"
        f"Best: +{best:.1f}% | Worst: {worst:.1f}%\n\n"
        f"All trades verified on-chain ✅\n"
        f"#Solana #PineySniper #AlgoTrading"
    )

def format_weekly_summary() -> str:
    conn = sqlite3.connect(DB_PATH, timeout=60)
    r = conn.execute("""
        SELECT COUNT(*) as trades,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            ROUND(AVG(roi_pct), 1) as avg_roi,
            ROUND(SUM(profit_usd), 2) as pnl,
            MAX(roi_pct) as best,
            MIN(roi_pct) as worst
        FROM sniper_trades
        WHERE status = 'closed' AND tokens_received > 0
        AND closed_at > datetime('now', '-7 days')
    """).fetchone()
    conn.close()
    if not r or not r[0]:
        return ""
    trades, wins, avg_roi, pnl, best, worst = r
    wr = (wins / trades * 100) if trades > 0 else 0
    week = datetime.now(timezone.utc).strftime("Week %W")
    emoji = "📈" if pnl >= 0 else "📉"
    return (
        f"{emoji} <b>WEEKLY REPORT</b> | {week}\n\n"
        f"Trades: {trades} | WR: <b>{wr:.1f}%</b>\n"
        f"Total PnL: <b>{'+' if pnl >= 0 else ''}${pnl:.2f}</b>\n"
        f"Avg ROI: {'+' if avg_roi >= 0 else ''}{avg_roi:.1f}%\n"
        f"Best: +{best:.1f}% | Worst: {worst:.1f}%\n\n"
        f"Fully automated Solana sniper\n"
        f"Every trade posted in real time ✅\n\n"
        f"#Solana #PineySniper #CryptoTrading"
    )

def format_monthly_summary() -> str:
    conn = sqlite3.connect(DB_PATH, timeout=60)
    r = conn.execute("""
        SELECT COUNT(*) as trades,
            SUM(CASE WHEN roi_pct > 0 THEN 1 ELSE 0 END) as wins,
            ROUND(AVG(roi_pct), 1) as avg_roi,
            ROUND(SUM(profit_usd), 2) as pnl,
            MAX(roi_pct) as best,
            MIN(roi_pct) as worst
        FROM sniper_trades
        WHERE status = 'closed' AND tokens_received > 0
        AND strftime('%Y-%m', closed_at) = strftime('%Y-%m', 'now')
    """).fetchone()
    conn.close()
    if not r or not r[0]:
        return ""
    trades, wins, avg_roi, pnl, best, worst = r
    wr = (wins / trades * 100) if trades > 0 else 0
    month = datetime.now(timezone.utc).strftime("%B %Y")
    emoji = "🚀" if pnl >= 0 else "📉"
    return (
        f"{emoji} <b>MONTHLY REPORT</b> | {month}\n\n"
        f"Total Trades: {trades}\n"
        f"Win Rate: <b>{wr:.1f}%</b>\n"
        f"Total PnL: <b>{'+' if pnl >= 0 else ''}${pnl:.2f}</b>\n"
        f"Avg ROI: {'+' if avg_roi >= 0 else ''}{avg_roi:.1f}%\n"
        f"Best: +{best:.1f}% | Worst: {worst:.1f}%\n\n"
        f"Fully automated | 100% transparent\n"
        f"Every trade verified on-chain ✅\n\n"
        f"#Solana #PineySniper #AlgoTrading"
    )

async def post_trade_result(trade_id: int, roi_pct: float, trade_data: dict = None):
    try:
        if already_posted(trade_id, "trade"):
            return
        if trade_data is None:
            conn = sqlite3.connect(DB_PATH, timeout=60)
            r = conn.execute("""
                SELECT id, symbol, token_address, token_type,
                       roi_pct, profit_usd, entry_mc,
                       exit_reason, tx_hash
                FROM sniper_trades WHERE id = ?
            """, (trade_id,)).fetchone()
            conn.close()
            if not r:
                return
            trade_data = {
                "id": r[0], "symbol": r[1], "token_address": r[2],
                "token_type": r[3], "roi_pct": r[4], "profit_usd": r[5],
                "entry_mc": r[6], "exit_reason": r[7], "tx_hash": r[8]
            }
        text = format_win_post(trade_data) if roi_pct > 0 else format_loss_post(trade_data)
        await asyncio.sleep(2)
        success = send_channel_message(text)
        record_post(trade_id, "trade", text, success)
    except Exception as e:
        print("post_trade_result error: " + str(e))

async def post_unposted_trades():
    try:
        conn = sqlite3.connect(DB_PATH, timeout=60)
        rows = conn.execute("""
            SELECT s.id, s.symbol, s.token_address, s.token_type,
                   s.roi_pct, s.profit_usd, s.entry_mc,
                   s.exit_reason, s.tx_hash
            FROM sniper_trades s
            LEFT JOIN channel_posts t ON s.id = t.trade_id
                AND t.post_type = 'trade' AND t.success = 1
            WHERE s.status = 'closed'
            AND s.tokens_received > 0
            AND s.roi_pct IS NOT NULL
            AND t.id IS NULL
            ORDER BY s.closed_at DESC
            LIMIT 5
        """).fetchall()
        conn.close()
        for row in rows:
            trade = {
                "id": row[0], "symbol": row[1], "token_address": row[2],
                "token_type": row[3], "roi_pct": row[4], "profit_usd": row[5],
                "entry_mc": row[6], "exit_reason": row[7], "tx_hash": row[8]
            }
            await post_trade_result(row[0], row[4], trade)
            await asyncio.sleep(5)
    except Exception as e:
        print("post_unposted error: " + str(e))

async def run_channel_poster():
    setup_poster_table()
    print("CHANNEL POSTER: Started → " + CHANNEL +
          (" (LIVE)" if POSTER_ENABLED else " (DISABLED)"))
    last_daily = None
    last_weekly = None
    last_monthly = None
    await post_unposted_trades()
    while True:
        try:
            now = datetime.now(timezone.utc)
            today = now.date()
            if now.hour == 0 and now.minute == 5:
                if last_daily != today:
                    text = format_daily_summary()
                    if text:
                        success = send_channel_message(text)
                        record_post(0, "daily_" + str(today), text, success)
                    last_daily = today
            if now.weekday() == 6 and now.hour == 0 and now.minute == 10:
                week = now.strftime("%Y-W%W")
                if last_weekly != week:
                    text = format_weekly_summary()
                    if text:
                        success = send_channel_message(text)
                        record_post(0, "weekly_" + week, text, success)
                    last_weekly = week
            if now.day == 1 and now.hour == 0 and now.minute == 15:
                month = now.strftime("%Y-%m")
                if last_monthly != month:
                    text = format_monthly_summary()
                    if text:
                        success = send_channel_message(text)
                        record_post(0, "monthly_" + month, text, success)
                    last_monthly = month
            await post_unposted_trades()
            await asyncio.sleep(30)
        except Exception as e:
            print("Channel poster loop error: " + str(e))
            await asyncio.sleep(60)

if __name__ == "__main__":
    setup_poster_table()
    print("Testing channel poster...")
    print("Bot enabled:", POSTER_ENABLED)
    print("Channel:", CHANNEL)
    print("\nSample WIN post:")
    print(format_win_post({
        "symbol": "SAD", "roi_pct": 81.6, "profit_usd": 2.45,
        "entry_mc": 32042, "exit_reason": "atr_trailing_stop",
        "tx_hash": "abc123", "token_address": "xyz789"
    }))
    print("\nSend test message to channel? (y/n): ", end="")
    if input().strip().lower() == "y":
        result = send_channel_message(
            "🤖 <b>Piney Sniper</b> is now live!\n\n"
            "Every trade will be posted here automatically.\n"
            "Wins AND losses — full transparency.\n\n"
            "#Solana #PineySniper"
        )
        print("Result:", result)
