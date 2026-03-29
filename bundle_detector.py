# ============================================
# SOLANA SCANNER - BUNDLE DETECTOR v1
# ============================================

import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import asyncio
from datetime import datetime, timedelta
from database import DB_PATH

# ============================================
# SETTINGS
# ============================================

# How many tokens a wallet must appear in to flag as bundler
BUNDLE_WALLET_THRESHOLD = 5 

# How far back to look for bundle patterns in hours
BUNDLE_LOOKBACK_HOURS = 24

# How many shared wallets needed to flag a token as bundled
BUNDLE_TOKEN_THRESHOLD = 8

# Minimum overlap percentage to flag
BUNDLE_OVERLAP_PCT = 0.70


# ============================================
# INITIALIZE BUNDLE TRACKING TABLE
# ============================================

async def init_bundle_tracking():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS token_early_buyers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                token_name TEXT,
                symbol TEXT,
                wallet_address TEXT,
                detected_at TEXT,
                token_type TEXT
            )
        ''')

        await db.execute('''
            CREATE TABLE IF NOT EXISTS bundle_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                token_name TEXT,
                shared_wallets TEXT,
                related_tokens TEXT,
                detected_at TEXT,
                auto_blacklisted INTEGER DEFAULT 0
            )
        ''')

        await db.execute('''
            CREATE INDEX IF NOT EXISTS idx_early_buyers_wallet
            ON token_early_buyers (wallet_address)
        ''')

        await db.execute('''
            CREATE INDEX IF NOT EXISTS idx_early_buyers_token
            ON token_early_buyers (token_address)
        ''')

        print("Bundle tracking initialized")


# ============================================
# SAVE EARLY BUYERS FOR TOKEN
# ============================================

async def save_token_buyers(
    token_address: str,
    token_name: str,
    symbol: str,
    buyers: list,
    token_type: str
):
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            for wallet in buyers:
                await db.execute('''
                    INSERT OR IGNORE INTO token_early_buyers
                    (token_address, token_name, symbol,
                     wallet_address, detected_at, token_type)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (
                    token_address,
                    token_name,
                    symbol,
                    wallet,
                    datetime.now().isoformat(),
                    token_type
                ))

    except Exception as e:
        print("Save buyers error: " + str(e))


# ============================================
# CHECK FOR BUNDLE PATTERN
# ============================================

async def check_bundle_pattern(
    token_address: str,
    token_name: str,
    buyers: list
) -> tuple:
    try:
        if not buyers:
            return False, [], []

        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            # Look back window
            lookback = (
                datetime.now() - timedelta(hours=BUNDLE_LOOKBACK_HOURS)
            ).isoformat()

            # Find which of our buyers appeared in other tokens recently
            shared_wallets = []
            related_tokens = {}

            for wallet in buyers:
                cursor = await db.execute('''
                    SELECT DISTINCT token_address, token_name, symbol
                    FROM token_early_buyers
                    WHERE wallet_address = ?
                    AND token_address != ?
                    AND detected_at > ?
                ''', (wallet, token_address, lookback))

                rows = await cursor.fetchall()
                for row in rows:
                    other_token, other_name, other_symbol = row
                    if other_token not in related_tokens:
                        related_tokens[other_token] = {
                            "name": other_name,
                            "symbol": other_symbol,
                            "shared_wallets": []
                        }
                    related_tokens[other_token]["shared_wallets"].append(
                        wallet
                    )
                    if wallet not in shared_wallets:
                        shared_wallets.append(wallet)

            if not related_tokens:
                return False, [], []

            # Check overlap threshold
            total_buyers = len(buyers)
            shared_count = len(shared_wallets)
            overlap_pct = shared_count / total_buyers if total_buyers > 0 else 0

            # Find tokens with significant overlap
            high_overlap_tokens = []
            for token_addr, token_info in related_tokens.items():
                token_shared = len(token_info["shared_wallets"])
                if token_shared >= BUNDLE_TOKEN_THRESHOLD:
                    high_overlap_tokens.append({
                        "address": token_addr,
                        "name": token_info["name"],
                        "symbol": token_info["symbol"],
                        "shared_wallets": token_info["shared_wallets"]
                    })

            # Flag as bundle if significant overlap
            is_bundle = (
                len(high_overlap_tokens) >= 1 and
                overlap_pct >= BUNDLE_OVERLAP_PCT and
                shared_count >= BUNDLE_WALLET_THRESHOLD
            )

            if is_bundle:
                print(
                    "BUNDLE DETECTED: " + token_name +
                    " | Shared wallets: " + str(shared_count) +
                    " | Overlap: " + str(round(overlap_pct * 100, 1)) + "%" +
                    " | Related tokens: " + str(len(high_overlap_tokens))
                )

            return is_bundle, shared_wallets, high_overlap_tokens

    except Exception as e:
        print("Bundle check error: " + str(e))
        return False, [], []


