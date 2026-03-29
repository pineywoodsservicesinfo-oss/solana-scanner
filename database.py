# ============================================
# SOLANA SCANNER - DATABASE v2
# ============================================

import aiosqlite
from db_writer import enqueue_write, enqueue_write_sync
import asyncio
from datetime import datetime

DB_PATH = "scanner.db"


# ============================================
# INITIALIZE ALL TABLES
# ============================================

async def init_db():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        # Performance pragmas
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA busy_timeout=30000")
        await db.execute("PRAGMA synchronous=NORMAL")
        await db.execute("PRAGMA cache_size=-64000")
        await db.execute("PRAGMA temp_store=MEMORY")

        # --- TOKENS TABLE ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS tokens (
                address TEXT PRIMARY KEY,
                name TEXT,
                symbol TEXT,
                score INTEGER,
                market_cap REAL,
                liquidity REAL,
                volume_1hr REAL,
                volume_24hr REAL,
                price_usd REAL,
                price_change_1hr REAL,
                price_change_6hr REAL,
                price_change_24hr REAL,
                buy_ratio REAL,
                holders INTEGER,
                token_type TEXT,
                detected_at TEXT,
                alerted INTEGER DEFAULT 0,
                sol_price_at_detection REAL DEFAULT 80
            )
        ''')

        # --- WALLETS TABLE ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS wallets (
                address TEXT PRIMARY KEY,
                times_seen INTEGER DEFAULT 1,
                wins INTEGER DEFAULT 0,
                losses INTEGER DEFAULT 0,
                total_roi REAL DEFAULT 0,
                first_seen TEXT,
                last_seen TEXT,
                is_smart_money INTEGER DEFAULT 0
            )
        ''')

        # --- WALLET TOKENS LINK TABLE ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS wallet_tokens (
                wallet_address TEXT,
                token_address TEXT,
                bought_at TEXT,
                entry_market_cap REAL,
                PRIMARY KEY (wallet_address, token_address)
            )
        ''')

        # --- PERFORMANCE TABLE ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS performance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                token_name TEXT,
                symbol TEXT,
                score INTEGER,
                market_cap_at_alert REAL,
                price_at_alert REAL,
                market_cap_1hr REAL DEFAULT 0,
                market_cap_4hr REAL DEFAULT 0,
                market_cap_24hr REAL DEFAULT 0,
                roi_1hr REAL DEFAULT 0,
                roi_4hr REAL DEFAULT 0,
                roi_24hr REAL DEFAULT 0,
                token_type TEXT,
                alerted_at TEXT,
                checked_1hr INTEGER DEFAULT 0,
                checked_4hr INTEGER DEFAULT 0,
                checked_24hr INTEGER DEFAULT 0,
                result TEXT DEFAULT "pending"
            )
        ''')

        # --- WALLET REPUTATION TABLE ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS wallet_reputation (
                address TEXT PRIMARY KEY,
                label TEXT DEFAULT "neutral",
                category TEXT DEFAULT "unknown",
                times_rugged INTEGER DEFAULT 0,
                times_bundled INTEGER DEFAULT 0,
                times_won INTEGER DEFAULT 0,
                total_appearances INTEGER DEFAULT 0,
                notes TEXT DEFAULT "",
                manually_flagged INTEGER DEFAULT 0,
                added_at TEXT,
                updated_at TEXT
            )
        ''')

        # --- ALERTS HISTORY TABLE ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS alerts_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_address TEXT,
                token_name TEXT,
                symbol TEXT,
                score INTEGER,
                token_type TEXT,
                market_cap REAL,
                alerted_at TEXT,
                UNIQUE(token_address, alerted_at)
            )
        ''')

        # --- SMART MONEY ALERTS TABLE ---
        await db.execute('''
            CREATE TABLE IF NOT EXISTS smart_money_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                wallet_address TEXT,
                token_address TEXT,
                token_name TEXT,
                entry_market_cap REAL,
                detected_at TEXT
            )
        ''')

        print("Database initialized - all tables ready")


