# ============================================
# SOLANA SCANNER - EXIT SIGNAL SYSTEM
# ============================================

import asyncio
import aiosqlite
import requests
from datetime import datetime
from database import DB_PATH

# ============================================
# EXIT LEVELS
# ============================================

EXIT_LEVELS = [
    {
        "level": 1,
        "multiplier": 2.0,
        "label": "LEVEL 1 - 2x SELL 25%",
        "action": "Sell 25% - lock profit, ride rest",
        "emoji": "2X HIT"
    },
    {
        "level": 2,
        "multiplier": 3.0,
        "label": "LEVEL 2 - 3x SELL 25%",
        "action": "Sell 25% - stop moved to +80%",
        "emoji": "3X HIT"
    },
    {
        "level": 3,
        "multiplier": 5.0,
        "label": "LEVEL 3 - 5x SELL 20%",
        "action": "Sell 20% - moon bag active",
        "emoji": "5X MOON"
    },
    {
        "level": 4,
        "multiplier": 10.0,
        "label": "LEVEL 4 - 10x SELL 15%",
        "action": "Sell 15% - let rest ride to 20x",
        "emoji": "10X INSANE"
    },
    {
        "level": 5,
        "multiplier": 20.0,
        "label": "LEVEL 5 - 20x SELL 15%",
        "action": "Sell 15% - pure moon bag",
        "emoji": "20X LEGENDARY"
    }
]

# Stop loss threshold
STOP_LOSS_PCT = -30     # Alert if down 30% from entry
DISTRIBUTION_DROP = 20  # Alert if drops 20% from peak


# ============================================
# INITIALIZE EXIT TRACKING TABLE
# ============================================

