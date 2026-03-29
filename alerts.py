# ============================================
# SOLANA SCANNER - ALERTS v3
# public=True  → public channel only
# personal_only=True → personal only
# default → personal only (safe default)
# ============================================
import os
import asyncio
from dotenv import load_dotenv
from telegram import Bot
load_dotenv()

TELEGRAM_BOT_TOKEN   = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID     = os.getenv("TELEGRAM_CHAT_ID")      # public channel
TELEGRAM_PERSONAL_ID = os.getenv("TELEGRAM_PERSONAL_ID")  # personal channel

_bot = None
def get_bot():
    global _bot
    if _bot is None:
        _bot = Bot(token=TELEGRAM_BOT_TOKEN)
    return _bot

async def _send(chat_id: str, message: str):
    try:
        bot = get_bot()
        if len(message) > 4000:
            chunks = [message[i:i+4000] for i in range(0, len(message), 4000)]
            for chunk in chunks:
                await bot.send_message(chat_id=chat_id, text=chunk)
                await asyncio.sleep(0.5)
        else:
            await bot.send_message(chat_id=chat_id, text=message)
    except Exception as e:
        print("Alert send error: " + str(e))

async def send_alert(message: str, personal_only: bool = False, public: bool = False):
    """
    personal_only=True  → personal channel only
    public=True         → public channel only  
    default             → personal channel only (safe)
    both=True           → send to both (use sparingly)
    """
    try:
        if public and TELEGRAM_CHAT_ID:
            await _send(TELEGRAM_CHAT_ID, message)
        elif not public:
            if TELEGRAM_PERSONAL_ID:
                await _send(TELEGRAM_PERSONAL_ID, message)

    except Exception as e:
        print("Alert error: " + str(e))

async def send_both(message: str):
    """Send to both channels — use for critical alerts only"""
    if TELEGRAM_PERSONAL_ID:
        await _send(TELEGRAM_PERSONAL_ID, message)
    if TELEGRAM_CHAT_ID:
        await _send(TELEGRAM_CHAT_ID, message)

async def test_alert():
    await send_alert("Personal channel working ✅", personal_only=True)
    if TELEGRAM_CHAT_ID:
        await send_alert("Public channel working ✅", public=True)

if __name__ == "__main__":
    asyncio.run(test_alert())