# ============================================
# TOKEN OPERATIONS
# ============================================

async def save_token(token_data: dict, score: int, token_type: str, alerted: bool):
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            INSERT OR REPLACE INTO tokens
            (address, name, symbol, score, market_cap, liquidity,
             volume_1hr, volume_24hr, price_usd, price_change_1hr,
             price_change_6hr, price_change_24hr, buy_ratio, holders,
             token_type, detected_at, alerted, sol_price_at_detection)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            token_data.get("address", ""),
            token_data.get("name", "Unknown"),
            token_data.get("symbol", "???"),
            score,
            token_data.get("market_cap", 0),
            token_data.get("liquidity_usd", 0),
            token_data.get("volume_1hr", 0),
            token_data.get("volume_24hr", 0),
            token_data.get("price_usd", 0),
            token_data.get("price_change_1hr", 0),
            token_data.get("price_change_6hr", 0),
            token_data.get("price_change_24hr", 0),
            token_data.get("buy_sell_ratio", 0),
            token_data.get("holders", 0),
            token_type,
            datetime.now().isoformat(),
            1 if alerted else 0,
            token_data.get("sol_price", 80)
        ))


async def get_recent_tokens(limit: int = 50) -> list:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT address, name, symbol, score, market_cap,
                   token_type, detected_at, alerted
            FROM tokens
            ORDER BY detected_at DESC
            LIMIT ?
        ''', (limit,))
        return await cursor.fetchall()


async def get_alerted_tokens(limit: int = 50) -> list:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT address, name, symbol, score, market_cap,
                   token_type, detected_at
            FROM tokens
            WHERE alerted = 1
            ORDER BY detected_at DESC
            LIMIT ?
        ''', (limit,))
        return await cursor.fetchall()


# ============================================
# WALLET OPERATIONS
# ============================================

async def save_wallet(wallet_address: str, token_address: str, entry_market_cap: float):
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            INSERT INTO wallets (address, times_seen, first_seen, last_seen)
            VALUES (?, 1, ?, ?)
            ON CONFLICT(address) DO UPDATE SET
                times_seen = times_seen + 1,
                last_seen = ?
        ''', (
            wallet_address,
            datetime.now().isoformat(),
            datetime.now().isoformat(),
            datetime.now().isoformat()
        ))

        await db.execute('''
            INSERT OR IGNORE INTO wallet_tokens
            (wallet_address, token_address, bought_at, entry_market_cap)
            VALUES (?, ?, ?, ?)
        ''', (
            wallet_address,
            token_address,
            datetime.now().isoformat(),
            entry_market_cap
        ))



async def get_smart_money_wallets() -> list:
    # FIXED: require real win rate not just activity
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT w.address
            FROM wallets w
            LEFT JOIN wallet_reputation r ON w.address = r.address
            WHERE (w.wins + w.losses) >= 5
            AND w.wins >= 3
            AND CAST(w.wins AS FLOAT) / (w.wins + w.losses) >= 0.50
            AND (r.label IS NULL OR r.label != "blacklisted")
            ORDER BY CAST(w.wins AS FLOAT) / (w.wins + w.losses) DESC
        ''')
        rows = await cursor.fetchall()
        return [row[0] for row in rows]


async def get_wallet_stats(wallet_address: str):
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT address, times_seen, wins, losses,
                   total_roi, first_seen, last_seen
            FROM wallets WHERE address = ?
        ''', (wallet_address,))
        return await cursor.fetchone()


async def get_top_wallets(limit: int = 20) -> list:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT w.address, w.times_seen, w.wins, w.total_roi, w.last_seen
            FROM wallets w
            LEFT JOIN wallet_reputation r ON w.address = r.address
            WHERE (r.label IS NULL OR r.label != "blacklisted")
            ORDER BY w.times_seen DESC
            LIMIT ?
        ''', (limit,))
        return await cursor.fetchall()


