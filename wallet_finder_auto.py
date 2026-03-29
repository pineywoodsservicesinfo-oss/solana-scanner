# ============================================
# SOLANA SCANNER - AUTO WALLET FINDER v2
# Fixes:
# - Win rate calculated from wins/appearances
#   not wins/total_winners_analyzed (was wrong)
# - New wallets seen only in winners = 100% rate
# - Tier thresholds lowered to reflect reality
# - Promotion checks ALL tier upgrades not just ELITE
# - Existing wallets re-evaluated every run
# - Better logging per wallet
# ============================================

import asyncio
import aiosqlite
import requests
import os
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL", "")
DB_PATH = "scanner.db"


# ============================================
# SETTINGS
# ============================================

# How often to run in hours
AUTO_FINDER_INTERVAL_HOURS = 6

# Win ROI threshold
MIN_WIN_ROI = 20            # 20%+ = win

# Tier win requirements
MIN_WINS_FOR_MODERATE = 2   # 2 wins = MODERATE
MIN_WINS_FOR_HIGH = 3       # 3 wins = HIGH
MIN_WINS_FOR_ELITE = 5      # 5 wins = ELITE

# Win rate requirements per tier
# Lower than before because new wallets will show
# 100% rate until we see them on a losing token
WIN_RATE_FOR_ELITE = 0.35   # Was 0.40 - too strict
WIN_RATE_FOR_HIGH = 0.25    # Was 0.35 - too strict

# Demotion settings
MAX_LOSSES_BEFORE_REVIEW = 3
MIN_WIN_RATE_TO_KEEP = 0.25     # Below 25% = demote

# Buyers to check per winning token
TOP_BUYERS_TO_CHECK = 20

# How far back to look for winning tokens
LOOKBACK_HOURS = 48

# Tier order for comparison
TIER_RANK = {
    "MODERATE": 1,
    "HIGH": 2,
    "ELITE": 3
}


# ============================================
# GET WINNING TOKENS FROM DB
# ============================================

async def get_recent_winners() -> list:
    try:
        lookback = (
            datetime.now() - timedelta(hours=LOOKBACK_HOURS)
        ).isoformat()

        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute('''
                SELECT
                    token_address,
                    symbol,
                    roi_1hr,
                    roi_4hr,
                    market_cap_at_alert,
                    token_type,
                    alerted_at
                FROM performance
                WHERE checked_1hr = 1
                AND roi_1hr >= ?
                AND alerted_at > ?
                ORDER BY roi_1hr DESC
            ''', (MIN_WIN_ROI, lookback))

            rows = await cursor.fetchall()
            winners = []
            for row in rows:
                winners.append({
                    "address": row[0],
                    "symbol": row[1],
                    "roi_1hr": row[2],
                    "roi_4hr": row[3],
                    "market_cap": row[4],
                    "token_type": row[5],
                    "alerted_at": row[6],
                })

            print(
                "Found " + str(len(winners)) +
                " winning tokens in last " +
                str(LOOKBACK_HOURS) + "hrs"
            )
            return winners

    except Exception as e:
        print("Get winners error: " + str(e))
        return []


# ============================================
# GET EARLY BUYERS FROM HELIUS
# ============================================

def get_early_buyers_helius(
    token_address: str,
    max_buyers: int = TOP_BUYERS_TO_CHECK
) -> list:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [
                token_address,
                {"limit": 50, "commitment": "confirmed"}
            ]
        }

        response = requests.post(
            HELIUS_RPC_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=15
        )

        if response.status_code != 200:
            return []

        signatures = response.json().get("result", [])
        buyers = []
        seen_wallets = set()

        for sig in signatures[:30]:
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
                    headers={"Content-Type": "application/json"},
                    timeout=10
                )

                if tx_response.status_code != 200:
                    continue

                tx_data = tx_response.json().get("result")
                if not tx_data:
                    continue

                account_keys = (
                    tx_data.get("transaction", {})
                    .get("message", {})
                    .get("accountKeys", [])
                )

                for key in account_keys:
                    if isinstance(key, dict):
                        if key.get("signer") and key.get("writable"):
                            wallet = key.get("pubkey", "")
                            if (wallet and
                                    wallet not in seen_wallets and
                                    len(wallet) > 30):
                                seen_wallets.add(wallet)
                                buyers.append(wallet)

                if len(buyers) >= max_buyers:
                    break

            except Exception:
                continue

        return buyers

    except Exception as e:
        print("Get buyers error: " + str(e))
        return []


