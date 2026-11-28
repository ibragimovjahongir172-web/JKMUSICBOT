import asyncio
import logging
import os
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, FSInputFile
from aiogram.exceptions import TelegramAPIError
from aiohttp import web
from dotenv import load_dotenv
import yt_dlp

# .env faylidan yoki Render Environment'dan tokenni o'qish
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN topilmadi! .env faylini yoki Render Environment sozlamalarini tekshiring.")

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


def download_audio_sync(query: str, output_base: Path) -> tuple[Path, str]:
    """Qo'shiqni qidirib, MP3 formatida yuklab oladi."""
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": str(output_base),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"ytsearch1:{query}", download=True)
        if "entries" in info and info["entries"]:
            title = info["entries"][0].get("title", query)
        else:
            title = info.get("title", query)

    final_mp3 = output_base.with_suffix(".mp3")
    return final_mp3, title


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(
        "👋 Salom! Menga qo‘shiq nomi yoki ijrochi ismini yozing, men sizga to‘liq audioni topib beraman."
    )


@dp.message(F.text)
async def handle_music_search(message: Message):
    query = message.text.strip()
    if not query:
        return

    temp_base = Path(__file__).with_name(f"track_{message.from_user.id}_{message.message_id}")
    status_msg = await message.answer("⏳ Qidirilmoqda va yuklanmoqda...")

    mp3_path = None
    try:
        mp3_path, track_title = await asyncio.to_thread(download_audio_sync, query, temp_base)

        if not mp3_path or not mp3_path.is_file():
            await status_msg.edit_text("❌ Kechirasiz, bu qo‘shiqni topib bo‘lmadi.")
            return

        await message.answer_audio(
            audio=FSInputFile(mp3_path),
            title=track_title,
        )
        await status_msg.delete()

    except TelegramAPIError:
        logging.exception("Telegramga yuborishda xatolik")
        await status_msg.edit_text("❌ Fayl hajmi juda katta yoki yuborishda xatolik yuz berdi.")
    except Exception:
        logging.exception("Yuklashda xatolik")
        await status_msg.edit_text("❌ Qo‘shiqni yuklashda xatolik yuz berdi. Boshqa nom bilan urinib ko‘ring.")
    finally:
        if mp3_path and mp3_path.is_file():
            try:
                mp3_path.unlink()
            except OSError:
                logging.exception("Vaqtinchalik faylni o'chirib bo'lmadi")


# Render Web Service o'chib qolmasligi uchun kichik HTTP server
async def handle_ping(request):
    return web.Response(text="JK Music Bot ishlayapti!")


async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    await start_web_server()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