async def update_wallet_outcome(wallet_address: str, outcome: str, roi: float):
    if outcome == "win":
        await enqueue_write('''
                UPDATE wallets SET
                    wins = wins + 1,
                    total_roi = total_roi + ?,
                    is_smart_money = CASE
                        WHEN (wins + 1) >= 3
                        AND CAST(wins + 1 AS FLOAT) / (wins + 1 + losses) >= 0.50
                        THEN 1
                        ELSE is_smart_money
                    END
                WHERE address = ?
            ''', (roi, wallet_address))
    elif outcome == "loss":
        await enqueue_write('''
                UPDATE wallets SET
                    losses = losses + 1,
                    total_roi = total_roi + ?,
                    is_smart_money = CASE
                        WHEN CAST(wins AS FLOAT) / (wins + losses + 1) < 0.50
                        THEN 0
                        ELSE is_smart_money
                    END
                WHERE address = ?
            ''', (roi, wallet_address))


# ============================================
# ALERTS HISTORY OPERATIONS
# ============================================

async def save_alert_history(token_address: str, token_name: str,
                              symbol: str, score: int,
                              token_type: str, market_cap: float):
    await enqueue_write('''
            INSERT OR IGNORE INTO alerts_history
            (token_address, token_name, symbol, score, token_type, market_cap, alerted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            token_address,
            token_name,
            symbol,
            score,
            token_type,
            market_cap,
            datetime.now().isoformat()
        ))


async def was_recently_alerted(token_address: str, hours: int = 6) -> bool:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT COUNT(*) FROM alerts_history
            WHERE token_address = ?
            AND alerted_at > datetime("now", "-" || ? || " hours")
        ''', (token_address, hours))
        count = (await cursor.fetchone())[0]
        return count > 0


async def get_alerts_today() -> list:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('''
            SELECT token_name, symbol, score, token_type, market_cap, alerted_at
            FROM alerts_history
            WHERE alerted_at > datetime("now", "-24 hours")
            ORDER BY alerted_at DESC
        ''')
        return await cursor.fetchall()


# ============================================
# SMART MONEY ALERT OPERATIONS
# ============================================

async def save_smart_money_alert(wallet_address: str, token_address: str,
                                  token_name: str, entry_market_cap: float):
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        await db.execute('''
            INSERT INTO smart_money_alerts
            (wallet_address, token_address, token_name, entry_market_cap, detected_at)
            VALUES (?, ?, ?, ?, ?)
        ''', (
            wallet_address,
            token_address,
            token_name,
            entry_market_cap,
            datetime.now().isoformat()
        ))


# ============================================
# DATABASE STATS
# ============================================

async def get_db_stats() -> dict:
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        cursor = await db.execute('SELECT COUNT(*) FROM tokens')
        total_tokens = (await cursor.fetchone())[0]

        cursor = await db.execute('SELECT COUNT(*) FROM tokens WHERE alerted = 1')
        total_alerted = (await cursor.fetchone())[0]

        cursor = await db.execute('SELECT COUNT(*) FROM wallets')
        total_wallets = (await cursor.fetchone())[0]

        cursor = await db.execute(
            'SELECT COUNT(*) FROM wallet_reputation WHERE label = "blacklisted"'
        )
        blacklisted = (await cursor.fetchone())[0]

        cursor = await db.execute(
            'SELECT COUNT(*) FROM wallet_reputation WHERE label = "whitelisted"'
        )
        whitelisted = (await cursor.fetchone())[0]

        cursor = await db.execute('SELECT COUNT(*) FROM performance')
        total_tracked = (await cursor.fetchone())[0]

        return {
            "total_tokens_seen": total_tokens,
            "total_alerted": total_alerted,
            "total_wallets": total_wallets,
            "blacklisted_wallets": blacklisted,
            "whitelisted_wallets": whitelisted,
            "performance_tracked": total_tracked
        }


if __name__ == "__main__":
    asyncio.run(init_db())
    print("Database ready")