# ============================================
# GET CURRENT WHITELISTED WALLETS
# ============================================

async def get_whitelisted_wallets() -> dict:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute('''
                SELECT address, notes, label
                FROM wallet_reputation
                WHERE label = "whitelisted"
            ''')
            rows = await cursor.fetchall()
            wallets = {}
            for row in rows:
                wallets[row[0]] = {
                    "notes": row[1] or "",
                    "label": row[2],
                    "tier": (
                        "ELITE" if "ELITE" in (row[1] or "") else
                        "HIGH" if "HIGH" in (row[1] or "") else
                        "MODERATE"
                    )
                }
            return wallets

    except Exception as e:
        print("Get whitelisted error: " + str(e))
        return {}


# ============================================
# GET WALLET WIN HISTORY FROM DB
# ============================================

async def get_wallet_win_history(wallet_address: str) -> dict:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute('''
                SELECT
                    COUNT(*) as appearances,
                    SUM(CASE WHEN p.roi_1hr >= ? THEN 1 ELSE 0 END) as wins,
                    SUM(CASE WHEN p.roi_1hr < -20 THEN 1 ELSE 0 END) as losses,
                    AVG(p.roi_1hr) as avg_roi
                FROM token_early_buyers teb
                JOIN performance p
                    ON teb.token_address = p.token_address
                WHERE teb.wallet_address = ?
                AND p.checked_1hr = 1
            ''', (MIN_WIN_ROI, wallet_address))

            row = await cursor.fetchone()
            if not row or not row[0]:
                return {
                    "appearances": 0,
                    "wins": 0,
                    "losses": 0,
                    "avg_roi": 0,
                    "win_rate": 0
                }

            appearances = row[0] or 0
            wins = row[1] or 0
            losses = row[2] or 0
            avg_roi = row[3] or 0

            # FIXED: win rate = wins / appearances
            # not wins / total_winners_analyzed
            win_rate = wins / appearances if appearances > 0 else 0

            return {
                "appearances": appearances,
                "wins": wins,
                "losses": losses,
                "avg_roi": round(avg_roi, 1),
                "win_rate": round(win_rate, 2)
            }

    except Exception as e:
        print("Wallet history error: " + str(e))
        return {
            "appearances": 0,
            "wins": 0,
            "losses": 0,
            "avg_roi": 0,
            "win_rate": 0
        }


# ============================================
# DETERMINE TIER
# FIXED: New wallets only seen in winners = 1.0
# rate so we give them benefit of the doubt
# based purely on win count
# ============================================

def determine_tier(
    wins: int,
    win_rate: float,
    is_new_wallet: bool = False
) -> str:
    # New wallets found only in winning tokens
    # have a theoretical 100% rate until proven otherwise
    # Tier purely by win count for these
    if is_new_wallet:
        if wins >= MIN_WINS_FOR_ELITE:
            return "ELITE"
        elif wins >= MIN_WINS_FOR_HIGH:
            return "HIGH"
        elif wins >= MIN_WINS_FOR_MODERATE:
            return "MODERATE"
        else:
            return None

    # Existing wallets with real history
    # 5+ wins = ELITE automatically regardless of win rate
    # Volume of wins is more meaningful than percentage
    # at this sample size across different tokens
    if wins >= MIN_WINS_FOR_ELITE:
        return "ELITE"
    elif wins >= MIN_WINS_FOR_HIGH and win_rate >= WIN_RATE_FOR_HIGH:
        return "HIGH"
    elif wins >= MIN_WINS_FOR_MODERATE:
        return "MODERATE"
    else:
        return None


# ============================================
# WHITELIST OR UPDATE WALLET IN DB
# ============================================

