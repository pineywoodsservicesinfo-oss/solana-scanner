"""
Backfill L1 prediction outcomes by fetching current price
for tokens we AVOIDED — validates our negative labels
"""
import sqlite3, requests, time
from datetime import datetime

DB_PATH = "/root/solana-scanner/scanner.db"

def get_current_price(token_address):
    try:
        url = f"https://api.dexscreener.com/latest/dex/tokens/{token_address}"
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            return None, None
        pairs = r.json().get("pairs", [])
        if not pairs:
            return None, None
        # Best liquidity pair
        pair = max(pairs, key=lambda x: float(x.get("liquidity",{}).get("usd",0) or 0))
        price = float(pair.get("priceUsd", 0) or 0)
        mc = float(pair.get("marketCap", 0) or 0)
        # Price change since creation
        pc = pair.get("priceChange", {})
        change_24h = float(pc.get("h24", 0) or 0)
        return price, {"mc": mc, "change_24h": change_24h, "pair": pair}
    except:
        return None, None

def backfill():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    
    # Get all unresolved L1 predictions older than 2hrs
    rows = conn.execute("""
        SELECT l1.id, l1.token_address, l1.symbol, l1.signal,
               l1.l1_prob, l1.predicted_at
        FROM l1_predictions l1
        LEFT JOIN paper_trades pt ON l1.token_address = pt.token_address
        WHERE pt.token_address IS NULL
        AND l1.predicted_at <= datetime('now', '-2 hours')
        ORDER BY l1.predicted_at DESC
    """).fetchall()
    
    print(f"Unresolved L1 predictions to backfill: {len(rows)}")
    
    wins = 0
    losses = 0
    errors = 0
    
    for i, (id, addr, symbol, signal, prob, predicted_at) in enumerate(rows):
        price, data = get_current_price(addr)
        
        if not price or not data:
            errors += 1
            print(f"  [{i+1}/{len(rows)}] {symbol:12} | NO PRICE")
            time.sleep(0.3)
            continue
        
        mc = data["mc"]
        change_24h = data["change_24h"]
        
        # Classify outcome
        # If price went up significantly = would have been a win
        if change_24h >= 50:
            outcome = "missed_win"
            wins += 1
            flag = "🔥 MISSED"
        elif change_24h >= 20:
            outcome = "missed_gain"
            wins += 1
            flag = "✅ MISSED"
        elif change_24h <= -50:
            outcome = "correct_avoid"
            losses += 1
            flag = "✅ AVOIDED"
        else:
            outcome = "neutral"
            flag = "➖ NEUTRAL"
        
        # Insert as synthetic paper trade for ML training
        try:
            conn.execute("""
                INSERT OR IGNORE INTO paper_trades
                (token_address, symbol, token_type, score,
                 entry_price, exit_price, roi_pct, total_pnl_usd,
                 position_size_usd, status, exit_reason,
                 opened_at, closed_at, entry_mc,
                 level1_hit, level2_hit, level3_hit, level4_hit,
                 pct_remaining, trading_session, market_regime)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                addr, symbol, "graduation", 0,
                1.0, 1.0 * (1 + change_24h/100), change_24h, 0,
                0, "closed", f"backfill_{outcome}",
                predicted_at, datetime.now().isoformat(), mc,
                1 if change_24h >= 100 else 0, 0, 0, 0,
                0, "UNKNOWN", "UNKNOWN"
            ))
            conn.commit()
            print(f"  [{i+1}/{len(rows)}] {flag} {symbol:12} | {signal:12} | {change_24h:+.1f}% | MC:${mc:,.0f}")
        except Exception as e:
            print(f"  [{i+1}/{len(rows)}] ERROR: {e}")
        
        time.sleep(0.3)  # rate limit
    
    print(f"\n=== BACKFILL COMPLETE ===")
    print(f"Wins (would have been profitable): {wins}")
    print(f"Losses (correct avoids):           {losses}")
    print(f"Errors (no price data):            {errors}")
    
    # Count new total
    total = conn.execute("SELECT COUNT(*) FROM paper_trades WHERE status='closed'").fetchone()[0]
    print(f"Total training samples now: {total}")
    conn.close()

if __name__ == "__main__":
    backfill()
