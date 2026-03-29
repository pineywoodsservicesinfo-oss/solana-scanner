# ============================================
# PINEY SNIPER - PUMPSWAP SCANNER
# Detects new pools on PumpSwap DEX
# PumpSwap = where Pump.fun tokens graduate to
# Program: pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA
# ============================================
import requests
import os
from dotenv import load_dotenv
load_dotenv()

HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "")
HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL", "")
PUMPSWAP_PROGRAM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
PUMP_FUN_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"

_seen_pumpswap = set()

# Known stablecoins and system tokens to skip
SKIP_MINTS = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "So11111111111111111111111111111111111111112",      # SOL
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So",  # mSOL
    "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",  # ETH
}


def get_pumpswap_tokens() -> list:
    """
    Fetches recent PumpSwap pool creations.
    Returns list of dicts with mint, name, symbol.
    """
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [PUMPSWAP_PROGRAM, {"limit": 15}]
        }
        response = requests.post(
            HELIUS_RPC_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10
        )
        if response.status_code != 200:
            return []

        signatures = response.json().get("result", [])
        if not signatures:
            return []

        tokens = []
        for sig in signatures:
            try:
                signature = sig.get("signature", "")
                if not signature or signature in _seen_pumpswap:
                    continue

                _seen_pumpswap.add(signature)

                # Get transaction details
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
                tx_resp = requests.post(
                    HELIUS_RPC_URL,
                    json=tx_payload,
                    headers={"Content-Type": "application/json"},
                    timeout=10
                )
                if tx_resp.status_code != 200:
                    continue

                tx_data = tx_resp.json().get("result", {})
                if not tx_data:
                    continue

                # Extract token mint from transaction
                mint = extract_pumpswap_mint(tx_data)
                if not mint:
                    continue

                # Skip if already seen
                if mint in _seen_pumpswap:
                    continue
                _seen_pumpswap.add(mint)

                # Get token info
                name, symbol = get_pumpswap_token_info(mint)
                if not name or not symbol:
                    continue

                tokens.append({
                    "mint": mint,
                    "name": name,
                    "symbol": symbol,
                })

            except Exception as e:
                continue

        # Keep seen set manageable
        if len(_seen_pumpswap) > 2000:
            oldest = list(_seen_pumpswap)[:500]
            for item in oldest:
                _seen_pumpswap.discard(item)

        return tokens


    except Exception as e:
        print(f"PumpSwap scanner error: {e}")
        return []


def extract_pumpswap_mint(tx_data: dict) -> str:
    """
    Extract the token mint from a PumpSwap pool creation TX.
    Pool creation involves 2 mints — we want the non-SOL one.
    """
    SOL_MINT = "So11111111111111111111111111111111111111112"
    WSOL_MINT = "So11111111111111111111111111111111111111112"

    try:
        # Check account keys for token mints
        account_keys = tx_data.get("transaction", {}).get(
            "message", {}
        ).get("accountKeys", [])

        # Get post token balances — new pool will have token accounts
        post_token_balances = tx_data.get(
            "meta", {}
        ).get("postTokenBalances", [])

        mints_seen = set()
        for balance in post_token_balances:
            mint = balance.get("mint", "")
            if mint and mint != SOL_MINT and mint != WSOL_MINT:
                mints_seen.add(mint)

        # Return first non-SOL mint
        if mints_seen:
            return list(mints_seen)[0]

        # Fallback: check inner instructions for mint
        inner = tx_data.get("meta", {}).get("innerInstructions", [])
        for group in inner:
            for ix in group.get("instructions", []):
                parsed = ix.get("parsed", {})
                if isinstance(parsed, dict):
                    info = parsed.get("info", {})
                    mint = info.get("mint", "")
                    if mint and mint != SOL_MINT:
                        return mint

        return ""
    except Exception:
        return ""


def get_pumpswap_token_info(mint_address: str) -> tuple:
    """Get token name and symbol from DexScreener or Pump.fun API."""
    try:
        # Try DexScreener first
        url = f"https://api.dexscreener.com/latest/dex/tokens/{mint_address}"
        resp = requests.get(url, timeout=8)
        if resp.status_code == 200:
            pairs = resp.json().get("pairs", [])
            # Filter for PumpSwap pairs specifically
            pumpswap_pairs = [
                p for p in pairs
                if p.get("dexId", "").lower() in ("pumpswap", "pump")
            ]
            if pumpswap_pairs:
                pair = pumpswap_pairs[0]
                base = pair.get("baseToken", {})
                name = base.get("name", "")
                symbol = base.get("symbol", "")
                if name and symbol:
                    return name, symbol
            # Fallback to any pair
            if pairs:
                base = pairs[0].get("baseToken", {})
                return base.get("name", "Unknown"), base.get("symbol", "PUMP")
    except Exception:
        pass

    try:
        # Fallback: Pump.fun API
        url = f"https://frontend-api.pump.fun/coins/{mint_address}"
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://pump.fun/"
        }
        resp = requests.get(url, timeout=8, headers=headers)
        if resp.status_code == 200:
            data = resp.json()
            name = data.get("name", "")
            symbol = data.get("symbol", "")
            if name and symbol:
                return name, symbol
    except Exception:
        pass

    return "PumpSwap Token", "PSWAP"