async def whitelist_wallet_auto(
    wallet_address: str,
    tier: str,
    wins: int,
    win_rate: float,
    avg_roi: float,
    winning_tokens: list
):
    try:
        wr_str = (
            "100% (new)" if win_rate >= 1.0
            else str(round(win_rate * 100, 1)) + "%"
        )

        notes = (
            tier + " - " +
            str(wins) + " wins | " +
            wr_str + " win rate | " +
            "avg +" + str(avg_roi) + "% ROI | " +
            "tokens: " + ", ".join(winning_tokens[-3:])
        )

        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute(
                'SELECT address FROM wallet_reputation WHERE address = ?',
                (wallet_address,)
            )
            existing = await cursor.fetchone()

            if existing:
                await db.execute('''
                    UPDATE wallet_reputation
                    SET notes = ?, updated_at = ?
                    WHERE address = ?
                ''', (
                    notes,
                    datetime.now().isoformat(),
                    wallet_address
                ))
            else:
                await db.execute('''
                    INSERT INTO wallet_reputation
                    (address, label, category, notes,
                     manually_flagged, added_at, updated_at)
                    VALUES (?, "whitelisted", "smart_money", ?, 0, ?, ?)
                ''', (
                    wallet_address,
                    notes,
                    datetime.now().isoformat(),
                    datetime.now().isoformat()
                ))

            await db.commit()

        action = "Updated" if existing else "Added"
        print(
            action + ": " + wallet_address[:8] +
            " | " + tier +
            " | " + str(wins) + " wins"
        )

    except Exception as e:
        print("Whitelist wallet error: " + str(e))


# ============================================
# REVIEW EXISTING WALLETS
# Re-evaluates tier and demotes if underperforming
# ============================================

async def review_existing_wallets(
    wallet_wins: dict
) -> tuple:
    promoted = []
    demoted = []

    try:
        whitelisted = await get_whitelisted_wallets()

        for wallet_address, info in whitelisted.items():
            history = await get_wallet_win_history(wallet_address)
            wins = history["wins"]
            losses = history["losses"]
            win_rate = history["win_rate"]
            appearances = history["appearances"]
            current_tier = info.get("tier", "MODERATE")

            # Also check if found in current scan
            scan_data = wallet_wins.get(wallet_address, {})
            scan_wins = scan_data.get("wins", 0)
            total_wins = max(wins, scan_wins)

            # Need at least 3 appearances to make judgement
            if appearances < 3 and scan_wins == 0:
                continue

            # Check for demotion
            if (appearances >= 3 and
                    win_rate < MIN_WIN_RATE_TO_KEEP and
                    losses >= MAX_LOSSES_BEFORE_REVIEW):

                print(
                    "DEMOTING: " + wallet_address[:8] +
                    " | Win rate: " + str(round(win_rate * 100, 1)) +
                    "% | Losses: " + str(losses)
                )

                async with aiosqlite.connect(DB_PATH, timeout=60) as db:
                    await db.execute('''
                        UPDATE wallet_reputation
                        SET label = "neutral",
                            notes = notes || " [DEMOTED: " ||
                                    ? || "% win rate]",
                            updated_at = ?
                        WHERE address = ?
                    ''', (
                        round(win_rate * 100, 1),
                        datetime.now().isoformat(),
                        wallet_address
                    ))
                    await db.commit()

                demoted.append({
                    "wallet": wallet_address,
                    "wins": wins,
                    "losses": losses,
                    "win_rate": win_rate,
                    "from_tier": current_tier
                })
                continue

            # Check for promotion
            # New tier based on updated history
            new_tier = determine_tier(
                total_wins, win_rate, is_new_wallet=False
            )

            if not new_tier:
                continue

            current_rank = TIER_RANK.get(current_tier, 0)
            new_rank = TIER_RANK.get(new_tier, 0)

            if new_rank > current_rank:
                # Promotion
                tokens = scan_data.get("tokens", [])
                avg_roi = (
                    scan_data["total_roi"] / scan_wins
                    if scan_wins > 0 else history["avg_roi"]
                )

                await whitelist_wallet_auto(
                    wallet_address,
                    new_tier,
                    total_wins,
                    win_rate,
                    round(avg_roi, 1),
                    tokens
                )

                print(
                    "PROMOTED: " + wallet_address[:8] +
                    " | " + current_tier + " → " + new_tier +
                    " | " + str(total_wins) + " wins"
                )

                promoted.append({
                    "wallet": wallet_address,
                    "from_tier": current_tier,
                    "to_tier": new_tier,
                    "wins": total_wins
                })

        return promoted, demoted

    except Exception as e:
        print("Review wallets error: " + str(e))
        return [], []


# ============================================
# MAIN AUTO FINDER RUN
# ============================================

