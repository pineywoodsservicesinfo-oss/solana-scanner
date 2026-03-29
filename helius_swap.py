# ============================================
# HELIUS SWAP - Replaces Jupiter API
# Uses Helius RPC + Jupiter routing
# No dependency on quote-api.jup.ag
# ============================================

import requests
import os
from dotenv import load_dotenv

load_dotenv()

HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL", "")
HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "")

# Jupiter API via working endpoint
JUPITER_QUOTE_URL = "https://api.jup.ag/swap/v1/quote"
JUPITER_SWAP_URL  = "https://api.jup.ag/swap/v1/swap"

# Fallback to lite endpoint if main fails
JUPITER_LITE_QUOTE = "https://lite-api.jup.ag/swap/v1/quote"
JUPITER_LITE_SWAP  = "https://lite-api.jup.ag/swap/v1/swap"


# ============================================
# GET QUOTE
# Tries main endpoint then lite fallback
# ============================================

def get_jupiter_quote(
    input_mint: str,
    output_mint: str,
    amount_lamports: int,
    slippage_bps: int
) -> dict:
    params = {
        "inputMint": input_mint,
        "outputMint": output_mint,
        "amount": str(amount_lamports),
        "slippageBps": str(slippage_bps),
        "onlyDirectRoutes": "false",
        "asLegacyTransaction": "false",
    }

    # Try main endpoint first
    for url in [JUPITER_QUOTE_URL, JUPITER_LITE_QUOTE]:
        try:
            response = requests.get(
                url,
                params=params,
                timeout=10
            )
            if response.status_code == 200:
                data = response.json()
                if data:
                    print(
                        "Quote OK via " +
                        ("main" if "lite" not in url else "lite") +
                        " | out: " +
                        str(data.get("outAmount", 0))
                    )
                    return data
            else:
                print(
                    "Quote " + url.split("/")[2] +
                    " error: " + str(response.status_code)
                )
        except Exception as e:
            print("Quote error " + url.split("/")[2] + ": " + str(e))
            continue

    print("Jupiter quote failed on all endpoints")
    return {}


# ============================================
# GET SWAP TRANSACTION
# Tries main endpoint then lite fallback
# ============================================

def get_jupiter_swap_tx(
    quote: dict,
    wallet_address: str,
    priority_fee_lamports: int
) -> str:
    payload = {
        "quoteResponse": quote,
        "userPublicKey": wallet_address,
        "wrapAndUnwrapSol": True,
        "prioritizationFeeLamports": priority_fee_lamports,
        "dynamicComputeUnitLimit": True,
    }
    headers = {"Content-Type": "application/json"}

    # Try main endpoint then lite
    for url in [JUPITER_SWAP_URL, JUPITER_LITE_SWAP]:
        try:
            response = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=10
            )
            if response.status_code == 200:
                data = response.json()
                tx = data.get("swapTransaction", "")
                if tx:
                    print(
                        "Swap TX built via " +
                        ("main" if "lite" not in url else "lite")
                    )
                    return tx
            else:
                print(
                    "Swap " + url.split("/")[2] +
                    " error: " + str(response.status_code) +
                    " | " + response.text[:100]
                )
        except Exception as e:
            print("Swap TX error " + url.split("/")[2] + ": " + str(e))
            continue

    print("Jupiter swap TX failed on all endpoints")
    return ""


# ============================================
# STANDALONE TEST
# ============================================

if __name__ == "__main__":
    print("Testing Helius swap endpoints...")
    print("")

    # Test connectivity
    for url in [JUPITER_QUOTE_URL, JUPITER_LITE_QUOTE]:
        try:
            r = requests.get(url, timeout=5)
            print(url + " → " + str(r.status_code))
        except Exception as e:
            print(url + " → FAILED: " + str(e))

    print("")

    # Test actual quote - SOL to USDC
    SOL_MINT = "So11111111111111111111111111111111111111112"
    USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

    print("Testing quote SOL → USDC...")
    quote = get_jupiter_quote(
        input_mint=SOL_MINT,
        output_mint=USDC_MINT,
        amount_lamports=100000000,  # 0.1 SOL
        slippage_bps=500
    )

    if quote:
        out = int(quote.get("outAmount", 0))
        print("Quote OK: 0.1 SOL → " + str(out / 1e6) + " USDC")
    else:
        print("Quote FAILED")