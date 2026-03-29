# ============================================
# SOLANA SCANNER - WALLET REPUTATION SYSTEM
# ============================================

import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import asyncio
import requests
import os
from datetime import datetime
from dotenv import load_dotenv
from database import DB_PATH

load_dotenv()

HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL")

# ============================================
# KNOWN BAD WALLETS - seed list
# Add any known ruggers/bundlers here
# ============================================

KNOWN_BAD_WALLETS = [
    # Add known rug wallets here as you find them
    # "wallet_address": "reason"
]

KNOWN_GOOD_WALLETS = [
    # Add known smart money wallets here
    # "wallet_address": "reason"
]


# ============================================
# INITIALIZE REPUTATION DATABASE
# ============================================

async def init_reputation():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS wallet_reputation (
                address TEXT PRIMARY KEY,
                label TEXT DEFAULT "neutral",
                category TEXT DEFAULT "unknown",
                times_rugged INTEGER DEFAULT 0,
                times_bundled INTEGER DEFAULT 0,
                times_won INTEGER DEFAULT 0,
                total_appearances INTEGER DEFAULT 0,
                notes TEXT DEFAULT "",
                manually_flagged INTEGER DEFAULT 0,
                added_at TEXT,
                updated_at TEXT
            )
        ''')

        # Seed known bad wallets
        for wallet in KNOWN_BAD_WALLETS:
            await blacklist_wallet(wallet, "known_bad", "Pre-seeded known bad wallet")

        # Seed known good wallets
        for wallet in KNOWN_GOOD_WALLETS:
            await whitelist_wallet(wallet, "Pre-seeded smart money")

        print("Reputation system initialized")


# ============================================
# BLACKLIST A WALLET
# ============================================

async def blacklist_wallet(address: str, category: str = "unknown", notes: str = ""):
    await enqueue_write_sync('''
            INSERT INTO wallet_reputation 
            (address, label, category, notes, manually_flagged, added_at, updated_at)
            VALUES (?, "blacklisted", ?, ?, 1, ?, ?)
            ON CONFLICT(address) DO UPDATE SET
                label = "blacklisted",
                category = ?,
                notes = ?,
                manually_flagged = 1,
                updated_at = ?
        ''', (
            address, category, notes,
            datetime.now().isoformat(),
            datetime.now().isoformat(),
            category, notes,
            datetime.now().isoformat()
        ))
    print("Blacklisted wallet: " + address[:8] + "... | " + category)


# ============================================
# WHITELIST A WALLET
# ============================================

async def whitelist_wallet(address: str, notes: str = ""):
    await enqueue_write_sync('''
            INSERT INTO wallet_reputation
            (address, label, notes, manually_flagged, added_at, updated_at)
            VALUES (?, "whitelisted", ?, 1, ?, ?)
            ON CONFLICT(address) DO UPDATE SET
                label = "whitelisted",
                notes = ?,
                manually_flagged = 1,
                updated_at = ?
        ''', (
            address, notes,
            datetime.now().isoformat(),
            datetime.now().isoformat(),
            notes,
            datetime.now().isoformat()
        ))
    print("Whitelisted wallet: " + address[:8] + "...")


# ============================================
# CHECK WALLET REPUTATION
# ============================================

async def get_wallet_reputation(address: str) -> dict:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT label, category, times_rugged, times_bundled, 
                   times_won, total_appearances, notes
            FROM wallet_reputation WHERE address = ?
        ''', (address,))
        row = await cursor.fetchone()

        if not row:
            return {"label": "neutral", "known": False}

        return {
            "label": row[0],
            "category": row[1],
            "times_rugged": row[2],
            "times_bundled": row[3],
            "times_won": row[4],
            "total_appearances": row[5],
            "notes": row[6],
            "known": True
        }


# ============================================
# CHECK MULTIPLE WALLETS AT ONCE
# ============================================

async def check_wallets_reputation(addresses: list) -> dict:
    results = {
        "blacklisted": [],
        "whitelisted": [],
        "neutral": [],
        "has_bad_actors": False,
        "has_smart_money": False,
        "risk_score": 0
    }

    for address in addresses:
        rep = await get_wallet_reputation(address)
        label = rep.get("label", "neutral")

        if label == "blacklisted":
            results["blacklisted"].append({
                "wallet": address,
                "category": rep.get("category", "unknown"),
                "notes": rep.get("notes", "")
            })
            results["has_bad_actors"] = True
            results["risk_score"] += 30

        elif label == "whitelisted":
            results["whitelisted"].append({
                "wallet": address,
                "times_won": rep.get("times_won", 0),
                "total_appearances": rep.get("total_appearances", 0)
            })
            results["has_smart_money"] = True

        else:
            results["neutral"].append(address)

    return results


# ============================================
# AUTO DETECT BUNDLE WALLETS
# ============================================

