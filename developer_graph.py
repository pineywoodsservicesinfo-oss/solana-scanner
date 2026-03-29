# ============================================
# SOLANA SCANNER - DEVELOPER GRAPH v1
# Track token deployers, serial ruggers,
# wallet clusters and token families
# ============================================
import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import requests
import os
from datetime import datetime
from dotenv import load_dotenv
from database import DB_PATH

load_dotenv()
HELIUS_RPC_URL = os.getenv("HELIUS_RPC_URL")

# ============================================
# RISK THRESHOLDS
# ============================================
RUG_RATE_HARD_REJECT  = 0.60   # 60%+ rug rate = always block
RUG_RATE_SOFT_REJECT  = 0.40   # 40%+ rug rate = score penalty
WIN_RATE_BONUS        = 0.40   # 40%+ win rate = score bonus
MIN_TOKENS_FOR_SIGNAL = 2      # need at least 2 tokens to judge
FAST_LAUNCH_DAYS      = 3      # launching tokens < 3 days apart = red flag

# ============================================
# DATABASE INIT
# ============================================
async def init_developer_graph():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            CREATE TABLE IF NOT EXISTS token_deployers (
                token_address TEXT PRIMARY KEY,
                deployer_wallet TEXT,
                deployed_at TEXT,
                token_name TEXT,
                token_symbol TEXT,
                detected_at TEXT DEFAULT (datetime('now'))
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS deployer_portfolio (
                deployer_wallet TEXT,
                token_address TEXT,
                token_symbol TEXT,
                token_outcome TEXT,
                roi_pct REAL,
                detected_at TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (deployer_wallet, token_address)
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS deployer_reputation (
                deployer_wallet TEXT PRIMARY KEY,
                total_tokens INTEGER DEFAULT 0,
                rug_count INTEGER DEFAULT 0,
                win_count INTEGER DEFAULT 0,
                loss_count INTEGER DEFAULT 0,
                rug_rate REAL DEFAULT 0,
                win_rate REAL DEFAULT 0,
                avg_roi REAL DEFAULT 0,
                avg_days_between_launches REAL DEFAULT 0,
                risk_level TEXT DEFAULT 'unknown',
                last_updated TEXT DEFAULT (datetime('now'))
            )
        ''')
        await db.execute('''
            CREATE TABLE IF NOT EXISTS wallet_funding (
                wallet TEXT PRIMARY KEY,
                funded_by TEXT,
                funded_at TEXT,
                funding_amount_sol REAL,
                risk_flag INTEGER DEFAULT 0,
                detected_at TEXT DEFAULT (datetime('now'))
            )
        ''')
        await db.execute('''
            CREATE INDEX IF NOT EXISTS idx_deployer_wallet
            ON token_deployers(deployer_wallet)
        ''')
        await db.execute('''
            CREATE INDEX IF NOT EXISTS idx_portfolio_deployer
            ON deployer_portfolio(deployer_wallet)
        ''')
        print("Developer graph initialized")

# ============================================
# GET TOKEN DEPLOYER
# ============================================
def get_token_deployer(token_address: str) -> str:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [token_address, {"limit": 1, "commitment": "finalized"}]
        }
        resp = requests.post(HELIUS_RPC_URL, json=payload, timeout=10)
        sigs = resp.json().get("result", [])
        if not sigs:
            return ""
        sig = sigs[-1]["signature"]
        payload2 = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getTransaction",
            "params": [sig, {"encoding": "jsonParsed", "commitment": "finalized", "maxSupportedTransactionVersion": 0}]
        }
        resp2 = requests.post(HELIUS_RPC_URL, json=payload2, timeout=10)
        tx = resp2.json().get("result", {})
        if not tx:
            return ""
        accounts = tx.get("transaction", {}).get("message", {}).get("accountKeys", [])
        if accounts:
            first = accounts[0]
            if isinstance(first, dict):
                return first.get("pubkey", "")
            return str(first)
        return ""
    except Exception as e:
        print(f"Deployer fetch error: {e}")
        return ""

# ============================================
# GET WALLET FUNDING SOURCE
# ============================================
def get_funding_source(wallet_address: str) -> dict:
    try:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [wallet_address, {"limit": 5, "commitment": "finalized"}]
        }
        resp = requests.post(HELIUS_RPC_URL, json=payload, timeout=10)
        sigs = resp.json().get("result", [])
        if not sigs:
            return {}
        earliest_sig = sigs[-1]["signature"]
        payload2 = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getTransaction",
            "params": [earliest_sig, {"encoding": "jsonParsed", "commitment": "finalized", "maxSupportedTransactionVersion": 0}]
        }
        resp2 = requests.post(HELIUS_RPC_URL, json=payload2, timeout=10)
        tx = resp2.json().get("result", {})
        if not tx:
            return {}
        accounts = tx.get("transaction", {}).get("message", {}).get("accountKeys", [])
        if len(accounts) >= 2:
            funder = accounts[0]
            if isinstance(funder, dict):
                funder = funder.get("pubkey", "")
            funded_at = datetime.fromtimestamp(
                tx.get("blockTime", 0)
            ).isoformat() if tx.get("blockTime") else ""
            return {"funded_by": str(funder), "funded_at": funded_at}
        return {}
    except Exception as e:
        print(f"Funding source error: {e}")
        return {}

# ============================================
# SAVE DEPLOYER
# ============================================
async def save_token_deployer(
    token_address: str,
    deployer_wallet: str,
    token_name: str,
    token_symbol: str,
    deployed_at: str = ""
):
    if not deployer_wallet:
        return
    try:
        await enqueue_write('''
                INSERT OR IGNORE INTO token_deployers
                (token_address, deployer_wallet, deployed_at, token_name, token_symbol)
                VALUES (?, ?, ?, ?, ?)
            ''', (token_address, deployer_wallet, deployed_at, token_name, token_symbol))
        await enqueue_write('''
                INSERT OR IGNORE INTO deployer_portfolio
                (deployer_wallet, token_address, token_symbol, token_outcome)
                VALUES (?, ?, ?, 'pending')
            ''', (deployer_wallet, token_address, token_symbol))
        funding = get_funding_source(deployer_wallet)
        if funding.get("funded_by"):
            await enqueue_write('''
                    INSERT OR IGNORE INTO wallet_funding
                    (wallet, funded_by, funded_at)
                    VALUES (?, ?, ?)
                ''', (deployer_wallet, funding["funded_by"], funding.get("funded_at", "")))
    except Exception as e:
        print(f"Save deployer error: {e}")

# ============================================
# UPDATE DEPLOYER OUTCOME
# ============================================
async def update_deployer_outcome(
    token_address: str,
    outcome: str,
    roi_pct: float
):
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute(
                "SELECT deployer_wallet FROM token_deployers WHERE token_address = ?",
                (token_address,)
            )
            row = await cursor.fetchone()
            if not row:
                return
            deployer = row[0]
            await enqueue_write('''
                UPDATE deployer_portfolio
                SET token_outcome = ?, roi_pct = ?
                WHERE deployer_wallet = ? AND token_address = ?
            ''', (outcome, roi_pct, deployer, token_address))
            cursor2 = await db.execute('''
                SELECT token_outcome, roi_pct, detected_at
                FROM deployer_portfolio
                WHERE deployer_wallet = ?
                AND token_outcome != 'pending'
                ORDER BY detected_at ASC
            ''', (deployer,))
            all_tokens = await cursor2.fetchall()
            total = len(all_tokens)
            if total == 0:
                await db.commit()
                return
            rugs   = sum(1 for t in all_tokens if t[0] == 'rug')
            wins   = sum(1 for t in all_tokens if t[0] == 'win')
            losses = sum(1 for t in all_tokens if t[0] == 'loss')
            rois   = [t[1] for t in all_tokens if t[1] is not None]
            avg_roi  = sum(rois) / len(rois) if rois else 0
            rug_rate = rugs / total
            win_rate = wins / total
            dates = [t[2] for t in all_tokens if t[2]]
            avg_days = 0
            if len(dates) >= 2:
                from datetime import datetime as dt
                parsed = sorted([dt.fromisoformat(d) for d in dates])
                gaps = [(parsed[i+1]-parsed[i]).days for i in range(len(parsed)-1)]
                avg_days = sum(gaps) / len(gaps) if gaps else 0
            if total < MIN_TOKENS_FOR_SIGNAL:
                risk_level = "unknown"
            elif rug_rate >= RUG_RATE_HARD_REJECT:
                risk_level = "SERIAL_RUGGER"
            elif rug_rate >= RUG_RATE_SOFT_REJECT:
                risk_level = "HIGH_RISK"
            elif win_rate >= WIN_RATE_BONUS and avg_roi > 20:
                risk_level = "TRUSTED"
            elif win_rate >= 0.3:
                risk_level = "MODERATE"
            else:
                risk_level = "LOW_QUALITY"
            await enqueue_write('''
                INSERT OR REPLACE INTO deployer_reputation
                (deployer_wallet, total_tokens, rug_count, win_count, loss_count,
                 rug_rate, win_rate, avg_roi, avg_days_between_launches, risk_level, last_updated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ''', (deployer, total, rugs, wins, losses,
                  rug_rate, win_rate, avg_roi, avg_days, risk_level))
            if risk_level in ("SERIAL_RUGGER", "HIGH_RISK"):
                print(f"DEV FLAGGED: {deployer[:8]}... | {risk_level} | {rugs}/{total} rugs")
            elif risk_level == "TRUSTED":
                print(f"DEV TRUSTED: {deployer[:8]}... | {wins}/{total} wins | avg {avg_roi:.1f}%")
    except Exception as e:
        print(f"Update deployer outcome error: {e}")

# ============================================
# CHECK DEVELOPER REPUTATION
# ============================================
async def check_developer_reputation(token_address: str) -> dict:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute(
                "SELECT deployer_wallet FROM token_deployers WHERE token_address = ?",
                (token_address,)
            )
            row = await cursor.fetchone()
            if not row:
                return {"score_adjustment": 0, "risk_level": "unknown", "flags": []}
            deployer = row[0]
            cursor2 = await db.execute(
                "SELECT * FROM deployer_reputation WHERE deployer_wallet = ?",
                (deployer,)
            )
            rep = await cursor2.fetchone()
            if not rep:
                cursor3 = await db.execute(
                    "SELECT COUNT(*) FROM deployer_portfolio WHERE deployer_wallet = ?",
                    (deployer,)
                )
                count = (await cursor3.fetchone())[0]
                if count >= MIN_TOKENS_FOR_SIGNAL:
                    return {"score_adjustment": -5, "risk_level": "unknown",
                            "flags": [f"DEV: {count} tokens, no outcome data yet"]}
                return {"score_adjustment": 0, "risk_level": "unknown", "flags": []}
            (wallet, total, rugs, wins, losses,
             rug_rate, win_rate, avg_roi, avg_days, risk_level, _) = rep
            score_adj = 0
            flags = []
            if risk_level == "SERIAL_RUGGER":
                score_adj = -999
                flags.append(f"SERIAL RUGGER: {rugs}/{total} rugs ({rug_rate:.0%})")
            elif risk_level == "HIGH_RISK":
                score_adj = -30
                flags.append(f"HIGH RISK DEV: {rug_rate:.0%} rug rate")
            elif risk_level == "TRUSTED":
                score_adj = +15
                flags.append(f"TRUSTED DEV: {win_rate:.0%} WR | avg +{avg_roi:.0f}%")
            elif risk_level == "LOW_QUALITY":
                score_adj = -10
                flags.append(f"LOW QUALITY DEV: {win_rate:.0%} WR")
            if avg_days > 0 and avg_days < FAST_LAUNCH_DAYS and total >= 3:
                score_adj -= 10
                flags.append(f"FAST LAUNCHER: {avg_days:.1f} days between tokens")
            cursor4 = await db.execute(
                "SELECT risk_flag, funded_by FROM wallet_funding WHERE wallet = ?",
                (deployer,)
            )
            funding = await cursor4.fetchone()
            if funding and funding[0] == 1:
                score_adj -= 20
                flags.append(f"FUNDED BY FLAGGED WALLET: {funding[1][:8]}...")
            return {
                "score_adjustment": score_adj,
                "risk_level": risk_level,
                "deployer": deployer,
                "total_tokens": total,
                "rug_rate": rug_rate,
                "win_rate": win_rate,
                "flags": flags
            }
    except Exception as e:
        print(f"Check dev reputation error: {e}")
        return {"score_adjustment": 0, "risk_level": "unknown", "flags": []}

# ============================================
# GET DEVELOPER STATS (for dashboard)
# ============================================
async def get_developer_stats() -> dict:
    try:
        async with aiosqlite.connect(DB_PATH, timeout=60) as db:
            cursor = await db.execute("SELECT COUNT(*) FROM token_deployers")
            total_devs = (await cursor.fetchone())[0]
            cursor = await db.execute(
                "SELECT COUNT(*) FROM deployer_reputation WHERE risk_level = 'SERIAL_RUGGER'"
            )
            serial_ruggers = (await cursor.fetchone())[0]
            cursor = await db.execute(
                "SELECT COUNT(*) FROM deployer_reputation WHERE risk_level = 'TRUSTED'"
            )
            trusted = (await cursor.fetchone())[0]
            cursor = await db.execute('''
                SELECT deployer_wallet, total_tokens, rug_count, rug_rate, risk_level
                FROM deployer_reputation
                WHERE risk_level = 'SERIAL_RUGGER'
                ORDER BY rug_count DESC LIMIT 10
            ''')
            top_ruggers = await cursor.fetchall()
            cursor = await db.execute('''
                SELECT deployer_wallet, total_tokens, win_count, win_rate, avg_roi
                FROM deployer_reputation
                WHERE risk_level = 'TRUSTED'
                ORDER BY win_rate DESC LIMIT 10
            ''')
            top_trusted = await cursor.fetchall()
            return {
                "total_devs": total_devs,
                "serial_ruggers": serial_ruggers,
                "trusted": trusted,
                "top_ruggers": top_ruggers,
                "top_trusted": top_trusted
            }
    except Exception as e:
        print(f"Dev stats error: {e}")
        return {}
