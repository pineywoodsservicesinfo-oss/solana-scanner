import aiosqlite
import asyncio

DB_PATH = "scanner.db"

async def check():
    async with aiosqlite.connect(DB_PATH, timeout=60) as db:
        # How many blacklisted vs whitelisted
        cursor = await db.execute('''
            SELECT label, COUNT(*)
            FROM wallet_reputation
            GROUP BY label
        ''')
        rows = await cursor.fetchall()
        print("Wallet reputation breakdown:")
        for row in rows:
            print("  " + str(row[0]) + ": " + str(row[1]))

        # Most common categories in blacklist
        cursor = await db.execute('''
            SELECT category, notes, COUNT(*)
            FROM wallet_reputation
            WHERE label = "blacklisted"
            GROUP BY notes
            ORDER BY COUNT(*) DESC
            LIMIT 15
        ''')
        rows = await cursor.fetchall()
        print("")
        print("Top blacklist reasons:")
        for row in rows:
            print("  " + str(row[2]) + "x | " + str(row[1])[:60])

asyncio.run(check())