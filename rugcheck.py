#============================================
#SOLANA SCANNER - RUGCHECK INTEGRATION v2
#Post-Mortem Optimized
#Based on 29 high-score failure analysis
#============================================
import requests
from datetime import datetime

RUGCHECK_BASE = "https://api.rugcheck.xyz/v1"

#============================================
#RISK THRESHOLDS - TIGHTENED FROM v1
#Post-mortem: Most rugs had score 1000-2000
#============================================
RUGCHECK_MAX_RISK = 1000      # Was 2000 - reject earlier
RUGCHECK_WARN_RISK = 500      # Was 1000 - warn earlier
RUGCHECK_CLEAN_SCORE = 200    # New - bonus for very clean

#============================================
#POST-MORTEM RUG SIGNALS
#Based on 29 high-score failures analysis
#Every -95%+ failure had liquidity under $4k
#============================================
RUG_LIQUIDITY_FLOOR = 10000      # Under $10k = auto-reject
RUG_DEV_HOLD_MAX = 20            # Dev over 20% = reject
RUG_TOP10_HOLD_MAX = 50          # Top10 over 50% = reject
RUG_INSIDER_MAX = 30             # Insider over 30% = reject
RUG_MINT_AUTHORITY = True        # Mint authority = reject
RUG_FREEZE_AUTHORITY = True      # Freeze authority = reject

#============================================
#DEFAULT SAFE VALUES
#============================================
RUGCHECK_DEFAULTS = {
    "score": 0,
    "risk_level": "UNKNOWN",
    "risks": [],
    "mint_authority": False,
    "freeze_authority": False,
    "lp_locked": False,
    "lp_burned": False,
    "top10_pct": 0,
    "insider_pct": 0,
    "is_rugged": False,
    "raw_score": 0,
}

#============================================
#FETCH RUGCHECK DATA
#============================================
# Simple cache to avoid rate limiting
_rugcheck_cache = {}
_rugcheck_cache_ttl = {}
RUGCHECK_CACHE_SECONDS = 300  # cache for 5 minutes

def check_rugcheck(token_address: str) -> dict:
    import time
    now = time.time()
    if token_address in _rugcheck_cache:
        if now - _rugcheck_cache_ttl.get(token_address, 0) < RUGCHECK_CACHE_SECONDS:
            return _rugcheck_cache[token_address]
    try:
        url = RUGCHECK_BASE + "/tokens/" + token_address + "/report/summary"
        headers = {
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0"
        }
        import time
        time.sleep(0.5)  # rate limit: max 2 calls/sec
        response = requests.get(url, headers=headers, timeout=8)
        
        if response.status_code == 404:
            print("RugCheck: token not found " + token_address[:8])
            return RUGCHECK_DEFAULTS.copy()
        
        if response.status_code != 200:
            print("RugCheck error: " + str(response.status_code))
            return RUGCHECK_DEFAULTS.copy()
        
        data = response.json()
        if not data:
            return RUGCHECK_DEFAULTS.copy()
        
        # Extract risk score
        # Cache miss - save result before returning
        import time
        raw_score = float(data.get("score", 0) or 0)
        
        # Determine risk level - TIGHTENED
        if raw_score >= RUGCHECK_MAX_RISK:
            risk_level = "DANGER"
        elif raw_score >= RUGCHECK_WARN_RISK:
            risk_level = "WARN"
        else:
            risk_level = "GOOD"
        
        # Extract risks list
        risks = []
        for risk in data.get("risks", []):
            name = risk.get("name", "")
            level = risk.get("level", "")
            description = risk.get("description", "")
            if name:
                risks.append({
                    "name": name,
                    "level": level,
                    "description": description
                })
        
        # Extract token details safely
        top_holders = data.get("topHolders") or []
        markets = data.get("markets") or []
        
        # Top 10 holder concentration
        top10_pct = 0
        try:
            for i, holder in enumerate(top_holders[:10]):
                top10_pct += float(holder.get("pct", 0) or 0)
            top10_pct = round(top10_pct * 100, 2)
        except Exception:
            top10_pct = 0
        
        # LP locked or burned check
        lp_locked = False
        lp_burned = False
        try:
            for market in markets:
                if not isinstance(market, dict):
                    continue
                lp = market.get("lp") or {}
                if lp.get("lpLocked", 0) > 0:
                    lp_locked = True
                if lp.get("lpBurned", 0) > 0:
                    lp_burned = True
        except Exception:
            lp_locked = False
            lp_burned = False
        
        # Check if already flagged as rugged
        is_rugged = data.get("rugged", False)
        
        # Mint and freeze authority
        mint_authority = data.get("mintAuthority") is not None
        freeze_authority = data.get("freezeAuthority") is not None
        
        # Insider percentage
        insider_pct = float(data.get("insiderNetworkPct", 0) or 0) * 100
        
        result = {
            "score": raw_score,
            "risk_level": risk_level,
            "risks": risks,
            "mint_authority": mint_authority,
            "freeze_authority": freeze_authority,
            "lp_locked": lp_locked,
            "lp_burned": lp_burned,
            "top10_pct": top10_pct,
            "insider_pct": round(insider_pct, 2),
            "is_rugged": is_rugged,
            "raw_score": raw_score,
        }
        
        print(
            "RugCheck: " + token_address[:8] +
            " | Score: " + str(raw_score) +
            " | Level: " + risk_level +
            " | Risks: " + str(len(risks))
        )
        
        # Save to cache
        import time
        _rugcheck_cache[token_address] = result
        _rugcheck_cache_ttl[token_address] = time.time()
        return result
        
    except requests.exceptions.Timeout:
        print("RugCheck timeout - using defaults")
        return RUGCHECK_DEFAULTS.copy()
    except requests.exceptions.ConnectionError:
        print("RugCheck connection error - using defaults")
        return RUGCHECK_DEFAULTS.copy()
    except Exception as e:
        print("RugCheck error: " + str(e))
        return RUGCHECK_DEFAULTS.copy()