async def init_exit_tracking():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS exit_tracking (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                token_name TEXT,
                symbol TEXT,
                entry_price REAL,
                entry_market_cap REAL,
                peak_price REAL,
                peak_market_cap REAL,
                current_price REAL,
                token_type TEXT,
                alerted_at TEXT,
                level1_hit INTEGER DEFAULT 0,
                level2_hit INTEGER DEFAULT 0,
                level3_hit INTEGER DEFAULT 0,
                level4_hit INTEGER DEFAULT 0,
                stop_loss_hit INTEGER DEFAULT 0,
                distribution_warned INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                last_checked TEXT
            )
        ''')
        await db.commit()
        print("Exit tracking initialized")


# ============================================
# ADD TOKEN TO EXIT TRACKING
# ============================================

async def add_to_exit_tracking(
    token_address: str,
    token_name: str,
    symbol: str,
    entry_price: float,
    entry_market_cap: float,
    token_type: str
):
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            INSERT OR IGNORE INTO exit_tracking
            (token_address, token_name, symbol, entry_price,
             entry_market_cap, peak_price, peak_market_cap,
             current_price, token_type, alerted_at, last_checked)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            token_address,
            token_name,
            symbol,
            entry_price,
            entry_market_cap,
            entry_price,
            entry_market_cap,
            entry_price,
            token_type,
            datetime.now().isoformat(),
            datetime.now().isoformat()
        ))
        await db.commit()
        print("Added to exit tracking: " + symbol)


# ============================================
# GET CURRENT PRICE
# ============================================

def get_current_price(token_address: str) -> tuple:
    try:
        url = "https://api.dexscreener.com/latest/dex/tokens/" + token_address
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return 0, 0, 0

        pairs = response.json().get("pairs", [])
        if not pairs:
            return 0, 0, 0

        pair = max(
            pairs,
            key=lambda x: float(x.get("liquidity", {}).get("usd", 0))
        )

        price = float(pair.get("priceUsd", 0))
        market_cap = float(pair.get("marketCap", 0))
        liquidity = float(pair.get("liquidity", {}).get("usd", 0))

        return price, market_cap, liquidity

    except Exception as e:
        print("Price fetch error: " + str(e))
        return 0, 0, 0


# ============================================
# FORMAT EXIT ALERT
# ============================================

def format_exit_alert(
    token_name: str,
    symbol: str,
    token_address: str,
    entry_price: float,
    current_price: float,
    entry_mc: float,
    current_mc: float,
    roi: float,
    level: dict,
    peak_roi: float = 0
) -> str:
    dex_url = "https://dexscreener.com/solana/" + token_address

    lines = [
        "--- " + level["emoji"] + " EXIT SIGNAL ---",
        "",
        token_name + " ($" + symbol + ")",
        level["label"],
        "",
        "Entry MC: $" + "{:,.0f}".format(entry_mc),
        "Current MC: $" + "{:,.0f}".format(current_mc),
        "ROI: +" + str(round(roi, 1)) + "%",
        "Multiplier: " + str(round(roi / 100 + 1, 2)) + "x",
        "",
        "ACTION: " + level["action"],
        "",
        "Remaining position still active",
        "Next target: " + get_next_target(level["level"]),
        "",
        "DEX: " + dex_url,
        "CA: " + token_address,
    ]

    return "\n".join(lines)


def format_stop_loss_alert(
    token_name: str,
    symbol: str,
    token_address: str,
    entry_mc: float,
    current_mc: float,
    roi: float
) -> str:
    dex_url = "https://dexscreener.com/solana/" + token_address

    lines = [
        "--- STOP LOSS ALERT ---",
        "",
        token_name + " ($" + symbol + ")",
        "",
        "Entry MC: $" + "{:,.0f}".format(entry_mc),
        "Current MC: $" + "{:,.0f}".format(current_mc),
        "Loss: " + str(round(roi, 1)) + "%",
        "",
        "ACTION: Consider cutting losses",
        "Token is down " + str(abs(round(roi, 1))) + "% from entry",
        "",
        "DEX: " + dex_url,
        "CA: " + token_address,
    ]

    return "\n".join(lines)


def format_distribution_alert(
    token_name: str,
    symbol: str,
    token_address: str,
    peak_mc: float,
    current_mc: float,
    drop_pct: float
) -> str:
    dex_url = "https://dexscreener.com/solana/" + token_address

    lines = [
        "--- DISTRIBUTION WARNING ---",
        "",
        token_name + " ($" + symbol + ")",
        "",
        "Peak MC: $" + "{:,.0f}".format(peak_mc),
        "Current MC: $" + "{:,.0f}".format(current_mc),
        "Drop from peak: -" + str(round(drop_pct, 1)) + "%",
        "",
        "WARNING: Token dropping from peak",
        "Smart money may be exiting",
        "Consider taking profit if not already",
        "",
        "DEX: " + dex_url,
        "CA: " + token_address,
    ]

    return "\n".join(lines)


def get_next_target(current_level: int) -> str:
    targets = {
        1: "2x - Take 30% more",
        2: "5x - Take 20% more",
        3: "10x - Free ride begins",
        4: "HODL - Full free ride"
    }
    return targets.get(current_level, "Monitor closely")


# ============================================
# CHECK EXIT CONDITIONS
# ============================================

async def check_exit_conditions(send_alert_func):
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute('''
                SELECT id, token_address, token_name, symbol,
                       entry_price, entry_market_cap, peak_price,
                       peak_market_cap, token_type,
                       level1_hit, level2_hit, level3_hit, level4_hit,
                       stop_loss_hit, distribution_warned
                FROM exit_tracking
                WHERE is_active = 1
            ''')
            tokens = await cursor.fetchall()

        if not tokens:
            return

        print("Checking exit conditions for " + str(len(tokens)) + " tokens...")

        for token in tokens:
            try:
                (id, address, name, symbol, entry_price, entry_mc,
                 peak_price, peak_mc, token_type,
                 l1, l2, l3, l4, stop_hit, dist_warned) = token

                if entry_price <= 0:
                    continue

                # Get current price
                current_price, current_mc, liquidity = get_current_price(address)
                if current_price <= 0:
                    continue

                # Calculate ROI
                roi = ((current_price - entry_price) / entry_price) * 100
                multiplier = current_price / entry_price

                # Update peak if higher
                new_peak_price = peak_price
                new_peak_mc = peak_mc
                if current_price > peak_price:
                    new_peak_price = current_price
                    new_peak_mc = current_mc

                # Check exit levels
                alerts_to_send = []

                # Level 1 - 50% gain
                if not l1 and multiplier >= EXIT_LEVELS[0]["multiplier"]:
                    alerts_to_send.append(("level1", EXIT_LEVELS[0]))

                # Level 2 - 2x
                if not l2 and multiplier >= EXIT_LEVELS[1]["multiplier"]:
                    alerts_to_send.append(("level2", EXIT_LEVELS[1]))

                # Level 3 - 5x
                if not l3 and multiplier >= EXIT_LEVELS[2]["multiplier"]:
                    alerts_to_send.append(("level3", EXIT_LEVELS[2]))

                # Level 4 - 10x
                if not l4 and multiplier >= EXIT_LEVELS[3]["multiplier"]:
                    alerts_to_send.append(("level4", EXIT_LEVELS[3]))

                # Send exit level alerts
                for level_key, level_data in alerts_to_send:
                    message = format_exit_alert(
                        token_name=name,
                        symbol=symbol,
                        token_address=address,
                        entry_price=entry_price,
                        current_price=current_price,
                        entry_mc=entry_mc,
                        current_mc=current_mc,
                        roi=roi,
                        level=level_data,
                        peak_roi=((new_peak_price - entry_price) / entry_price) * 100
                    )
                    await send_alert_func(message)
                    print("Exit signal sent: " + symbol + " " + level_data["label"])

                # Check stop loss
                # For momentum tokens give more time before stop loss
                # Data shows some tokens down at 1hr but up 200%+ at 4hr
                token_type_val = token_type or "graduation"
                stop_loss_threshold = STOP_LOSS_PCT
                if token_type_val == "momentum":
                    stop_loss_threshold = -40  # Give momentum more room

                if not stop_hit and roi <= stop_loss_threshold:
                    message = format_stop_loss_alert(
                        token_name=name,
                        symbol=symbol,
                        token_address=address,
                        entry_mc=entry_mc,
                        current_mc=current_mc,
                        roi=roi
                    )
                    await send_alert_func(message)
                    print("Stop loss alert: " + symbol + " " + str(round(roi, 1)) + "%")

                # Check distribution warning
                if not dist_warned and new_peak_price > 0:
                    drop_from_peak = ((current_price - new_peak_price) / new_peak_price) * 100
                    if drop_from_peak <= -DISTRIBUTION_DROP and roi > 0:
                        message = format_distribution_alert(
                            token_name=name,
                            symbol=symbol,
                            token_address=address,
                            peak_mc=new_peak_mc,
                            current_mc=current_mc,
                            drop_pct=abs(drop_from_peak)
                        )
                        await send_alert_func(message)
                        print("Distribution warning: " + symbol)

                # Update database
                async with aiosqlite.connect(DB_PATH, timeout=60) as db:
                    await db.execute('''
                        UPDATE exit_tracking SET
                            current_price = ?,
                            peak_price = ?,
                            peak_market_cap = ?,
                            level1_hit = CASE WHEN ? THEN 1 ELSE level1_hit END,
                            level2_hit = CASE WHEN ? THEN 1 ELSE level2_hit END,
                            level3_hit = CASE WHEN ? THEN 1 ELSE level3_hit END,
                            level4_hit = CASE WHEN ? THEN 1 ELSE level4_hit END,
                            stop_loss_hit = CASE WHEN ? THEN 1 ELSE stop_loss_hit END,
                            distribution_warned = CASE WHEN ? THEN 1 ELSE distribution_warned END,
                            last_checked = ?
                        WHERE id = ?
                    ''', (
                        current_price,
                        new_peak_price,
                        new_peak_mc,
                        len([x for x in alerts_to_send if x[0] == "level1"]) > 0,
                        len([x for x in alerts_to_send if x[0] == "level2"]) > 0,
                        len([x for x in alerts_to_send if x[0] == "level3"]) > 0,
                        len([x for x in alerts_to_send if x[0] == "level4"]) > 0,
                        roi <= stop_loss_threshold,
                        new_peak_price > 0 and ((current_price - new_peak_price) / new_peak_price) * 100 <= -DISTRIBUTION_DROP and roi > 0,
                        datetime.now().isoformat(),
                        id
                    ))
                    await db.commit()

                # Deactivate if level 4 hit and dropping or liquidity gone
                if l4 and liquidity < 5000:
                    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
                        await db.execute(
                            'UPDATE exit_tracking SET is_active = 0 WHERE id = ?',
                            (id,)
                        )
                        await db.commit()
                    print("Deactivated tracking: " + symbol + " liquidity gone")

            except Exception as e:
                print("Exit check error for token: " + str(e))
                continue

    except Exception as e:
        print("Exit conditions check error: " + str(e))


# ============================================
# EXIT TRACKER LOOP
# ============================================

async def run_exit_tracker(send_alert_func):
    await init_exit_tracking()
    print("Exit signal system started")
    print("Monitoring exit levels: 1.5x | 2x | 5x | 10x")
    print("Stop loss threshold: -" + str(STOP_LOSS_PCT) + "%")
    print("Distribution warning: -" + str(DISTRIBUTION_DROP) + "% from peak")

    while True:
        try:
            await check_exit_conditions(send_alert_func)
        except Exception as e:
            print("Exit tracker error: " + str(e))
        await asyncio.sleep(60)
# ============================================
# RUG VELOCITY DETECTION
# ============================================

RUG_VELOCITY_THRESHOLD = -30    # 30% drop = rug alert
RUG_VELOCITY_WINDOW = 15        # Within 15 minutes of alert

async def check_rug_velocity(token, current_price, send_alert_func):
    try:
        entry_price = token.get("entry_price", 0)
        added_at = token.get("added_at", "")
        symbol = token.get("symbol", "???")
        token_address = token.get("token_address", "")

        if not entry_price or not added_at:
            return False

        # Check if within velocity window
        added_time = datetime.fromisoformat(added_at)
        minutes_since_alert = (
            datetime.now() - added_time
        ).total_seconds() / 60

        if minutes_since_alert > RUG_VELOCITY_WINDOW:
            return False

        # Calculate current ROI
        roi = (current_price - entry_price) / entry_price * 100

        if roi <= RUG_VELOCITY_THRESHOLD:
            print(
                "RUG VELOCITY DETECTED: " + symbol +
                " " + str(round(roi, 1)) + "% in " +
                str(round(minutes_since_alert, 1)) + " mins"
            )
            await send_alert_func(
                "--- RUG VELOCITY ALERT ---\n\n"
                "Token: " + symbol + "\n"
                "Drop: " + str(round(roi, 1)) + "% in " +
                str(round(minutes_since_alert, 1)) + " mins\n"
                "CA: " + token_address + "\n\n"
                "EMERGENCY EXIT SIGNAL\n"
                "Sell immediately if holding"
            )
            return True

        return False

    except Exception as e:
        print("Rug velocity error: " + str(e))
        return False

if __name__ == "__main__":
    print("Exit signal system loaded")
    print("Exit levels:")
    for level in EXIT_LEVELS:
        print("  " + level["label"] + " at " + str(level["multiplier"]) + "x")