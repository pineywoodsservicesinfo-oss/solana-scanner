# ============================================
# PINEY SNIPER - SMART SWAP ROUTER
# Priority order:
# 1. Pump.fun (graduation tokens only)
# 2. Raydium direct (all tokens)
# 3. Jupiter lite (last resort)
# ============================================

import requests
import os
import time
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "")
HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL", f"https://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}")

SOL_MINT = "So11111111111111111111111111111111111111112"
WSOL_MINT = "So11111111111111111111111111111111111111112"

# Raydium API
RAYDIUM_QUOTE_URL = "https://transaction-v1.raydium.io/compute/swap-base-in"
RAYDIUM_TX_URL = "https://transaction-v1.raydium.io/transaction/swap-base-in"

# Pump.fun AMM
PUMPFUN_AMM_URL = "https://pumpportal.fun/api/trade-local"

# Jupiter fallback
JUPITER_QUOTE_URL = "https://lite-api.jup.ag/swap/v1/quote"
JUPITER_SWAP_URL = "https://lite-api.jup.ag/swap/v1/swap"

# ============================================
# RAYDIUM QUOTE
# ============================================
def get_raydium_quote(
    input_mint: str,
    output_mint: str,
    amount: int,
    slippage_bps: int
) -> dict:
    try:
        params = {
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": str(amount),
            "slippageBps": str(slippage_bps),
            "txVersion": "V0"
        }
        r = requests.get(RAYDIUM_QUOTE_URL, params=params, timeout=8)
        if r.status_code == 200:
            data = r.json()
            if data.get("success") and data.get("data"):
                out = data["data"].get("outputAmount", 0)
                print(f"Raydium quote OK | out: {out}")
                return data["data"]
            else:
                print(f"Raydium quote failed: {data.get('msg', 'unknown')}")
        else:
            print(f"Raydium quote error: {r.status_code}")
    except Exception as e:
        print(f"Raydium quote exception: {e}")
    return {}

# ============================================
# RAYDIUM SWAP TX
# ============================================
def get_raydium_swap_tx(
    quote_data: dict,
    wallet_address: str,
    priority_fee_lamports: int
) -> str:
    try:
        payload = {
            "computeUnitPriceMicroLamports": str(priority_fee_lamports),
            "swapResponse": {
                "data": quote_data,
                "success": True,
                "id": ""
            },
            "txVersion": "V0",
            "wallet": wallet_address,
            "wrapSol": True,
            "unwrapSol": True,
        }
        r = requests.post(
            RAYDIUM_TX_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10
        )
        if r.status_code == 200:
            data = r.json()
            if data.get("success"):
                txs = data.get("data", [])
                if txs:
                    tx = txs[0].get("transaction", "")
                    if tx:
                        print("Raydium TX built OK")
                        return tx
            print(f"Raydium TX failed: {data.get('msg', 'unknown')} | full: {str(data)[:200]}")
        else:
            print(f"Raydium TX error: {r.status_code} {r.text[:100]}")
    except Exception as e:
        print(f"Raydium TX exception: {e}")
    return ""

# ============================================
# PUMP.FUN QUOTE (graduation tokens)
# ============================================
def get_pumpfun_quote(
    token_address: str,
    amount: int,
    is_buy: bool,
    slippage_bps: int
) -> dict:
    try:
        action = "buy" if is_buy else "sell"
        payload = {
            "action": action,
            "mint": token_address,
            "amount": amount,
            "denominatedInSol": "false",
            "slippage": slippage_bps / 100,
            "priorityFee": 0.01,
            "pool": "pump"
        }
        r = requests.post(PUMPFUN_AMM_URL, json=payload, timeout=8)
        if r.status_code == 200:
            data = r.json()
            if data:
                print(f"Pump.fun quote OK")
                return data
        print(f"Pump.fun quote error: {r.status_code}")
    except Exception as e:
        print(f"Pump.fun quote exception: {e}")
    return {}

# ============================================
# JUPITER QUOTE (fallback)
# ============================================
def get_jupiter_quote(
    input_mint: str,
    output_mint: str,
    amount_lamports: int,
    slippage_bps: int
) -> dict:
    try:
        params = {
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": str(amount_lamports),
            "slippageBps": str(slippage_bps),
            "onlyDirectRoutes": "false",
        }
        r = requests.get(JUPITER_QUOTE_URL, params=params, timeout=10)
        if r.status_code == 200:
            data = r.json()
            if data:
                print(f"Jupiter quote OK | out: {data.get('outAmount', 0)}")
                return data
        print(f"Jupiter quote error: {r.status_code}")
    except Exception as e:
        print(f"Jupiter quote exception: {e}")
    return {}

