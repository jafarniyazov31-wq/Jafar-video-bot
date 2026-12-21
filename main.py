
import os
import asyncio
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

TOKEN = os.getenv("BOT_TOKEN")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Salom! JAFAR VIDEO BOT\n\n"
        "YouTube video havolasini yuboring.\n"
        "Bot videoni yuklab sizga yuboradi."
    )

def download_video(url, folder):
    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": str(Path(folder) / "video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "max_filesize": 49 * 1024 * 1024,
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        return Path(ydl.prepare_filename(info))

async def get_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()
    host = urlparse(url).hostname or ""

    if host not in ("youtube.com", "www.youtube.com",
                    "m.youtube.com", "youtu.be", "www.youtu.be"):
        await update.message.reply_text("❌ YouTube havolasini yuboring.")
        return

    msg = await update.message.reply_text("⏳ Video yuklanmoqda...")

    try:
        with tempfile.TemporaryDirectory() as folder:
            path = await asyncio.to_thread(download_video, url, folder)

            if not path.exists():
                raise Exception("Video fayli topilmadi.")

            await msg.edit_text("📤 Video Telegramga yuborilmoqda...")

            with path.open("rb") as video:
                await update.message.reply_video(
                    video=video,
                    caption="✅ JAFAR VIDEO BOT"
                )

            await msg.delete()

    except Exception as e:
        await msg.edit_text(
            "❌ Video yuklanmadi.\n"
            "Boshqa ruxsat etilgan havolani sinab ko‘ring."
        )

async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN sozlanmagan!")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, get_video)
    )

    print("JAFAR VIDEO BOT ISHLAMOQDA!")
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(main())