# ============================================
# SAVE BUNDLE RECORD
# ============================================

async def save_bundle_record(
    token_address: str,
    token_name: str,
    shared_wallets: list,
    related_tokens: list,
    auto_blacklisted: bool
):
    try:
        import json
        await enqueue_write('''
                INSERT INTO bundle_records
                (token_address, token_name, shared_wallets,
                 related_tokens, detected_at, auto_blacklisted)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (
                token_address,
                token_name,
                json.dumps(shared_wallets),
                json.dumps([t.get("symbol", "") for t in related_tokens]),
                datetime.now().isoformat(),
                1 if auto_blacklisted else 0
            ))

    except Exception as e:
        print("Save bundle record error: " + str(e))


# ============================================
# GET BUNDLE STATS
# ============================================

async def get_bundle_stats() -> dict:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute(
                'SELECT COUNT(*) FROM bundle_records'
            )
            total_bundles = (await cursor.fetchone())[0]

            cursor = await db.execute(
                'SELECT COUNT(DISTINCT wallet_address) FROM token_early_buyers'
            )
            total_wallets_tracked = (await cursor.fetchone())[0]

            cursor = await db.execute(
                'SELECT COUNT(DISTINCT token_address) FROM token_early_buyers'
            )
            total_tokens_tracked = (await cursor.fetchone())[0]

            cursor = await db.execute('''
                SELECT token_name, detected_at
                FROM bundle_records
                ORDER BY detected_at DESC LIMIT 5
            ''')
            recent_bundles = await cursor.fetchall()

            return {
                "total_bundles": total_bundles,
                "total_wallets_tracked": total_wallets_tracked,
                "total_tokens_tracked": total_tokens_tracked,
                "recent_bundles": recent_bundles
            }

    except Exception as e:
        print("Bundle stats error: " + str(e))
        return {}


# ============================================
# FORMAT BUNDLE REPORT
# ============================================

async def format_bundle_report() -> str:
    stats = await get_bundle_stats()

    lines = [
        "--- BUNDLE DETECTION REPORT ---",
        "",
        "Bundles detected: " + str(stats.get("total_bundles", 0)),
        "Wallets tracked: " + str(stats.get("total_wallets_tracked", 0)),
        "Tokens analyzed: " + str(stats.get("total_tokens_tracked", 0)),
    ]

    recent = stats.get("recent_bundles", [])
    if recent:
        lines.append("")
        lines.append("Recent bundles:")
        for bundle in recent:
            name, detected = bundle
            lines.append(
                name + " | " + str(detected)[:16]
            )

    return "\n".join(lines)


# ============================================
# STANDALONE TEST
# ============================================

if __name__ == "__main__":
    async def test():
        await init_bundle_tracking()
        print("Bundle detector initialized")
        stats = await get_bundle_stats()
        print("Bundles detected: " + str(stats.get("total_bundles", 0)))
        print("Wallets tracked: " + str(stats.get("total_wallets_tracked", 0)))

    asyncio.run(test())