def get_jupiter_swap_tx(
    quote: dict,
    wallet_address: str,
    priority_fee_lamports: int
) -> str:
    try:
        payload = {
            "quoteResponse": quote,
            "userPublicKey": wallet_address,
            "wrapAndUnwrapSol": True,
            "prioritizationFeeLamports": priority_fee_lamports,
            "dynamicComputeUnitLimit": True,
            "skipUserAccountsRpcCalls": False,
            "asLegacyTransaction": False,
            "dynamicSlippage": True,
        }
        r = requests.post(
            JUPITER_SWAP_URL,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10
        )
        if r.status_code == 200:
            data = r.json()
            tx = data.get("swapTransaction", "")
            if tx:
                print("Jupiter TX built OK")
                return tx
        print(f"Jupiter TX error: {r.status_code} {r.text[:100]}")
    except Exception as e:
        print(f"Jupiter TX exception: {e}")
    return ""

# ============================================
# SMART SELL ROUTER
# Tries Raydium → Jupiter
# Returns (quote, swap_tx, sol_out, router_used)
# ============================================
def get_best_sell_quote(
    token_address: str,
    tokens_to_sell: int,
    slippage_bps: int,
    token_type: str = "momentum"
) -> tuple:
    """
    Returns (quote, tx, sol_out_lamports, router_name)
    """

    # ---- JUPITER FIRST (more reliable for sells) ----
    print(f"Trying Jupiter sell | slippage: {slippage_bps/100:.0f}%")
    jup_quote = get_jupiter_quote(
        input_mint=token_address,
        output_mint=SOL_MINT,
        amount_lamports=tokens_to_sell,
        slippage_bps=slippage_bps
    )
    if jup_quote:
        return jup_quote, None, int(jup_quote.get("outAmount", 0)), "jupiter"

    # ---- RAYDIUM FALLBACK ----
    print(f"Jupiter failed, trying Raydium | slippage: {slippage_bps/100:.0f}%")
    raydium_quote = get_raydium_quote(
        input_mint=token_address,
        output_mint=SOL_MINT,
        amount=tokens_to_sell,
        slippage_bps=slippage_bps
    )
    if raydium_quote:
        return raydium_quote, None, int(raydium_quote.get("outputAmount", 0)), "raydium"

    return None, None, 0, "failed"

def get_best_sell_tx(
    quote,
    router_name: str,
    wallet_address: str,
    priority_fee_lamports: int
) -> str:
    if router_name == "raydium":
        return get_raydium_swap_tx(quote, wallet_address, priority_fee_lamports)
    elif router_name == "jupiter":
        return get_jupiter_swap_tx(quote, wallet_address, priority_fee_lamports)
    return ""

# ============================================
# SMART BUY ROUTER
# ============================================
def get_best_buy_quote(
    token_address: str,
    sol_lamports: int,
    slippage_bps: int,
    token_type: str = "momentum"
) -> tuple:
    """
    Returns (quote, tx, token_out, router_name)
    """

    # ---- RAYDIUM FIRST ----
    print(f"Trying Raydium buy | slippage: {slippage_bps/100:.0f}%")
    raydium_quote = get_raydium_quote(
        input_mint=SOL_MINT,
        output_mint=token_address,
        amount=sol_lamports,
        slippage_bps=slippage_bps
    )
    if raydium_quote:
        return raydium_quote, None, int(raydium_quote.get("outputAmount", 0)), "raydium"

    # ---- JUPITER FALLBACK ----
    print(f"Raydium failed, trying Jupiter buy | slippage: {slippage_bps/100:.0f}%")
    jup_quote = get_jupiter_quote(
        input_mint=SOL_MINT,
        output_mint=token_address,
        amount_lamports=sol_lamports,
        slippage_bps=slippage_bps
    )
    if jup_quote:
        return jup_quote, None, int(jup_quote.get("outAmount", 0)), "jupiter"

    return None, None, 0, "failed"

# ============================================
# TEST
# ============================================
if __name__ == "__main__":
    print("Testing swap router...")
    print("\n1. Raydium quote test (SOL→USDC):")
    q = get_raydium_quote(
        SOL_MINT,
        "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        100000000,
        300
    )
    print("Raydium:", q)

    print("\n2. Jupiter quote test (SOL→USDC):")
    q2 = get_jupiter_quote(
        SOL_MINT,
        "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        100000000,
        300
    )
    print("Jupiter out:", q2.get("outAmount", 0) if q2 else "FAILED")


