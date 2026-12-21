
import os
import asyncio
import logging
import sqlite3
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

# GitHub Secrets ichida ADMIN_IDS nomi bilan ID yoziladi.
ADMIN_IDS = [
    int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()
]

DB_NAME = "bot.db"
MAX_SIZE = 49 * 1024 * 1024

ALLOWED_DOMAINS = (
    "instagram.com",
    "pin.it",
    "pinterest.com",
)

logging.basicConfig(level=logging.INFO)


def db():
    return sqlite3.connect(DB_NAME)


def init_db():
    con = db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            blocked INTEGER DEFAULT 0
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS downloads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    con.commit()
    con.close()


def is_admin(user_id):
    return user_id in ADMIN_IDS


def is_blocked(user_id):
    con = db()
    row = con.execute(
        "SELECT blocked FROM users WHERE user_id=?",
        (user_id,)
    ).fetchone()
    con.close()
    return bool(row and row[0])


def add_user(user_id):
    con = db()
    con.execute(
        "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
        (user_id,)
    )
    con.commit()
    con.close()


def save_download(user_id):
    con = db()
    con.execute(
        "INSERT INTO downloads(user_id) VALUES(?)",
        (user_id,)
    )
    con.commit()
    con.close()


def valid_url(url):
    host = (urlparse(url).hostname or "").lower()
    return any(
        host == domain or host.endswith("." + domain)
        for domain in ALLOWED_DOMAINS
    )


def download_video(url, folder):
    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": str(Path(folder) / "video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "merge_output_format": "mp4",
        "socket_timeout": 30,
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)

        filepath = info.get("filepath")

        if not filepath:
            downloads = info.get("requested_downloads") or []
            if downloads:
                filepath = downloads[0].get("filepath")

        if not filepath:
            filepath = ydl.prepare_filename(info)

        path = Path(filepath)

        if not path.exists():
            candidates = list(Path(folder).glob("video.*"))
            if not candidates:
                raise FileNotFoundError("Video topilmadi")
            path = candidates[0]

        if path.stat().st_size > MAX_SIZE:
            raise ValueError("Video hajmi juda katta")

        return path


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    add_user(user_id)

    await update.message.reply_text(
        "👋 Salom! JAFAR VIDEO BOT\n\n"
        "📥 Instagram yoki Pinterest video havolasini yuboring.\n\n"
        "❌ YouTube havolalari qabul qilinmaydi."
    )


async def get_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    url = update.message.text.strip()

    if context.user_data.get("broadcast"):
        if not is_admin(user_id):
            return

        context.user_data["broadcast"] = False
        await broadcast(update, context)
        return

    add_user(user_id)

    if is_blocked(user_id):
        await update.message.reply_text("⛔ Siz botdan foydalanishdan bloklangansiz.")
        return

    if not valid_url(url):
        await update.message.reply_text(
            "❌ Faqat Instagram yoki Pinterest havolasini yuboring."
        )
        return

    msg = await update.message.reply_text("⏳ Video yuklanmoqda...")

    try:
        with tempfile.TemporaryDirectory() as folder:
            path = await asyncio.to_thread(
                download_video, url, folder
            )

            await msg.edit_text("📤 Video yuborilmoqda...")

            with path.open("rb") as video:
                await update.message.reply_video(
                    video=video,
                    caption="✅ JAFAR VIDEO BOT"
                )

            save_download(user_id)
            await msg.delete()

    except Exception:
        logging.exception("Video yuklashda xatolik")
        await msg.edit_text(
            "❌ Video yuklanmadi.\n"
            "Havola ochiq ekanini va video yuklashga ruxsat borligini tekshiring."
        )


async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    await update.message.reply_text(
        "👑 ADMIN PANEL\n\n"
        "/stats - Umumiy statistika\n"
        "/daily - Bugungi yuklashlar\n"
        "/broadcast - Hammaga xabar yuborish\n"
        "/block ID - Foydalanuvchini bloklash\n"
        "/unblock ID - Blokdan chiqarish\n"
        "/cancel - Bekor qilish"
    )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    con = db()
    users = con.execute(
        "SELECT COUNT(*) FROM users"
    ).fetchone()[0]
    downloads = con.execute(
        "SELECT COUNT(*) FROM downloads"
    ).fetchone()[0]
    con.close()

    await update.message.reply_text(
        f"📊 STATISTIKA\n\n"
        f"👥 Foydalanuvchilar: {users}\n"
        f"📥 Yuklashlar: {downloads}"
    )


async def daily(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    con = db()
    count = con.execute("""
        SELECT COUNT(*) FROM downloads
        WHERE date(created_at) = date('now')
    """).fetchone()[0]
    con.close()

    await update.message.reply_text(
        f"📅 Bugungi yuklashlar: {count}"
    )


async def block(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    if not context.args:
        await update.message.reply_text("Foydalanish: /block USER_ID")
        return

    try:
        uid = int(context.args[0])
        con = db()
        con.execute(
            "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
            (uid,)
        )
        con.execute(
            "UPDATE users SET blocked=1 WHERE user_id=?",
            (uid,)
        )
        con.commit()
        con.close()
        await update.message.reply_text("⛔ Foydalanuvchi bloklandi.")
    except ValueError:
        await update.message.reply_text("ID raqam bo‘lishi kerak.")


async def unblock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    if not context.args:
        await update.message.reply_text("Foydalanish: /unblock USER_ID")
        return

    try:
        uid = int(context.args[0])
        con = db()
        con.execute(
            "UPDATE users SET blocked=0 WHERE user_id=?",
            (uid,)
        )
        con.commit()
        con.close()
        await update.message.reply_text("✅ Blokdan chiqarildi.")
    except ValueError:
        await update.message.reply_text("ID raqam bo‘lishi kerak.")


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    message = update.message.text

    con = db()
    users = con.execute(
        "SELECT user_id FROM users WHERE blocked=0"
    ).fetchall()
    con.close()

    success = 0
    failed = 0

    for (uid,) in users:
        try:
            await context.bot.send_message(
                chat_id=uid,
                text=message
            )
            success += 1
        except Exception:
            failed += 1

        await asyncio.sleep(0.05)

    await update.message.reply_text(
        f"📢 Xabar yuborildi!\n"
        f"✅ Yetkazildi: {success}\n"
        f"❌ Yetkazilmadi: {failed}"
    )


async def broadcast_start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not is_admin(update.effective_user.id):
        return

    context.user_data["broadcast"] = True
    await update.message.reply_text(
        "📢 Hammaga yuboriladigan xabarni yozing.\n"
        "Bekor qilish: /cancel"
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["broadcast"] = False
    await update.message.reply_text("❌ Bekor qilindi.")


def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN sozlanmagan!")

    init_db()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("daily", daily))
    app.add_handler(CommandHandler("block", block))
    app.add_handler(CommandHandler("unblock", unblock))
    app.add_handler(CommandHandler("broadcast", broadcast_start))
    app.add_handler(CommandHandler("cancel", cancel))

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            get_video
        )
    )

    print("JAFAR VIDEO BOT ISHLAMOQDA!")
    app.run_polling()


if __name__ == "__main__":
    main()