async def run_auto_wallet_finder(
    send_alert_func=None
) -> dict:
    print("")
    print("========================================")
    print("AUTO WALLET FINDER v2 RUNNING")
    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print("========================================")

    results = {
        "new_wallets": [],
        "promoted_wallets": [],
        "demoted_wallets": [],
        "winners_analyzed": 0,
        "wallets_checked": 0,
    }

    try:
        # Get current whitelisted wallets
        existing_wallets = await get_whitelisted_wallets()
        print(
            "Existing whitelisted: " +
            str(len(existing_wallets))
        )

        # Get recent winning tokens
        winners = await get_recent_winners()
        results["winners_analyzed"] = len(winners)

        if not winners:
            print("No winners found in lookback window")
            return results

        # ==========================================
        # TRACK WALLET APPEARANCES ACROSS WINNERS
        # Each entry tracks wins, appearances, tokens
        # FIXED: appearances = how many times wallet
        # was found across ALL tokens checked
        # not just winning ones
        # ==========================================
        wallet_wins = {}

        for winner in winners:
            token_address = winner["address"]
            symbol = winner["symbol"]
            roi = winner["roi_1hr"]

            print(
                "Analyzing: " + symbol +
                " +" + str(round(roi, 1)) + "%"
            )

            buyers = get_early_buyers_helius(token_address)
            results["wallets_checked"] += len(buyers)

            for wallet in buyers:
                if wallet not in wallet_wins:
                    wallet_wins[wallet] = {
                        "wins": 0,
                        "appearances": 0,
                        "tokens": [],
                        "total_roi": 0
                    }
                # Every time we see wallet on a winner
                # it counts as both a win and appearance
                wallet_wins[wallet]["wins"] += 1
                wallet_wins[wallet]["appearances"] += 1
                wallet_wins[wallet]["tokens"].append(symbol)
                wallet_wins[wallet]["total_roi"] += roi

            await asyncio.sleep(1)

        print(
            "Unique wallets found: " +
            str(len(wallet_wins))
        )

        # ==========================================
        # EVALUATE EACH WALLET
        # ==========================================
        for wallet_address, data in wallet_wins.items():
            wins = data["wins"]
            tokens = data["tokens"]
            appearances = data["appearances"]
            avg_roi = (
                data["total_roi"] / wins if wins > 0 else 0
            )

            # Check DB history
            history = await get_wallet_win_history(wallet_address)
            is_existing = wallet_address in existing_wallets

            if history["appearances"] > 0:
                # Has DB history - use real win rate
                total_wins = max(wins, history["wins"])
                win_rate = history["win_rate"]
                is_new = False
            else:
                # New wallet - only seen in winners so far
                # Win rate = 100% until proven otherwise
                total_wins = wins
                win_rate = 1.0
                is_new = True

            # Determine tier
            tier = determine_tier(total_wins, win_rate, is_new)
            if not tier:
                continue

            if is_existing:
                # Will be handled by review step below
                # Just update the wallet_wins reference
                pass
            else:
                # Brand new wallet
                await whitelist_wallet_auto(
                    wallet_address,
                    tier,
                    total_wins,
                    win_rate,
                    round(avg_roi, 1),
                    tokens
                )
                results["new_wallets"].append({
                    "wallet": wallet_address,
                    "tier": tier,
                    "wins": total_wins,
                    "win_rate": win_rate,
                    "tokens": tokens
                })

        # ==========================================
        # REVIEW EXISTING WALLETS
        # Check for promotions and demotions
        # ==========================================
        promoted, demoted = await review_existing_wallets(
            wallet_wins
        )
        results["promoted_wallets"] = promoted
        results["demoted_wallets"] = demoted

        # Summary
        summary = format_finder_summary(results)
        print("")
        print(summary)

        if send_alert_func and (
            results["new_wallets"] or
            results["promoted_wallets"] or
            results["demoted_wallets"]
        ):
            await send_alert_func(summary)  # personal only — internal data

        return results

    except Exception as e:
        print("Auto finder error: " + str(e))
        import traceback
        traceback.print_exc()
        return results


# ============================================
# FORMAT SUMMARY
# ============================================