#============================================
#SHOULD WE REJECT BASED ON RUGCHECK v2
#Added liquidity + holder concentration checks
#============================================
def is_rug_by_rugcheck(rugcheck_data: dict, token_data: dict = None) -> tuple:
    reasons = []
    
    # CRITICAL - Already flagged as rugged by community
    if rugcheck_data.get("is_rugged"):
        reasons.append("Already flagged as RUGGED by community")

    # CRITICAL - LP not locked or burned
    # Only block if rugcheck actually returned data (not default/timeout)
    lp_locked = rugcheck_data.get("lp_locked", False)
    lp_burned = rugcheck_data.get("lp_burned", False)
    risk_level = rugcheck_data.get("risk_level", "UNKNOWN")
    # Only block unlocked LP on WARN/DANGER tokens — GOOD tokens may have unlocked LP legitimately
    if risk_level in ("WARN", "DANGER") and not lp_locked and not lp_burned:
        reasons.append("LP NOT LOCKED — rug pull risk")

    # CRITICAL - Honeypot or freeze function
    for risk in rugcheck_data.get("risks", []):
        name = risk.get("name", "").lower()
        level = risk.get("level", "").lower()
        if level == "danger" and any(x in name for x in [
            "honeypot", "freeze", "blacklist function", "mint"
        ]):
            reasons.append("CRITICAL: " + risk.get("name", ""))
    
    # POST-MORTEM ADDITION - Liquidity too low
    # Every -95%+ failure had liquidity under $4k
    if token_data:
        liquidity = token_data.get("liquidity_usd", 0)
        if liquidity > 0 and liquidity < RUG_LIQUIDITY_FLOOR:
            reasons.append(
                "LIQUIDITY RUG SIGNAL: $" + 
                "{:,.0f}".format(liquidity) + 
                " under $" + 
                "{:,.0f}".format(RUG_LIQUIDITY_FLOOR) + 
                " floor - 95% of post-mortem failures had low liq"
            )
    
    # POST-MORTEM ADDITION - Dev/Insider hold too high
    insider_pct = rugcheck_data.get("insider_pct", 0)
    if insider_pct > RUG_INSIDER_MAX:
        reasons.append(
            "INSIDER RUG SIGNAL: " + 
            str(round(insider_pct, 1)) + 
            "% over " + 
            str(RUG_INSIDER_MAX) + 
            "% limit"
        )
    
    # POST-MORTEM ADDITION - Top 10 concentration
    top10_pct = rugcheck_data.get("top10_pct", 0)
    if top10_pct > RUG_TOP10_HOLD_MAX:
        reasons.append(
            "CONCENTRATION RUG SIGNAL: Top10 holds " + 
            str(round(top10_pct, 1)) + 
            "% over " + 
            str(RUG_TOP10_HOLD_MAX) + 
            "% limit"
        )
    
    # Mint/Freeze authority - HARD REJECT
    if RUG_MINT_AUTHORITY and rugcheck_data.get("mint_authority"):
        reasons.append("MINT AUTHORITY NOT REVOKED")
    
    if RUG_FREEZE_AUTHORITY and rugcheck_data.get("freeze_authority"):
        reasons.append("FREEZE AUTHORITY NOT REVOKED")
    
    return len(reasons) > 0, reasons

