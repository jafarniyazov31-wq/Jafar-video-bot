
import os
import re
import asyncio
import logging
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime, timezone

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

# Admin ID
ADMIN_IDS = [8945789723]

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

DB = "bot.db"


# DATABASE
def db():
    return sqlite3.connect(DB)


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                blocked INTEGER DEFAULT 0,
                joined_at TEXT
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS downloads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                created_at TEXT
            )
        """)


def save_user(user):
    with db() as con:
        con.execute("""
            INSERT OR IGNORE INTO users
            (user_id, username, joined_at)
            VALUES (?, ?, ?)
        """, (
            user.id,
            user.username or "",
            datetime.now(timezone.utc).isoformat()
        ))
        con.execute("""
            UPDATE users SET username=? WHERE user_id=?
        """, (user.username or "", user.id))


def is_blocked(user_id):
    with db() as con:
        row = con.execute(
            "SELECT blocked FROM users WHERE user_id=?",
            (user_id,)
        ).fetchone()
        return bool(row and row[0])


def is_admin(user_id):
    return user_id in ADMIN_IDS


# START
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_user(user)

    if is_blocked(user.id):
        return

    await update.message.reply_text(
        "👋 JAFAR VIDEO BOT\n\n"
        "Instagram yoki YouTube havolasini yuboring.\n"
        "📥 Bot videoni yuklab beradi."
    )


# ADMIN PANEL
async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    await update.message.reply_text(
        "👑 JAFAR ADMIN PANEL\n\n"
        "/stats - Umumiy statistika\n"
        "/daily - Kunlik yuklamalar\n"
        "/broadcast - Hammaga xabar yuborish\n"
        "/block ID - Foydalanuvchini bloklash\n"
        "/unblock ID - Blokdan chiqarish\n"
        "/cancel - Bekor qilish"
    )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    with db() as con:
        users = con.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        downloads = con.execute(
            "SELECT COUNT(*) FROM downloads"
        ).fetchone()[0]

        blocked = con.execute(
            "SELECT COUNT(*) FROM users WHERE blocked=1"
        ).fetchone()[0]

    await update.message.reply_text(
        f"📊 STATISTIKA\n\n"
        f"👥 Foydalanuvchilar: {users}\n"
        f"📥 Jami yuklamalar: {downloads}\n"
        f"🚫 Bloklanganlar: {blocked}"
    )


async def daily(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    today = datetime.now(timezone.utc).date().isoformat()

    with db() as con:
        count = con.execute(
            "SELECT COUNT(*) FROM downloads "
            "WHERE substr(created_at, 1, 10)=?",
            (today,)
        ).fetchone()[0]

    await update.message.reply_text(
        f"📅 Bugungi yuklamalar: {count}"
    )


async def block_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    if not context.args:
        await update.message.reply_text("Ishlatish: /block USER_ID")
        return

    try:
        uid = int(context.args[0])
        if is_admin(uid):
            await update.message.reply_text("Adminni bloklab bo'lmaydi.")
            return

        with db() as con:
            con.execute(
                "UPDATE users SET blocked=1 WHERE user_id=?",
                (uid,)
            )

        await update.message.reply_text("🚫 Bloklash bajarildi.")
    except ValueError:
        await update.message.reply_text("ID noto'g'ri.")


async def unblock_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    if not context.args:
        await update.message.reply_text("Ishlatish: /unblock USER_ID")
        return

    try:
        uid = int(context.args[0])

        with db() as con:
            con.execute(
                "UPDATE users SET blocked=0 WHERE user_id=?",
                (uid,)
            )

        await update.message.reply_text("✅ Blokdan chiqarildi.")
    except ValueError:
        await update.message.reply_text("ID noto'g'ri.")


# BROADCAST
async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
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


async def send_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get("broadcast"):
        return False

    if not is_admin(update.effective_user.id):
        return False

    context.user_data["broadcast"] = False
    message = update.message.text

    with db() as con:
        users = con.execute(
            "SELECT user_id FROM users WHERE blocked=0"
        ).fetchall()

    sent = 0

    for (uid,) in users:
        try:
            await context.bot.send_message(
                chat_id=uid,
                text=message
            )
            sent += 1
        except Exception:
            logger.warning("Xabar yuborilmadi: %s", uid)

    await update.message.reply_text(
        f"✅ Yuborildi: {sent}/{len(users)}"
    )
    return True


# VIDEO DOWNLOAD
ALLOWED_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "instagram.com",
)


def valid_url(url):
    try:
        host = (urlparse(url).hostname or "").lower()
        return any(
            host == domain or host.endswith("." + domain)
            for domain in ALLOWED_DOMAINS
        )
    except Exception:
        return False


def download_video(url, folder):
    options = {
        "format": "best[ext=mp4]/best",
        "outtmpl": str(Path(folder) / "video.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "max_filesize": 49 * 1024 * 1024,
        "retries": 3,
        "socket_timeout": 30,
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)

        files = list(Path(folder).glob("video.*"))

        if not files:
            raise RuntimeError("Video fayli topilmadi.")

        return files[0]


async def get_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_user(user)

    if is_blocked(user.id):
        return

    # Broadcast xabarini tekshirish
    if await send_broadcast(update, context):
        return

    url = update.message.text.strip()

    if not re.match(r"^https?://", url, re.I) or not valid_url(url):
        await update.message.reply_text(
            "❌ Instagram yoki YouTube havolasini yuboring."
        )
        return

    msg = await update.message.reply_text(
        "⏳ Video yuklanmoqda..."
    )

    try:
        with tempfile.TemporaryDirectory() as folder:
            path = await asyncio.to_thread(
                download_video, url, folder
            )

            if not path.exists():
                raise RuntimeError("Fayl topilmadi.")

            if path.stat().st_size > 49 * 1024 * 1024:
                raise RuntimeError("Video hajmi juda katta.")

            await msg.edit_text("📤 Telegramga yuborilmoqda...")

            with path.open("rb") as video:
                await update.message.reply_video(
                    video=video,
                    caption="✅ JAFAR VIDEO BOT",
                    supports_streaming=True
                )

            with db() as con:
                con.execute(
                    "INSERT INTO downloads (user_id, created_at) "
                    "VALUES (?, ?)",
                    (
                        user.id,
                        datetime.now(timezone.utc).isoformat()
                    )
                )

            await msg.delete()

    except Exception as e:
        logger.exception("Video yuklash xatosi")
        await msg.edit_text(
            "❌ Video yuklanmadi.\n\n"
            "Video ochiq va hammaga ko'rinadigan bo'lishi kerak.\n"
            "Boshqa havolani sinab ko'ring."
        )


# MAIN
def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN sozlanmagan!")

    init_db()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", admin))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("daily", daily))
    app.add_handler(CommandHandler("block", block_user))
    app.add_handler(CommandHandler("unblock", unblock_user))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CommandHandler("cancel", cancel))

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            get_video
        )
    )

    print("JAFAR VIDEO BOT ISHLAMOQDA!")

    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