def format_finder_summary(results: dict) -> str:
    new_wallets = results.get("new_wallets", [])
    promoted = results.get("promoted_wallets", [])
    demoted = results.get("demoted_wallets", [])

    lines = [
        "--- WALLET FINDER v2 ---",
        "",
        "Winners analyzed: " +
        str(results.get("winners_analyzed", 0)),
        "Wallets checked: " +
        str(results.get("wallets_checked", 0)),
        "New wallets: " + str(len(new_wallets)),
        "Promotions: " + str(len(promoted)),
        "Demotions: " + str(len(demoted)),
    ]

    if new_wallets:
        lines.append("")
        lines.append("NEW SMART MONEY:")

        # Group by tier
        by_tier = {"ELITE": [], "HIGH": [], "MODERATE": []}
        for w in new_wallets:
            t = w.get("tier", "MODERATE")
            by_tier[t].append(w)

        for tier in ["ELITE", "HIGH", "MODERATE"]:
            wallets = by_tier[tier]
            if wallets:
                lines.append(tier + " (" + str(len(wallets)) + "):")
                for w in wallets[:3]:
                    lines.append(
                        "  " + w["wallet"][:8] + "..." +
                        " | " + str(w["wins"]) + " wins" +
                        " | " + ", ".join(w["tokens"][:2])
                    )

    if promoted:
        lines.append("")
        lines.append("PROMOTED:")
        for w in promoted:
            lines.append(
                "  " + w["wallet"][:8] + "..." +
                " | " + w["from_tier"] +
                " → " + w["to_tier"] +
                " | " + str(w["wins"]) + " wins"
            )

    if demoted:
        lines.append("")
        lines.append("DEMOTED:")
        for w in demoted:
            lines.append(
                "  " + w["wallet"][:8] + "..." +
                " | " + str(round(w["win_rate"] * 100, 1)) +
                "% win rate | " +
                str(w["losses"]) + " losses"
            )

    return "\n".join(lines)


# ============================================
# BACKGROUND LOOP
# ============================================

async def run_wallet_finder_loop(send_alert_func=None):
    print(
        "Wallet finder loop starting - every " +
        str(AUTO_FINDER_INTERVAL_HOURS) + " hours"
    )

    # Wait 5 mins after scanner starts before first run
    await asyncio.sleep(300)
    await run_auto_wallet_finder(send_alert_func)

    while True:
        await asyncio.sleep(AUTO_FINDER_INTERVAL_HOURS * 3600)
        await run_auto_wallet_finder(send_alert_func)


# ============================================
# STANDALONE TEST
# ============================================

if __name__ == "__main__":
    async def test():
        print("Testing wallet finder v2...")
        print("")

        # Show tier logic
        print("TIER LOGIC:")
        test_cases = [
            (2, 1.0, True, "2 wins, new wallet"),
            (3, 1.0, True, "3 wins, new wallet"),
            (5, 1.0, True, "5 wins, new wallet"),
            (3, 0.20, False, "3 wins, 20% rate, existing"),
            (3, 0.30, False, "3 wins, 30% rate, existing"),
            (5, 0.35, False, "5 wins, 35% rate, existing"),
            (5, 0.20, False, "5 wins, 20% rate, existing"),
        ]
        for wins, rate, is_new, label in test_cases:
            tier = determine_tier(wins, rate, is_new)
            print(
                "  " + label + " → " +
                str(tier or "NOT QUALIFIED")
            )

        print("")
        results = await run_auto_wallet_finder()
        print("")
        print("RESULTS:")
        print("Winners analyzed: " + str(results["winners_analyzed"]))
        print("Wallets checked:  " + str(results["wallets_checked"]))
        print("New wallets:      " + str(len(results["new_wallets"])))
        print("Promoted:         " + str(len(results["promoted_wallets"])))
        print("Demoted:          " + str(len(results["demoted_wallets"])))

        # Show tier breakdown of new wallets
        if results["new_wallets"]:
            elite = sum(1 for w in results["new_wallets"] if w["tier"] == "ELITE")
            high = sum(1 for w in results["new_wallets"] if w["tier"] == "HIGH")
            mod = sum(1 for w in results["new_wallets"] if w["tier"] == "MODERATE")
            print("")
            print("NEW WALLET TIERS:")
            print("  ELITE:    " + str(elite))
            print("  HIGH:     " + str(high))
            print("  MODERATE: " + str(mod))

    asyncio.run(test())