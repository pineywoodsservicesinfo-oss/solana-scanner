"""
FUNDING FINGERPRINT v1
======================
Traces SOL funding sources to identify coordinated wallet clusters.
Logic: if multiple wallets were funded by the same source within
a short time window → likely the same person = insider cluster.

Pipeline:
  New buyer detected → trace_funding_source()
  → find gen_zero funder → check_coincidence()
  → if 3+ wallets from same source = INSIDER CLUSTER
  → fire alert + boost signal
"""
import sqlite3
import asyncio
import aiosqlite
import requests
import os
import time
from datetime import datetime, timezone
from typing import Optional

# ============================================
# CONFIG
# ============================================
DB_PATH = "/root/solana-scanner/scanner.db"
HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "")
HELIUS_BASE = "https://api-mainnet.helius-rpc.com/v0"

# Known CEX hot wallet prefixes / addresses
# These are publicly known Solana exchange addresses
CEX_ADDRESSES = {
    "5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9",  # Binance
    "AC5RDfQFmDS1deWZos921JfqscXdByf8BrmHx3cCZ31e",   # Binance
    "2ojv9BAiHUrvsm9gxDe7fJSzbNZSJcxZvf8dqmWGHG8S",   # Coinbase
    "GJRs4FwHtemZ5ZE9x3FNvJ8TMwitKTh21yxdRPqn7npE",   # Coinbase
    "CakcnaRDHka2gXyfxNmJGBBQKFB63GDhRLEaxnKBYCWx",   # Kraken
    "BmFdpraQhkiDosW1NG9U1QNkJnJJvYwGSKxCGe4PRQV",    # OKX
}

COINCIDENCE_WINDOW_SECS = 120   # 2 min window = same person
MIN_CLUSTER_SIZE = 3            # need 3+ wallets to fire
MAX_HOPS = 2                    # trace 2 hops back (cost vs signal)
CACHE_TTL = 3600                # cache results 1hr

