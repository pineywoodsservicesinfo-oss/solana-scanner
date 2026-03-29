# ============================================
# SOLANA SCANNER - PERFORMANCE TRACKER
# ============================================

import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import asyncio
import requests
from datetime import datetime, timedelta
from database import DB_PATH


# ---- SAVE ALERT FOR TRACKING ----
async def save_alert_for_tracking(token_address: str, token_name: str,
                                   symbol: str, score: int,
                                   market_cap: float, price_usd: float,
                                   token_type: str,
                                   liquidity_usd: float = 0,
                                   buy_ratio: float = 0,
                                   volume_1hr: float = 0,
                                   smart_money_tier: str = "",
                                   smart_money_count: int = 0,
                                   **kwargs):
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            await db.execute('''
                CREATE TABLE IF NOT EXISTS performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_address TEXT,
                    token_name TEXT,
                    symbol TEXT,
                    score INTEGER,
                    market_cap_at_alert REAL,
                    price_at_alert REAL,
                    liquidity_at_alert REAL DEFAULT 0,
                    buy_ratio_at_alert REAL DEFAULT 0,
                    volume_1hr_at_alert REAL DEFAULT 0,
                    market_cap_1hr REAL DEFAULT 0,
                    market_cap_4hr REAL DEFAULT 0,
                    market_cap_24hr REAL DEFAULT 0,
                    roi_1hr REAL DEFAULT 0,
                    roi_4hr REAL DEFAULT 0,
                    roi_24hr REAL DEFAULT 0,
                    token_type TEXT,
                    alerted_at TEXT,
                    checked_1hr INTEGER DEFAULT 0,
                    checked_4hr INTEGER DEFAULT 0,
                    checked_24hr INTEGER DEFAULT 0,
                    result TEXT DEFAULT "pending"
                )
            ''')

            # Check if already tracked recently
            cursor = await db.execute('''
                SELECT id FROM performance
                WHERE token_address = ?
                AND alerted_at > datetime("now", "-6 hours")
            ''', (token_address,))
            existing = await cursor.fetchone()

            if existing:
                print("Already tracked recently: " + symbol)
                return

            hour_of_day = datetime.now().hour
            liq_mc_ratio = round(liquidity_usd / market_cap, 4) if market_cap > 0 else 0
            vol_liq_ratio = round(volume_1hr / liquidity_usd, 4) if liquidity_usd > 0 else 0
            await enqueue_write_sync('''
                INSERT INTO performance
                (token_address, token_name, symbol, score,
                market_cap_at_alert, price_at_alert,
                token_type, alerted_at,
                liquidity_at_alert, buy_ratio_at_alert,
                volume_1hr_at_alert,
                smart_money_tier, smart_money_count,
                hour_of_day, liquidity_mc_ratio, volume_liq_ratio)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                token_address,
                token_name,
                symbol,
                score,
                market_cap,
                price_usd,
                token_type,
                datetime.now().isoformat(),
                liquidity_usd,
                buy_ratio,
                volume_1hr,
                smart_money_tier,
                smart_money_count,
                hour_of_day,
                liq_mc_ratio,
                vol_liq_ratio
            ))
            print("Performance tracking saved: " + symbol)

    except Exception as e:
        print("Performance tracking ERROR: " + str(e))
        import traceback
        traceback.print_exc()


# ---- FETCH CURRENT PRICE FROM DEX SCREENER ----
def get_current_price(token_address: str) -> tuple:
    try:
        url = "https://api.dexscreener.com/latest/dex/tokens/" + token_address
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return 0, 0

        data = response.json()
        pairs = data.get("pairs", [])
        if not pairs:
            return 0, 0

        pair = max(pairs, key=lambda x: float(x.get("liquidity", {}).get("usd", 0)))
        price = float(pair.get("priceUsd", 0))
        market_cap = float(pair.get("marketCap", 0))
        return price, market_cap

    except Exception as e:
        print("Price fetch error: " + str(e))
        return 0, 0


# ---- FETCH REAL SOL PRICE ----
def get_sol_price() -> float:
    try:
        url = "https://api.dexscreener.com/latest/dex/tokens/So11111111111111111111111111111111111111112"
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return 80

        data = response.json()
        pairs = data.get("pairs", [])
        if not pairs:
            return 80

        # Get USDC or USDT pair
        for pair in pairs:
            quote = pair.get("quoteToken", {}).get("symbol", "")
            if quote in ["USDC", "USDT"]:
                price = float(pair.get("priceNative", 80))
                return price

        return 80

    except Exception as e:
        print("SOL price fetch error: " + str(e))
        return 80


# ---- CHECK AND UPDATE PERFORMANCE ----
async def update_performance():
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            await db.execute('''
                CREATE TABLE IF NOT EXISTS performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_address TEXT,
                    token_name TEXT,
                    symbol TEXT,
                    score INTEGER,
                    market_cap_at_alert REAL,
                    price_at_alert REAL,
                    market_cap_1hr REAL DEFAULT 0,
                    market_cap_4hr REAL DEFAULT 0,
                    market_cap_24hr REAL DEFAULT 0,
                    roi_1hr REAL DEFAULT 0,
                    roi_4hr REAL DEFAULT 0,
                    roi_24hr REAL DEFAULT 0,
                    token_type TEXT,
                    alerted_at TEXT,
                    checked_1hr INTEGER DEFAULT 0,
                    checked_4hr INTEGER DEFAULT 0,
                    checked_24hr INTEGER DEFAULT 0,
                    result TEXT DEFAULT "pending"
                )
            ''')

            now = datetime.now()

            # Get all pending alerts
            cursor = await db.execute('''
                SELECT id, token_address, token_name, symbol, 
                       price_at_alert, market_cap_at_alert, alerted_at,
                       checked_1hr, checked_4hr, checked_24hr
                FROM performance
                WHERE result = "pending"
            ''')
            rows = await cursor.fetchall()

            for row in rows:
                id, address, name, symbol, entry_price, entry_mc, alerted_at_str, c1, c4, c24 = row
                
                try:
                    alerted_at = datetime.fromisoformat(alerted_at_str)
                except:
                    continue

                hours_since = (now - alerted_at).total_seconds() / 3600
                current_price, current_mc = get_current_price(address)

                if current_price <= 0 or entry_price <= 0:
                    continue

                roi = ((current_price - entry_price) / entry_price) * 100

                # Check 1hr
                if hours_since >= 1 and not c1:
                    await enqueue_write('''
                        UPDATE performance SET 
                        roi_1hr = ?, market_cap_1hr = ?, checked_1hr = 1
                        WHERE id = ?
                    ''', (roi, current_mc, id))
                    print("1hr check " + symbol + ": " + str(round(roi, 1)) + "%")
                # Only record losses that just happened - not historical data
                # Check if this token was alerted in the last 2 hours
                alerted_recently = False
                try:
                    from datetime import timedelta
                    two_hours_ago = (
                        datetime.now() - timedelta(hours=2)
                    ).isoformat()
                    cursor2 = await db.execute('''
                        SELECT alerted_at FROM performance
                        WHERE id = ?
                        AND alerted_at > ?
                    ''', (id, two_hours_ago))
                    recent = await cursor2.fetchone()
                    alerted_recently = bool(recent)
                except:
                    pass

                if roi <= -40 and alerted_recently:
                    from rug_cluster import record_loss
                    record_loss(symbol, roi)
                    print(
                        "CLUSTER: Recorded fresh loss " + symbol +
                        " " + str(round(roi, 1)) + "%"
        )

                # Check 4hr
                if hours_since >= 4 and not c4:
                    await enqueue_write('''
                        UPDATE performance SET 
                        roi_4hr = ?, market_cap_4hr = ?, checked_4hr = 1
                        WHERE id = ?
                    ''', (roi, current_mc, id))
                    print("4hr check " + symbol + ": " + str(round(roi, 1)) + "%")
                    # FIXED: wallet outcomes at 4hr - tokens need time to play out
                    try:
                        from database import update_wallet_outcome
                        cursor_eb = await db.execute(
                            "SELECT wallet_address FROM token_early_buyers WHERE token_address = ?",
                            (address,)
                        )
                        early_buyers = await cursor_eb.fetchall()
                        outcome = "win" if roi >= 30 else "loss"
                        for eb in early_buyers:
                            await update_wallet_outcome(eb[0], outcome, roi)
                        if early_buyers:
                            print(f"Wallet 4hr outcomes: {len(early_buyers)} wallets | {outcome} ({roi:.1f}%) | {symbol}")
                    except Exception as we:
                        print(f"Wallet outcome error: {we}")

                # Check 24hr and finalize
                if hours_since >= 24 and not c24:
                    result = "win" if roi > 20 else "loss" if roi < -20 else "neutral"
                    await db.execute('''
                        UPDATE performance SET 
                        roi_24hr = ?, market_cap_24hr = ?, 
                        checked_24hr = 1, result = ?
                        WHERE id = ?
                    ''', (roi, current_mc, result, id))
                    print("24hr FINAL " + symbol + ": " + str(round(roi, 1)) + "% - " + result)


    except Exception as e:
        print("Performance update error: " + str(e))


# ---- GET PERFORMANCE STATS ----
async def get_performance_stats() -> dict:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            await db.execute('''
                CREATE TABLE IF NOT EXISTS performance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_address TEXT,
                    token_name TEXT,
                    symbol TEXT,
                    score INTEGER,
                    market_cap_at_alert REAL,
                    price_at_alert REAL,
                    market_cap_1hr REAL DEFAULT 0,
                    market_cap_4hr REAL DEFAULT 0,
                    market_cap_24hr REAL DEFAULT 0,
                    roi_1hr REAL DEFAULT 0,
                    roi_4hr REAL DEFAULT 0,
                    roi_24hr REAL DEFAULT 0,
                    token_type TEXT,
                    alerted_at TEXT,
                    checked_1hr INTEGER DEFAULT 0,
                    checked_4hr INTEGER DEFAULT 0,
                    checked_24hr INTEGER DEFAULT 0,
                    result TEXT DEFAULT "pending"
                )
            ''')

            # Total alerts
            cursor = await db.execute('SELECT COUNT(*) FROM performance')
            total = (await cursor.fetchone())[0]

            # Wins losses
            cursor = await db.execute('SELECT COUNT(*) FROM performance WHERE result = "win"')
            wins = (await cursor.fetchone())[0]

            cursor = await db.execute('SELECT COUNT(*) FROM performance WHERE result = "loss"')
            losses = (await cursor.fetchone())[0]

            # Average ROI
            cursor = await db.execute('SELECT AVG(roi_24hr) FROM performance WHERE checked_24hr = 1')
            avg_roi = (await cursor.fetchone())[0] or 0

            # Best call
            cursor = await db.execute('''
                SELECT symbol, roi_24hr, market_cap_at_alert 
                FROM performance 
                WHERE checked_24hr = 1
                ORDER BY roi_24hr DESC LIMIT 1
            ''')
            best = await cursor.fetchone()

            # Win rate
            completed = wins + losses
            win_rate = (wins / completed * 100) if completed > 0 else 0

            return {
                "total_alerts": total,
                "wins": wins,
                "losses": losses,
                "win_rate": round(win_rate, 1),
                "avg_roi_24hr": round(avg_roi, 1),
                "best_call": best
            }

    except Exception as e:
        print("Stats error: " + str(e))
        return {}


# ---- FORMAT STATS REPORT ----
async def format_stats_report() -> str:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("PRAGMA busy_timeout=30000")
            # Total alerts
            cursor = await db.execute('SELECT COUNT(*) FROM performance')
            total = (await cursor.fetchone())[0]

            if total == 0:
                return "No performance data yet"

            # 1hr checked results
            cursor = await db.execute('''
                SELECT COUNT(*), AVG(roi_1hr), MAX(roi_1hr), MIN(roi_1hr)
                FROM performance WHERE checked_1hr = 1
            ''')
            row = await cursor.fetchone()
            count_1hr = row[0] or 0
            avg_1hr = round(row[1] or 0, 1)
            best_1hr = round(row[2] or 0, 1)
            worst_1hr = round(row[3] or 0, 1)

            # 1hr wins and losses
            cursor = await db.execute('''
                SELECT COUNT(*) FROM performance
                WHERE checked_1hr = 1 AND roi_1hr > 20
            ''')
            wins_1hr = (await cursor.fetchone())[0]

            cursor = await db.execute('''
                SELECT COUNT(*) FROM performance
                WHERE checked_1hr = 1 AND roi_1hr < -20
            ''')
            losses_1hr = (await cursor.fetchone())[0]

            # 4hr checked results
            cursor = await db.execute('''
                SELECT COUNT(*), AVG(roi_4hr), MAX(roi_4hr), MIN(roi_4hr)
                FROM performance WHERE checked_4hr = 1
            ''')
            row = await cursor.fetchone()
            count_4hr = row[0] or 0
            avg_4hr = round(row[1] or 0, 1)
            best_4hr = round(row[2] or 0, 1)
            worst_4hr = round(row[3] or 0, 1)

            # 4hr wins and losses
            cursor = await db.execute('''
                SELECT COUNT(*) FROM performance
                WHERE checked_4hr = 1 AND roi_4hr > 50
            ''')
            wins_4hr = (await cursor.fetchone())[0]

            cursor = await db.execute('''
                SELECT COUNT(*) FROM performance
                WHERE checked_4hr = 1 AND roi_4hr < -30
            ''')
            losses_4hr = (await cursor.fetchone())[0]

            # 24hr results
            cursor = await db.execute('''
                SELECT COUNT(*), AVG(roi_24hr), MAX(roi_24hr), MIN(roi_24hr)
                FROM performance WHERE checked_24hr = 1
            ''')
            row = await cursor.fetchone()
            count_24hr = row[0] or 0
            avg_24hr = round(row[1] or 0, 1)
            best_24hr = round(row[2] or 0, 1)
            worst_24hr = round(row[3] or 0, 1)

            # Best calls at 1hr
            cursor = await db.execute('''
                SELECT symbol, roi_1hr, market_cap_at_alert, token_type
                FROM performance
                WHERE checked_1hr = 1
                ORDER BY roi_1hr DESC LIMIT 3
            ''')
            best_calls = await cursor.fetchall()

            # Worst calls at 1hr
            cursor = await db.execute('''
                SELECT symbol, roi_1hr, market_cap_at_alert, token_type
                FROM performance
                WHERE checked_1hr = 1
                ORDER BY roi_1hr ASC LIMIT 3
            ''')
            worst_calls = await cursor.fetchall()

            # Win rate at 1hr
            win_rate_1hr = round(
                wins_1hr / count_1hr * 100, 1
            ) if count_1hr > 0 else 0

            # Win rate at 4hr
            win_rate_4hr = round(
                wins_4hr / count_4hr * 100, 1
            ) if count_4hr > 0 else 0

            # By token type
            cursor = await db.execute('''
                SELECT token_type, COUNT(*), AVG(roi_1hr)
                FROM performance
                WHERE checked_1hr = 1
                GROUP BY token_type
            ''')
            by_type = await cursor.fetchall()

            lines = [
                "--- SCANNER PERFORMANCE REPORT ---",
                "Total alerts: " + str(total),
                "",
                "--- 1HR RESULTS (" + str(count_1hr) + " checked) ---",
                "Avg ROI: " + str(avg_1hr) + "%",
                "Best: +" + str(best_1hr) + "%",
                "Worst: " + str(worst_1hr) + "%",
                "Wins (+20%): " + str(wins_1hr),
                "Losses (-20%): " + str(losses_1hr),
                "Win rate: " + str(win_rate_1hr) + "%",
            ]

            if count_4hr > 0:
                lines += [
                    "",
                    "--- 4HR RESULTS (" + str(count_4hr) + " checked) ---",
                    "Avg ROI: " + str(avg_4hr) + "%",
                    "Best: +" + str(best_4hr) + "%",
                    "Worst: " + str(worst_4hr) + "%",
                    "Wins (+50%): " + str(wins_4hr),
                    "Losses (-30%): " + str(losses_4hr),
                    "Win rate: " + str(win_rate_4hr) + "%",
                ]

            if count_24hr > 0:
                lines += [
                    "",
                    "--- 24HR RESULTS (" + str(count_24hr) + " checked) ---",
                    "Avg ROI: " + str(avg_24hr) + "%",
                    "Best: +" + str(best_24hr) + "%",
                    "Worst: " + str(worst_24hr) + "%",
                ]

            if best_calls:
                lines.append("")
                lines.append("--- TOP CALLS (1HR) ---")
                for call in best_calls:
                    symbol, roi, mc, ttype = call
                    lines.append(
                        symbol + " " + "{:+.1f}".format(roi) + "%" +
                        " | $" + "{:,.0f}".format(mc) +
                        " | " + str(ttype)
                    )

            if worst_calls:
                lines.append("")
                lines.append("--- WORST CALLS (1HR) ---")
                for call in worst_calls:
                    symbol, roi, mc, ttype = call
                    lines.append(
                        symbol + " " + "{:+.1f}".format(roi) + "%" +
                        " | $" + "{:,.0f}".format(mc) +
                        " | " + str(ttype)
                    )

            if by_type:
                lines.append("")
                lines.append("--- BY TYPE (1HR AVG) ---")
                for row in by_type:
                    ttype, count, avg = row
                    lines.append(
                        str(ttype) + ": " + str(count) +
                        " calls | avg " + str(round(avg or 0, 1)) + "%"
                    )

            return "\n".join(lines)

    except Exception as e:
        print("Stats report error: " + str(e))
        return "Stats report error: " + str(e)

    return "\n".join(lines)


if __name__ == "__main__":
    asyncio.run(update_performance())