#============================================
#GET RUGCHECK SCORE ADJUSTMENT v2
#Larger adjustments for extreme cases
#============================================
def get_rugcheck_score_adjustment(rugcheck_data: dict) -> tuple:
    adjustment = 0
    flags = []
    
    risk_level = rugcheck_data.get("risk_level", "UNKNOWN")
    
    if risk_level == "UNKNOWN":
        return 0, ["RUGCHECK UNKNOWN - no data"]
    
    # LP burned/locked - strong positive
    if rugcheck_data.get("lp_burned"):
        adjustment += 15  # Was +8
        flags.append("RUGCHECK LP BURNED +15")
    elif rugcheck_data.get("lp_locked"):
        adjustment += 10  # Was +5
        flags.append("RUGCHECK LP LOCKED +10")
    
    # Clean score bonus - very low risk
    score = rugcheck_data.get("score", 0)
    if score < RUGCHECK_CLEAN_SCORE:
        adjustment += 10
        flags.append("RUGCHECK CLEAN +" + str(round(score, 0)))
    elif score < RUGCHECK_WARN_RISK:
        adjustment += 0
        flags.append("RUGCHECK OK " + str(round(score, 0)))
    elif score < RUGCHECK_MAX_RISK:
        adjustment -= 10  # Was -3
        flags.append("RUGCHECK WARN -10 " + str(round(score, 0)))
    else:
        adjustment -= 20  # Was -3, now much harsher
        flags.append("RUGCHECK DANGER -20 " + str(round(score, 0)))
    
    # Insider penalty - scaled
    insider_pct = rugcheck_data.get("insider_pct", 0)
    if insider_pct > 50:
        adjustment -= 20  # Was -5
        flags.append("RUGCHECK EXTREME INSIDER -20 " + str(round(insider_pct, 1)) + "%")
    elif insider_pct > RUG_INSIDER_MAX:
        adjustment -= 15
        flags.append("RUGCHECK HIGH INSIDER -15 " + str(round(insider_pct, 1)) + "%")
    elif insider_pct > 20:
        adjustment -= 5
        flags.append("RUGCHECK MODERATE INSIDER -5 " + str(round(insider_pct, 1)) + "%")
    
    # Top 10 concentration penalty
    top10_pct = rugcheck_data.get("top10_pct", 0)
    if top10_pct > 70:
        adjustment -= 20
        flags.append("RUGCHECK EXTREME CONCENTRATION -20 " + str(round(top10_pct, 1)) + "%")
    elif top10_pct > RUG_TOP10_HOLD_MAX:
        adjustment -= 15
        flags.append("RUGCHECK HIGH CONCENTRATION -15 " + str(round(top10_pct, 1)) + "%")
    
    return adjustment, flags

#============================================
#FORMAT RUGCHECK SUMMARY
#============================================
def format_rugcheck_summary(rugcheck_data: dict) -> str:
    risk_level = rugcheck_data.get("risk_level", "UNKNOWN")
    score = rugcheck_data.get("score", 0)
    risks = rugcheck_data.get("risks", [])
    lp_locked = rugcheck_data.get("lp_locked", False)
    lp_burned = rugcheck_data.get("lp_burned", False)
    insider_pct = rugcheck_data.get("insider_pct", 0)
    top10_pct = rugcheck_data.get("top10_pct", 0)
    
    lines = [
        "RugCheck: " + risk_level +
        " | Score: " + str(round(score, 0)),
        "LP: " + ("BURNED" if lp_burned else "LOCKED" if lp_locked else "NOT LOCKED"),
        "Insider: " + str(round(insider_pct, 1)) + "%",
        "Top10: " + str(round(top10_pct, 1)) + "%",
    ]
    
    if risks:
        top_risks = risks[:3]
        for r in top_risks:
            lines.append(
                r.get("level", "").upper() + ": " + r.get("name", "")
            )
    
    return "\n".join(lines)

#============================================
#STANDALONE TEST
#============================================
if __name__ == "__main__":
    # Test with a known token
    test_address = "So11111111111111111111111111111111111111112"
    print("Testing RugCheck v2 with SOL...")
    result = check_rugcheck(test_address)
    print("Score: " + str(result.get("score")))
    print("Risk level: " + str(result.get("risk_level")))
    print("LP Locked: " + str(result.get("lp_locked")))
    print("LP Burned: " + str(result.get("lp_burned")))
    print("Top10: " + str(result.get("top10_pct")) + "%")
    print("Insider: " + str(result.get("insider_pct")) + "%")
    print("Risks: " + str(len(result.get("risks", []))))
    for r in result.get("risks", []):
        print("   " + r.get("level", "") + ": " + r.get("name", ""))