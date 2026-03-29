# ============================================
# PINEY SNIPER - SMART MONEY CONVERGENCE DETECTOR
# ============================================
# Tracks when multiple proven smart money wallets
# buy the same token within a time window.
#
# WHY THIS EXISTS:
# During investigation we found tokens bought by
# 3-4 smart wallets that we completely missed:
#   7NoFtDpmQvE9... | 4 smart wallets | in_alerts: 0
#   GJqCjtgEwqdF... | 3 smart wallets | in_alerts: 0
#   EG6zP6zWJjcN... | 3 smart wallets | in_alerts: 0
#
# LOGIC:
# - 2+ wallets buy same token within 30 mins = CONVERGENCE
# - CONVERGENCE bypasses ALL score filters
# - CONVERGENCE fires high-priority alert immediately
# - CONVERGENCE opens prime paper trade at $5
# - 3+ wallets = STRONG CONVERGENCE (even louder alert)
# ============================================

import time
import sqlite3
from datetime import datetime
from collections import defaultdict

CONVERGENCE_WINDOW_MINS = 30
CONVERGENCE_THRESHOLD   = 2
STRONG_THRESHOLD        = 3
CONVERGENCE_COOLDOWN    = 3600

_token_buyers   = defaultdict(list)
_alerted_tokens = {}
_convergence_log = []
MAX_LOG_SIZE = 100


def record_wallet_buy(token_address: str, wallet_address: str, tier: str) -> dict:
    now = time.time()
    window_start = now - (CONVERGENCE_WINDOW_MINS * 60)
    _token_buyers[token_address] = [
        (w, t, tier_) for w, t, tier_ in _token_buyers[token_address]
        if t > window_start
    ]
    existing_wallets = [w for w, t, tier_ in _token_buyers[token_address]]
    if wallet_address not in existing_wallets:
        _token_buyers[token_address].append((wallet_address, now, tier))
    buyers = _token_buyers[token_address]
    wallet_count = len(buyers)
    if wallet_count < CONVERGENCE_THRESHOLD:
        return {"convergence": False, "count": wallet_count}
    last_alert = _alerted_tokens.get(token_address, 0)
    if now - last_alert < CONVERGENCE_COOLDOWN:
        return {"convergence": True, "count": wallet_count, "already_alerted": True}
    _alerted_tokens[token_address] = now
    is_strong   = wallet_count >= STRONG_THRESHOLD
    tiers       = [tier_ for w, t, tier_ in buyers]
    elite_count = tiers.count("ELITE")
    result = {
        "convergence":     True,
        "already_alerted": False,
        "count":           wallet_count,
        "strong":          is_strong,
        "elite_count":     elite_count,
        "high_count":      tiers.count("HIGH"),
        "wallets":         [w for w, t, tier_ in buyers],
        "tiers":           tiers,
        "detected_at":     datetime.now().strftime("%H:%M:%S"),
    }
    _convergence_log.append({
        "token_address": token_address,
        "count":         wallet_count,
        "strong":        is_strong,
        "elite_count":   elite_count,
        "detected_at":   datetime.now().isoformat(),
    })
    if len(_convergence_log) > MAX_LOG_SIZE:
        _convergence_log.pop(0)
    print(f"\n{'🔥 STRONG ' if is_strong else '⚡ '}CONVERGENCE DETECTED"
          f" | {wallet_count} wallets | token: {token_address[:8]}..."
          f" | ELITE:{elite_count} HIGH:{tiers.count('HIGH')}")
    return result


def format_convergence_alert(token_address, metrics, convergence, score):
    name       = metrics.get("name", "Unknown")
    symbol     = metrics.get("symbol", "???")
    market_cap = metrics.get("market_cap", 0)
    liquidity  = metrics.get("liquidity_usd", 0)
    price_1hr  = metrics.get("price_change_1hr", 0)
    volume_1hr = metrics.get("volume_1hr", 0)
    dex_url    = metrics.get("dex_url", "")
    count      = convergence.get("count", 2)
    strong     = convergence.get("strong", False)
    elite_count= convergence.get("elite_count", 0)
    tiers      = convergence.get("tiers", [])
    header = (f"🔥🔥 STRONG CONVERGENCE — {count} SMART WALLETS 🔥🔥"
              if strong else f"⚡ CONVERGENCE — {count} SMART WALLETS BUYING")
    tier_parts = []
    if elite_count:            tier_parts.append(f"ELITE:{elite_count}")
    if tiers.count("HIGH"):    tier_parts.append(f"HIGH:{tiers.count('HIGH')}")
    if tiers.count("MODERATE"):tier_parts.append(f"MOD:{tiers.count('MODERATE')}")
    tier_str = " | ".join(tier_parts)
    lines = [
        header, "",
        f"Token:    {name} (${symbol})",
        f"Wallets:  {count} buying ({tier_str})",
        f"Score:    {score}/100  <- BYPASSED by convergence",
        f"Window:   last {CONVERGENCE_WINDOW_MINS} minutes", "",
        f"MC:       ${market_cap:,.0f}",
        f"Liq:      ${liquidity:,.0f}",
        f"Vol 1hr:  ${volume_1hr:,.0f}",
        f"1hr:      {price_1hr:+.1f}%", "",
        f"--- PRIME TRADE OPENING: $5.00 ---", "",
        f"DEX: {dex_url}",
        f"CA:  {token_address}",
        f"Time: {datetime.now().strftime('%H:%M:%S')}",
    ]
    return "\n".join(lines)


def save_convergence_event(token_address, symbol, wallet_count, tiers, score, market_cap):
    try:
        from database import DB_PATH
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS convergence_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT, symbol TEXT,
                wallet_count INTEGER, elite_count INTEGER,
                high_count INTEGER, score INTEGER,
                market_cap REAL, detected_at TEXT
            )""")
        conn.execute("""
            INSERT INTO convergence_events
            (token_address, symbol, wallet_count, elite_count,
             high_count, score, market_cap, detected_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
        """, (token_address, symbol, wallet_count,
              tiers.count("ELITE"), tiers.count("HIGH"),
              score, market_cap))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"Convergence save error: {e}")


def get_convergence_stats():
    try:
        from database import DB_PATH
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute("""
            SELECT symbol, wallet_count, elite_count, market_cap, detected_at
            FROM convergence_events ORDER BY detected_at DESC LIMIT 20
        """).fetchall()
        conn.close()
        return {"recent": [{"symbol": r[0], "wallet_count": r[1],
                            "elite_count": r[2], "market_cap": r[3],
                            "detected_at": r[4]} for r in rows],
                "total": len(rows)}
    except Exception as e:
        return {"recent": [], "total": 0, "error": str(e)}


def cleanup_old_tracking():
    now = time.time()
    window_start = now - (CONVERGENCE_WINDOW_MINS * 60)
    for token in list(_token_buyers.keys()):
        fresh = [(w, t, tier_) for w, t, tier_ in _token_buyers[token] if t > window_start]
        if not fresh:
            del _token_buyers[token]
        else:
            _token_buyers[token] = fresh
    cutoff = now - 7200
    for t in [t for t, ts in _alerted_tokens.items() if ts < cutoff]:
        del _alerted_tokens[t]


if __name__ == "__main__":
    print("Testing convergence detector...")
    for wallet, tier in [("WalletA", "ELITE"), ("WalletB", "HIGH"), ("WalletC", "MODERATE")]:
        r = record_wallet_buy("TestToken", wallet, tier)
        print(f"  {wallet}: convergence={r['convergence']} count={r['count']}")
    print("✅ Done")
