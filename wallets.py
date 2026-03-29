# ============================================
# SOLANA SCANNER - WALLET TRACKER v2
# ============================================

import os
import requests
from datetime import datetime
from dotenv import load_dotenv
from database import (
    save_wallet,
    get_smart_money_wallets,
    get_wallet_stats,
    save_smart_money_alert
)

load_dotenv()

HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL")


# ============================================
# GET EARLY BUYERS OF A TOKEN
# ============================================

def get_early_buyers(token_address: str, max_buyers: int = 20) -> list:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [
                token_address,
                {"limit": max_buyers}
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
            return []

        signatures = response.json().get("result", [])
        if not signatures:
            return []

        wallets = []
        seen_wallets = set()

        for sig in signatures:
            try:
                signature = sig.get("signature", "")
                if not signature:
                    continue

                tx_data = get_transaction_details(signature)
                if not tx_data:
                    continue

                wallet = extract_buyer_wallet(tx_data)
                if wallet and wallet not in seen_wallets:
                    seen_wallets.add(wallet)
                    wallets.append(wallet)

            except Exception as e:
                print("Early buyer parse error: " + str(e))
                continue

        return wallets

    except Exception as e:
        print("Early buyers fetch error: " + str(e))
        return []


# ============================================
# GET TRANSACTION DETAILS
# ============================================

def get_transaction_details(signature: str) -> dict:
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

        return response.json().get("result", {})

    except Exception as e:
        print("Transaction fetch error: " + str(e))
        return {}


# ============================================
# EXTRACT BUYER WALLET FROM TRANSACTION
# ============================================

def extract_buyer_wallet(tx_data: dict) -> str:
    try:
        # Fee payer is always first account - usually the buyer
        account_keys = (
            tx_data.get("transaction", {})
            .get("message", {})
            .get("accountKeys", [])
        )

        if not account_keys:
            return ""

        first = account_keys[0]
        if isinstance(first, dict):
            pubkey = first.get("pubkey", "")
            # Make sure it's a signer not a program
            if first.get("signer", False):
                return pubkey
            return pubkey
        return str(first)

    except Exception as e:
        print("Wallet extraction error: " + str(e))
        return ""


# ============================================
# CHECK WALLET RECENT ACTIVITY
# ============================================

def get_wallet_recent_activity(wallet_address: str, limit: int = 10) -> list:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [
                wallet_address,
                {"limit": limit}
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
            return []

        return response.json().get("result", [])

    except Exception as e:
        print("Wallet activity error: " + str(e))
        return []


# ============================================
# DETECT BUNDLE BEHAVIOR
# ============================================

def detect_bundle_behavior(token_address: str) -> dict:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [
                token_address,
                {"limit": 50}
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
            return {"is_bundled": False, "bundle_count": 0}

        signatures = response.json().get("result", [])
        if not signatures:
            return {"is_bundled": False, "bundle_count": 0}

        # Group by slot - same slot = same block
        slot_groups = {}
        for sig in signatures[:30]:
            slot = sig.get("slot", 0)
            if slot not in slot_groups:
                slot_groups[slot] = []
            slot_groups[slot].append(sig)

        # Count suspicious slots
        suspicious_slots = 0
        max_in_slot = 0
        for slot, txs in slot_groups.items():
            if len(txs) >= 3:
                suspicious_slots += 1
                max_in_slot = max(max_in_slot, len(txs))

        is_bundled = suspicious_slots >= 2 or max_in_slot >= 5

        return {
            "is_bundled": is_bundled,
            "bundle_count": suspicious_slots,
            "max_txns_in_slot": max_in_slot
        }

    except Exception as e:
        print("Bundle detection error: " + str(e))
        return {"is_bundled": False, "bundle_count": 0}


# ============================================
# CHECK SMART MONEY
# ============================================

async def check_smart_money(token_address: str, entry_market_cap: float) -> list:
    try:
        from reputation import check_wallets_reputation

        # Get early buyers
        early_buyers = get_early_buyers(token_address)
        if not early_buyers:
            return []

        # Get known smart money wallets from database
        smart_money_list = await get_smart_money_wallets()

        # Check reputation of all early buyers
        reputation = await check_wallets_reputation(early_buyers)

        found_smart = []

        for wallet in early_buyers:
            # Skip blacklisted wallets
            blacklisted = [w["wallet"] for w in reputation.get("blacklisted", [])]
            if wallet in blacklisted:
                continue

            # Save wallet to database
            await save_wallet(wallet, token_address, entry_market_cap)

            # Check if this is known smart money
            if wallet in smart_money_list:
                stats = await get_wallet_stats(wallet)
                times_seen = stats[1] if stats else 0
                wins = stats[2] if stats else 0
                losses = stats[3] if stats else 0
                total = wins + losses
                # Tier based on win RATE — minimum 10 trades required
                win_rate = (wins / total) if total >= 10 else 0
                if win_rate >= 0.60 and wins >= 10:
                    tier = "ELITE"
                elif win_rate >= 0.50 and wins >= 7:
                    tier = "HIGH"
                elif win_rate >= 0.40 and wins >= 5:
                    tier = "MODERATE"
                elif total >= 5:
                    tier = "WATCH"
                else:
                    tier = "UNKNOWN"

                found_smart.append({
                    "wallet": wallet,
                    "address": wallet,
                    "tier": tier,
                    "times_seen": times_seen,
                    "wins": wins,
                })

                # Save smart money alert
                await save_smart_money_alert(
                    wallet_address=wallet,
                    token_address=token_address,
                    token_name="",
                    entry_market_cap=entry_market_cap
                )

                print("SMART MONEY: " + wallet[:8] + "... seen " +
                      str(times_seen) + "x | " + str(wins) + " wins")

        return found_smart

    except Exception as e:
        print("Smart money check error: " + str(e))
        return []


# ============================================
# ANALYZE WALLET QUALITY
# ============================================

async def analyze_wallet(wallet_address: str) -> dict:
    try:
        stats = await get_wallet_stats(wallet_address)

        if not stats:
            return {
                "known": False,
                "quality": "unknown",
                "times_seen": 0,
                "wins": 0,
                "losses": 0,
                "win_rate": 0
            }

        address, times_seen, wins, losses, total_roi, first_seen, last_seen = stats

        total_completed = wins + losses
        win_rate = (wins / total_completed * 100) if total_completed > 0 else 0

        if win_rate >= 70 and times_seen >= 5:
            quality = "elite"
        elif win_rate >= 50 and times_seen >= 3:
            quality = "good"
        elif times_seen >= 3:
            quality = "average"
        else:
            quality = "new"

        return {
            "known": True,
            "quality": quality,
            "times_seen": times_seen,
            "wins": wins,
            "losses": losses,
            "win_rate": round(win_rate, 1),
            "total_roi": round(total_roi, 1),
            "first_seen": first_seen,
            "last_seen": last_seen
        }

    except Exception as e:
        print("Wallet analysis error: " + str(e))
        return {"known": False, "quality": "unknown"}


# ============================================
# FORMAT WALLET REPORT
# ============================================

async def format_wallet_report(wallet_address: str) -> str:
    analysis = await analyze_wallet(wallet_address)
    short = wallet_address[:8] + "..." + wallet_address[-4:]

    if not analysis["known"]:
        return "Wallet " + short + " not in database yet"

    lines = [
        "--- WALLET REPORT ---",
        "Address: " + short,
        "Quality: " + analysis["quality"].upper(),
        "",
        "Times seen: " + str(analysis["times_seen"]),
        "Wins: " + str(analysis["wins"]),
        "Losses: " + str(analysis["losses"]),
        "Win rate: " + str(analysis["win_rate"]) + "%",
        "Total ROI: " + str(analysis["total_roi"]) + "%",
        "",
        "First seen: " + str(analysis.get("first_seen", "unknown")),
        "Last seen: " + str(analysis.get("last_seen", "unknown")),
    ]

    return "\n".join(lines)


if __name__ == "__main__":
    print("Wallet tracker v2 loaded successfully")