# ============================================
# SETUP DB TABLES
# ============================================
def setup_fingerprint_tables():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS funding_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            wallet_address TEXT NOT NULL,
            source_address TEXT NOT NULL,
            funding_time INTEGER NOT NULL,
            amount_sol REAL DEFAULT 0,
            hop_level INTEGER DEFAULT 1,
            is_cex INTEGER DEFAULT 0,
            recorded_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(wallet_address, source_address)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS insider_clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token_address TEXT NOT NULL,
            gen_source TEXT NOT NULL,
            cluster_size INTEGER DEFAULT 0,
            wallet_list TEXT,
            timing_variance_secs REAL DEFAULT 0,
            is_cex_source INTEGER DEFAULT 0,
            confidence TEXT DEFAULT 'LOW',
            detected_at TEXT DEFAULT CURRENT_TIMESTAMP,
            outcome TEXT DEFAULT 'pending',
            roi_pct REAL DEFAULT 0,
            UNIQUE(token_address, gen_source)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_funding_source 
        ON funding_history(source_address, funding_time)
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_funding_wallet
        ON funding_history(wallet_address)
    """)
    conn.commit()
    conn.close()
    print("FUNDING FINGERPRINT: Tables ready")

# ============================================
# HELIUS HELPERS
# ============================================
def get_wallet_first_funding(wallet_address: str) -> Optional[dict]:
    """Get the first SOL transfer received by a wallet."""
    try:
        url = (f"{HELIUS_BASE}/addresses/{wallet_address}/transactions"
               f"?api-key={HELIUS_API_KEY}&limit=100&type=TRANSFER")
        r = requests.get(url, timeout=20)
        if r.status_code != 200:
            return None
        txs = r.json()
        if not txs:
            return None

        # Find earliest inbound SOL transfer
        earliest = None
        for tx in reversed(txs):  # oldest first
            transfers = tx.get("nativeTransfers", [])
            for t in transfers:
                if (t.get("toUserAccount") == wallet_address and
                        t.get("amount", 0) > 1000000):  # > 0.001 SOL
                    candidate = {
                        "sender": t["fromUserAccount"],
                        "timestamp": tx.get("timestamp", 0),
                        "amount_sol": t["amount"] / 1e9,
                        "signature": tx.get("signature", "")
                    }
                    if earliest is None or candidate["timestamp"] < earliest["timestamp"]:
                        earliest = candidate
        return earliest
    except Exception as e:
        print(f"FINGERPRINT: get_first_funding error {e}")
        return None

def is_cex_address(address: str) -> bool:
    return address in CEX_ADDRESSES

# ============================================
# CORE FINGERPRINT CLASS
# ============================================
class FundingFingerprint:
    def __init__(self):
        self._cache = {}  # wallet → (result, timestamp)

    def _get_cached(self, wallet: str) -> Optional[dict]:
        if wallet in self._cache:
            result, ts = self._cache[wallet]
            if time.time() - ts < CACHE_TTL:
                return result
        return None

    def _set_cache(self, wallet: str, result: dict):
        self._cache[wallet] = (result, time.time())

    async def trace_funding_source(self, wallet_address: str) -> dict:
        """Trace SOL funding chain back MAX_HOPS levels."""
        cached = self._get_cached(wallet_address)
        if cached:
            return cached

        trace_path = []
        current_wallet = wallet_address

        for hop in range(MAX_HOPS):
            funding = await asyncio.get_event_loop().run_in_executor(
                None, get_wallet_first_funding, current_wallet
            )
            if not funding:
                break

            funder = funding["sender"]
            is_cex = is_cex_address(funder)

            trace_path.append({
                "hop": hop + 1,
                "funder": funder,
                "timestamp": funding["timestamp"],
                "amount_sol": funding["amount_sol"],
                "is_cex": is_cex
            })

            # Store in DB for future lookups
            try:
                try:
                    conn = sqlite3.connect(DB_PATH, timeout=30)
                    conn.execute("PRAGMA busy_timeout=30000")
                    conn.execute("""
                        INSERT OR IGNORE INTO funding_history
                        (wallet_address, source_address, funding_time, amount_sol, hop_level, is_cex)
                        VALUES (?,?,?,?,?,?)
                    """, (current_wallet, funder, funding["timestamp"],
                          funding["amount_sol"], hop + 1, 1 if is_cex else 0))
                    conn.commit()
                    conn.close()
                except Exception:
                    pass
                conn.close()
            except Exception:
                pass

            if is_cex:
                trace_path[-1]["type"] = "CEX_WITHDRAWAL"
                break

            current_wallet = funder

        gen_zero = trace_path[-1]["funder"] if trace_path else None
        result = {
            "target": wallet_address,
            "gen_zero_source": gen_zero,
            "path": trace_path,
            "is_cex_source": trace_path[-1]["is_cex"] if trace_path else False,
            "first_funding_time": trace_path[0]["timestamp"] if trace_path else 0
        }
        self._set_cache(wallet_address, result)
        return result

    async def check_coincidence(self, trace_result: dict) -> list:
        """Find sibling wallets funded by same source in time window."""
        gen_source = trace_result.get("gen_zero_source")
        if not gen_source:
            return []

        base_time = trace_result.get("first_funding_time", 0)
        if not base_time:
            return []

        try:
            conn = sqlite3.connect(DB_PATH, timeout=30)
            conn.execute("PRAGMA busy_timeout=30000")
            rows = conn.execute("""
                SELECT wallet_address, funding_time FROM funding_history
                WHERE source_address = ?
                AND funding_time BETWEEN ? AND ?
                AND wallet_address != ?
            """, (gen_source,
                  base_time - COINCIDENCE_WINDOW_SECS,
                  base_time + COINCIDENCE_WINDOW_SECS,
                  trace_result["target"])).fetchall()
            conn.close()
            return [{"wallet": r[0], "funding_time": r[1]} for r in rows]
        except Exception as e:
            print(f"FINGERPRINT: coincidence check error {e}")
            return []

    def calculate_timing_variance(self, wallets_with_times: list) -> float:
        """Calculate how synchronized the funding was (seconds)."""
        if len(wallets_with_times) < 2:
            return 9999
        times = [w["funding_time"] for w in wallets_with_times]
        return max(times) - min(times)

    def assess_confidence(self, cluster_size: int, timing_variance: float,
                          is_cex: bool) -> str:
        """Rate cluster confidence."""
        if is_cex:
            if timing_variance < 10 and cluster_size >= 5:
                return "HIGH"
            if timing_variance < 30 and cluster_size >= 3:
                return "MEDIUM"
            return "LOW"
        else:
            # Non-CEX source = private insider wallet
            if cluster_size >= 5:
                return "HIGH"
            if cluster_size >= 3:
                return "MEDIUM"
            return "LOW"

    async def analyze_token_buyers(
        self,
        token_address: str,
        buyer_wallets: list,
        send_alert_func=None
    ) -> Optional[dict]:
        """
        Main entry point — analyze a list of wallets buying a token.
        Returns cluster info if insider pattern detected.
        """
        if not buyer_wallets:
            return None

        print(f"FINGERPRINT: Analyzing {len(buyer_wallets)} buyers for {token_address[:16]}...")

        # Trace each wallet's funding source
        traces = []
        for wallet in buyer_wallets[:10]:  # cap at 10 to save credits
            trace = await self.trace_funding_source(wallet)
            if trace.get("gen_zero_source"):
                traces.append(trace)
            await asyncio.sleep(0.2)  # rate limit

        if not traces:
            return None

        # Group by gen_zero_source
        source_groups = {}
        for trace in traces:
            src = trace["gen_zero_source"]
            if src not in source_groups:
                source_groups[src] = []
            source_groups[src].append(trace)

        # Find largest cluster
        best_cluster = max(source_groups.values(), key=len)
        if len(best_cluster) < MIN_CLUSTER_SIZE:
            return None

        gen_source = best_cluster[0]["gen_zero_source"]
        is_cex = best_cluster[0].get("is_cex_source", False)

        # Check coincidence timing
        coincident = await self.check_coincidence(best_cluster[0])
        all_wallets = best_cluster + coincident
        timing_var = self.calculate_timing_variance([
            {"funding_time": t["first_funding_time"]} for t in best_cluster
        ])

        # Assess confidence
        confidence = self.assess_confidence(len(all_wallets), timing_var, is_cex)

        cluster_result = {
            "token_address": token_address,
            "gen_source": gen_source,
            "cluster_size": len(all_wallets),
            "wallets": [t["target"] for t in best_cluster],
            "timing_variance_secs": timing_var,
            "is_cex_source": is_cex,
            "confidence": confidence
        }

        # Save to DB
        try:
            try:
                conn = sqlite3.connect(DB_PATH, timeout=30)
                conn.execute("PRAGMA busy_timeout=30000")
                conn.execute("""
                    INSERT OR REPLACE INTO insider_clusters
                    (token_address, gen_source, cluster_size, wallet_list,
                     timing_variance_secs, is_cex_source, confidence)
                    VALUES (?,?,?,?,?,?,?)
                """, (token_address, gen_source, len(all_wallets),
                      ",".join(cluster_result["wallets"]),
                      timing_var, 1 if is_cex else 0, confidence))
                conn.commit()
                conn.close()
            except Exception as e:
                print(f"FINGERPRINT: DB save error {e}")
        except Exception as e:
            print(f"FINGERPRINT: DB save error {e}")

        # Alert if meaningful
        if confidence in ("HIGH", "MEDIUM") and send_alert_func:
            src_type = "CEX" if is_cex else "PRIVATE WALLET"
            msg = (
                f"🕵️ INSIDER CLUSTER DETECTED\n\n"
                f"Token: {token_address[:16]}...\n"
                f"Cluster size: {len(all_wallets)} wallets\n"
                f"Source type: {src_type}\n"
                f"Timing variance: {timing_var:.0f}s\n"
                f"Confidence: {confidence}\n"
                f"Gen-zero source: {gen_source[:16]}..."
            )
            await send_alert_func(msg, personal_only=True)

        print(f"FINGERPRINT: {confidence} cluster — {len(all_wallets)} wallets "
              f"from {gen_source[:16]}... timing:{timing_var:.0f}s")
        return cluster_result

# ============================================
# UPDATE CLUSTER OUTCOME (call after trade closes)
# ============================================
def update_cluster_outcome(token_address: str, roi_pct: float):
    try:
        outcome = "win" if roi_pct >= 20 else "rug" if roi_pct <= -50 else "loss"
        try:
            conn = sqlite3.connect(DB_PATH, timeout=30)
            conn.execute("PRAGMA busy_timeout=30000")
            conn.execute("""
                UPDATE insider_clusters SET outcome=?, roi_pct=?
                WHERE token_address=?
            """, (outcome, roi_pct, token_address))
            conn.commit()
            conn.close()
        except Exception:
            pass
    except Exception as e:
        print(f"FINGERPRINT: outcome update error {e}")

# Singleton
fingerprint_detector = FundingFingerprint()

if __name__ == "__main__":
    setup_fingerprint_tables()
    print("Funding Fingerprint — tables initialized")
