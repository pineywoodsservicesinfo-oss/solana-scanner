# ============================================
# SOLANA SCANNER - WASH TRADE DETECTOR v1
# Traces SOL flow to detect deployer-funded buyers
# ============================================
import requests
import os
import asyncio
import aiosqlite
from dotenv import load_dotenv
load_dotenv()

HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL", "")
HELIUS_KEY = os.getenv("HELIUS_API_KEY", HELIUS_RPC_URL.split("api-key=")[-1] if "api-key=" in HELIUS_RPC_URL else "")
HELIUS_BASE = f"https://api.helius.xyz/v0"
DB_PATH = os.path.join(os.path.dirname(__file__), "scanner.db")

# Cache to avoid repeat lookups
_funding_cache = {}
_funding_cache_ttl = {}
CACHE_SECONDS = 3600  # 1 hour

# ============================================
# GET WALLET FUNDING SOURCES
# Who sent SOL to this wallet recently?
# ============================================
def get_funding_sources(wallet_address: str, limit: int = 10) -> list:
    import time
    now = time.time()

    # Check cache
    if wallet_address in _funding_cache and now < _funding_cache_ttl.get(wallet_address, 0):
        return _funding_cache[wallet_address]

    try:
        url = f"{HELIUS_BASE}/addresses/{wallet_address}/transactions?api-key={HELIUS_KEY}&limit=20"
        response = requests.get(url, timeout=10)
        if response.status_code != 200:
            return []

        transactions = response.json()
        funding_sources = []

        for tx in transactions:
            native_transfers = tx.get("nativeTransfers", [])
            for transfer in native_transfers:
                to_wallet = transfer.get("toUserAccount", "")
                from_wallet = transfer.get("fromUserAccount", "")
                amount = transfer.get("amount", 0)

                # Only care about incoming SOL to our wallet
                # Min 0.01 SOL (10,000,000 lamports) to filter dust
                if to_wallet == wallet_address and amount >= 10000000:
                    if from_wallet and from_wallet not in funding_sources:
                        funding_sources.append(from_wallet)

            if len(funding_sources) >= limit:
                break

        # Cache result
        _funding_cache[wallet_address] = funding_sources
        _funding_cache_ttl[wallet_address] = now + CACHE_SECONDS
        return funding_sources

    except Exception as e:
        print(f"Funding trace error: {e}")
        return []

# ============================================
# CHECK IF BUYER IS FUNDED BY DEPLOYER
# Direct wash trade detection
# ============================================
def is_wash_trade(deployer_wallet: str, buyer_wallet: str) -> tuple:
    if not deployer_wallet or not buyer_wallet:
        return False, ""

    # Don't check if same wallet
    if deployer_wallet == buyer_wallet:
        return True, "buyer is deployer"

    try:
        sources = get_funding_sources(buyer_wallet, limit=10)

        # Direct: deployer funded buyer
        if deployer_wallet in sources:
            return True, f"buyer funded directly by deployer"

        # Second degree: check if buyer's funders were funded by deployer
        for source in sources[:3]:  # limit depth to 3 sources
            second_sources = get_funding_sources(source, limit=5)
            if deployer_wallet in second_sources:
                return True, f"buyer funded by deployer via {source[:8]}..."

        return False, ""

    except Exception as e:
        print(f"Wash trade check error: {e}")
        return False, ""

# ============================================
# CHECK TOKEN EARLY BUYERS FOR WASH TRADES
# Call this after getting early buyers list
# ============================================
def check_token_wash_trades(token_address: str, deployer_wallet: str, early_buyers: list) -> dict:
    if not deployer_wallet or not early_buyers:
        return {"wash_trade_count": 0, "wash_pct": 0, "is_wash": False, "score_adjustment": 0}

    wash_count = 0
    total_checked = min(len(early_buyers), 10)  # check top 10 buyers

    for buyer in early_buyers[:total_checked]:
        buyer_wallet = buyer if isinstance(buyer, str) else buyer.get("wallet", "")
        if not buyer_wallet:
            continue
        is_wash, reason = is_wash_trade(deployer_wallet, buyer_wallet)
        if is_wash:
            wash_count += 1
            print(f"WASH TRADE: {token_address[:8]}... | buyer {buyer_wallet[:8]}... | {reason}")

    wash_pct = (wash_count / total_checked * 100) if total_checked > 0 else 0

    # Score adjustments
    score_adjustment = 0
    is_wash = False

    if wash_pct >= 50:
        score_adjustment = -999  # hard block
        is_wash = True
        print(f"WASH BLOCK: {wash_pct:.0f}% buyers funded by deployer")
    elif wash_pct >= 30:
        score_adjustment = -40
        is_wash = True
        print(f"WASH WARNING: {wash_pct:.0f}% buyers funded by deployer")
    elif wash_pct >= 10:
        score_adjustment = -20
        print(f"WASH CAUTION: {wash_pct:.0f}% buyers funded by deployer")

    return {
        "wash_trade_count": wash_count,
        "wash_pct": round(wash_pct, 1),
        "is_wash": is_wash,
        "score_adjustment": score_adjustment
    }

# ============================================
# SAVE WASH TRADE RESULT TO DB
# ============================================
async def save_wash_result(token_address: str, result: dict):
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS wash_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    token_address TEXT,
                    wash_count INTEGER,
                    wash_pct REAL,
                    is_wash INTEGER,
                    checked_at TEXT DEFAULT (datetime('now'))
                )
            """)
            await db.execute("""
                INSERT OR REPLACE INTO wash_trades
                (token_address, wash_count, wash_pct, is_wash)
                VALUES (?, ?, ?, ?)
            """, (
                token_address,
                result["wash_trade_count"],
                result["wash_pct"],
                1 if result["is_wash"] else 0
            ))
            await db.commit()
    except Exception as e:
        print(f"Wash save error: {e}")