async def detect_bundle_wallets(token_address: str) -> list:
    try:
        # Get early transactions
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [token_address, {"limit": 50}]
        }
        headers = {"Content-Type": "application/json"}
        response = requests.post(HELIUS_RPC_URL, json=payload, headers=headers, timeout=30)

        if response.status_code != 200:
            return []

        signatures = response.json().get("result", [])
        if not signatures:
            return []

        # Group transactions by slot (same slot = same block = potential bundle)
        slot_groups = {}
        for sig in signatures[:20]:
            slot = sig.get("slot", 0)
            if slot not in slot_groups:
                slot_groups[slot] = []
            slot_groups[slot].append(sig)

        # Find slots with multiple transactions - likely bundles
        bundle_wallets = []
        for slot, txs in slot_groups.items():
            if len(txs) >= 3:
                # Multiple txs in same block is suspicious
                for tx in txs:
                    memo = tx.get("memo", "")
                    bundle_wallets.append({
                        "slot": slot,
                        "signature": tx.get("signature", ""),
                        "tx_count_in_slot": len(txs)
                    })

        return bundle_wallets

    except Exception as e:
        print("Bundle detection error: " + str(e))
        return []


# ============================================
# UPDATE WALLET REPUTATION AUTOMATICALLY
# ============================================

async def update_wallet_after_outcome(
    wallet_address: str,
    outcome: str,
    token_address: str
):
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        # Get current stats
        cursor = await db.execute(
            'SELECT times_rugged, times_won, times_bundled, total_appearances, label FROM wallet_reputation WHERE address = ?',
            (wallet_address,)
        )
        row = await cursor.fetchone()

        if not row:
            # New wallet - create record
            await enqueue_write('''
                INSERT INTO wallet_reputation
                (address, label, total_appearances, added_at, updated_at)
                VALUES (?, "neutral", 1, ?, ?)
            ''', (wallet_address, datetime.now().isoformat(), datetime.now().isoformat()))
        else:
            times_rugged, times_won, times_bundled, total_appearances, current_label = row

            # Update based on outcome
            if outcome == "rug":
                times_rugged += 1
            elif outcome == "win":
                times_won += 1
            elif outcome == "bundle":
                times_bundled += 1

            total_appearances += 1

            # Auto blacklist if wallet has rugged 2+ times
            new_label = current_label
            if times_rugged >= 2:
                new_label = "blacklisted"
                print("Auto-blacklisted wallet: " + wallet_address[:8] + "... (" + str(times_rugged) + " rugs)")

            # Auto whitelist if wallet has 3+ wins and no rugs
            elif times_won >= 3 and times_rugged == 0:
                new_label = "whitelisted"
                print("Auto-whitelisted wallet: " + wallet_address[:8] + "... (" + str(times_won) + " wins)")

            await enqueue_write('''
                UPDATE wallet_reputation SET
                    times_rugged = ?,
                    times_won = ?,
                    times_bundled = ?,
                    total_appearances = ?,
                    label = ?,
                    updated_at = ?
                WHERE address = ?
            ''', (
                times_rugged, times_won, times_bundled,
                total_appearances, new_label,
                datetime.now().isoformat(),
                wallet_address
            ))



# ============================================
# GET REPUTATION REPORT
# ============================================

async def get_reputation_report() -> str:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute(
            'SELECT COUNT(*) FROM wallet_reputation WHERE label = "blacklisted"'
        )
        blacklisted = (await cursor.fetchone())[0]

        cursor = await db.execute(
            'SELECT COUNT(*) FROM wallet_reputation WHERE label = "whitelisted"'
        )
        whitelisted = (await cursor.fetchone())[0]

        cursor = await db.execute(
            'SELECT COUNT(*) FROM wallet_reputation'
        )
        total = (await cursor.fetchone())[0]

        lines = [
            "--- WALLET REPUTATION REPORT ---",
            "",
            "Total tracked wallets: " + str(total),
            "Blacklisted (bad actors): " + str(blacklisted),
            "Whitelisted (smart money): " + str(whitelisted),
            "Neutral (unclassified): " + str(total - blacklisted - whitelisted),
        ]

        # Top bad wallets
        cursor = await db.execute('''
            SELECT address, times_rugged, category, notes
            FROM wallet_reputation
            WHERE label = "blacklisted"
            ORDER BY times_rugged DESC
            LIMIT 5
        ''')
        bad_wallets = await cursor.fetchall()

        if bad_wallets:
            lines.append("")
            lines.append("Top bad actors:")
            for w in bad_wallets:
                lines.append(
                    w[0][:8] + "... | " +
                    str(w[1]) + " rugs | " +
                    str(w[2])
                )

        return "\n".join(lines)


if __name__ == "__main__":
    asyncio.run(init_reputation())