import aiosqlite
import asyncio

async def check():
    async with aiosqlite.connect("scanner.db") as db:
        cursor = await db.execute("SELECT COUNT(*) FROM performance")
        total = (await cursor.fetchone())[0]
        print("Total records: " + str(total))

        cursor = await db.execute("SELECT COUNT(*) FROM performance WHERE checked_1hr = 1")
        checked_1hr = (await cursor.fetchone())[0]
        print("1hr checked: " + str(checked_1hr))

        cursor = await db.execute("SELECT COUNT(*) FROM performance WHERE checked_4hr = 1")
        checked_4hr = (await cursor.fetchone())[0]
        print("4hr checked: " + str(checked_4hr))

        cursor = await db.execute("SELECT COUNT(*) FROM performance WHERE checked_24hr = 1")
        checked_24hr = (await cursor.fetchone())[0]
        print("24hr checked: " + str(checked_24hr))

        cursor = await db.execute('''
            SELECT symbol, roi_1hr, roi_4hr, alerted_at
            FROM performance
            ORDER BY alerted_at DESC LIMIT 5
        ''')
        rows = await cursor.fetchall()
        print("")
        print("Most recent 5 alerts:")
        for row in rows:
            print(row)

asyncio.run(check())