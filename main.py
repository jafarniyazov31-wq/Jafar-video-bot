
import asyncio
import logging
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext

TOKEN = "9053855384:AAHTGOoAZDJpmm4Qmyi7zsbaAbm99Ga7Y60"
ADMIN_IDS = [8945789723]

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())

db = sqlite3.connect("bot.db")

# Eski bazani saqlagan holda moslashtirish
db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY
)
""")

columns = [
    row[1] for row in db.execute("PRAGMA table_info(users)")
]

if "user_id" not in columns:
    raise RuntimeError("users jadvalida user_id ustuni topilmadi")

db.execute("""
CREATE TABLE IF NOT EXISTS blocked (
    user_id INTEGER PRIMARY KEY
)
""")

db.execute("""
CREATE TABLE IF NOT EXISTS stats (
    downloads INTEGER DEFAULT 0
)
""")

if not db.execute("SELECT * FROM stats").fetchone():
    db.execute("INSERT INTO stats VALUES (0)")

db.commit()


def is_admin(user_id):
    return user_id in ADMIN_IDS


def is_blocked(user_id):
    return db.execute(
        "SELECT 1 FROM blocked WHERE user_id=?",
        (user_id,)
    ).fetchone() is not None


class Broadcast(StatesGroup):
    waiting = State()


@dp.message(Command("start"))
async def start(message: Message):
    uid = message.from_user.id

    if is_blocked(uid):
        return

    db.execute(
        "INSERT OR IGNORE INTO users (user_id) VALUES (?)",
        (uid,)
    )
    db.commit()

    await message.answer(
        "👋 JAFAR VIDEO BOT ga xush kelibsiz!\n\n"
        "🎥 Video yuboring.\n"
        "🔵 Dumaloq video uchun /round buyrug‘idan foydalaning."
    )


@dp.message(Command("round"))
async def round_video(message: Message):
    if is_blocked(message.from_user.id):
        return

    if not message.reply_to_message:
        await message.answer("Videoga reply qilib /round yozing.")
        return

    video = message.reply_to_message.video

    if not video:
        await message.answer("Iltimos, videoga reply qiling.")
        return

    if video.duration > 60 or video.width != video.height:
        await message.answer(
            "Video kvadrat va 60 sekunddan oshmagan bo‘lishi kerak."
        )
        return

    try:
        await bot.send_video_note(
            chat_id=message.chat.id,
            video=video.file_id
        )

        db.execute("UPDATE stats SET downloads=downloads+1")
        db.commit()

    except Exception as e:
        logging.exception(e)
        await message.answer("Videoni yuborishda xatolik yuz berdi.")


@dp.message(Command("admin"))
async def admin(message: Message):
    if not is_admin(message.from_user.id):
        return

    await message.answer(
        "👑 ADMIN PANEL\n\n"
        "/stats - Statistika\n"
        "/broadcast - Hammaga xabar\n"
        "/block ID - Bloklash\n"
        "/unblock ID - Blokdan chiqarish"
    )


@dp.message(Command("stats"))
async def stats(message: Message):
    if not is_admin(message.from_user.id):
        return

    users = db.execute(
        "SELECT COUNT(*) FROM users"
    ).fetchone()[0]

    downloads = db.execute(
        "SELECT downloads FROM stats"
    ).fetchone()[0]

    blocked = db.execute(
        "SELECT COUNT(*) FROM blocked"
    ).fetchone()[0]

    await message.answer(
        f"📊 BOT STATISTIKASI\n\n"
        f"👥 Foydalanuvchilar: {users}\n"
        f"🎥 Dumaloq videolar: {downloads}\n"
        f"🚫 Bloklanganlar: {blocked}"
    )


@dp.message(Command("block"))
async def block_user(message: Message):
    if not is_admin(message.from_user.id):
        return

    args = message.text.split()

    if len(args) != 2 or not args[1].isdigit():
        await message.answer("Foydalanish: /block USER_ID")
        return

    uid = int(args[1])

    db.execute(
        "INSERT OR IGNORE INTO blocked VALUES (?)",
        (uid,)
    )
    db.commit()

    await message.answer("🚫 Foydalanuvchi bloklandi.")


@dp.message(Command("unblock"))
async def unblock_user(message: Message):
    if not is_admin(message.from_user.id):
        return

    args = message.text.split()

    if len(args) != 2 or not args[1].isdigit():
        await message.answer("Foydalanish: /unblock USER_ID")
        return

    uid = int(args[1])

    db.execute(
        "DELETE FROM blocked WHERE user_id=?",
        (uid,)
    )
    db.commit()

    await message.answer("✅ Blokdan chiqarildi.")


@dp.message(Command("broadcast"))
async def broadcast(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    await state.set_state(Broadcast.waiting)
    await message.answer("📨 Hammaga yuboriladigan xabarni yozing.")


@dp.message(Broadcast.waiting)
async def send_broadcast(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return

    users = db.execute(
        "SELECT user_id FROM users"
    ).fetchall()

    sent = 0

    for (uid,) in users:
        if is_blocked(uid):
            continue

        try:
            await bot.copy_message(
                chat_id=uid,
                from_chat_id=message.chat.id,
                message_id=message.message_id
            )
            sent += 1
        except Exception:
            logging.warning("Xabar yuborilmadi: %s", uid)

    await state.clear()
    await message.answer(
        f"✅ Xabar {sent} ta foydalanuvchiga yuborildi."
    )


@dp.message(F.video)
async def receive_video(message: Message):
    if is_blocked(message.from_user.id):
        return

    db.execute(
        "INSERT OR IGNORE INTO users (user_id) VALUES (?)",
        (message.from_user.id,)
    )
    db.commit()

    await message.answer(
        "✅ Video qabul qilindi!\n"
        "Dumaloq qilish uchun videoga reply qilib /round yozing."
    )


async def main():
    print("JAFAR VIDEO BOT ISHLAMOQDA!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
