import asyncio
import logging
import os
import time
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery, FSInputFile, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.exceptions import TelegramAPIError
from aiohttp import web
from dotenv import load_dotenv
import yt_dlp

# Tokenni yuklash
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN topilmadi! Render Environment sozlamalarini tekshiring.")

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Qidiruv natijalarini vaqtincha xotirada saqlash
SEARCH_CACHE: dict[str, list[dict]] = {}


def format_duration(seconds) -> str:
    if not seconds:
        return "0:00"
    seconds = int(seconds)
    mins, secs = divmod(seconds, 60)
    return f"{mins}:{secs:02d}"


def search_tracks_sync(query: str) -> list[dict]:
    """SoundCloud'dan 10 ta qo'shiq ro'yxatini qidirib qaytaradi."""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "extract_flat": True,  # Tez qidirish uchun
    }
    results = []
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(f"scsearch10:{query}", download=False)
        if not info:
            return []
        for entry in info.get("entries", []):
            if not entry or not entry.get("url"):
                continue
            results.append({
                "title": entry.get("title", "Nomsiz trek"),
                "url": entry.get("url"),
                "duration": format_duration(entry.get("duration")),
            })
    return results


def download_specific_track_sync(url: str, output_base: Path) -> tuple[Path, str]:
    """Tanlangan bitta qo'shiqni yuklab oladi."""
    ydl_opts = {
        "format": "bestaudio[ext=mp3]/bestaudio/best",
        "outtmpl": str(output_base) + ".%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        title = info.get("title", "Audio")
        downloaded_file = Path(ydl.prepare_filename(info))
    return downloaded_file, title


@dp.message(CommandStart())
async def cmd_start(message: Message):
    await message.answer(
        "👋 Salom! Menga qo‘shiqchi ismi yoki qo‘shiq nomini yozing (masalan: *Sherali Jo'rayev*).\n"
        "Men sizga qo‘shiqlar ro‘yxatini chiqarib beraman!",
        parse_mode="Markdown"
    )


@dp.message(F.text)
async def handle_music_search(message: Message):
    query = message.text.strip()
    if not query:
        return

    status_msg = await message.answer("🔍 Qidirilmoqda...")

    try:
        tracks = await asyncio.to_thread(search_tracks_sync, query)
        if not tracks:
            await status_msg.edit_text("❌ Hech narsa topilmadi. Boshqa nom yozib ko‘ring.")
            return

        # Xotirada joy to'lib ketmasligi uchun eski keshni tozalash
        if len(SEARCH_CACHE) > 200:
            SEARCH_CACHE.clear()

        search_id = f"{message.from_user.id}_{int(time.time())}"
        SEARCH_CACHE[search_id] = tracks

        # VKM Bot uslubidagi raqamlangan matn va tugmalar
        lines = [f"🎵 **«{query}»** bo‘yicha natijalar:\n"]
        buttons = []
        row = []

        for idx, track in enumerate(tracks, start=1):
            lines.append(f"**{idx}.** {track['title']} `({track['duration']})`")
            row.append(InlineKeyboardButton(text=str(idx), callback_data=f"dl:{search_id}:{idx-1}"))
            if len(row) == 5:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)

        keyboard = InlineKeyboardMarkup(inline_keyboard=buttons)
        await status_msg.edit_text("\n".join(lines), reply_markup=keyboard, parse_mode="Markdown")

    except Exception as e:
        logging.exception("Qidiruvda xatolik")
        await status_msg.edit_text(f"❌ Qidiruvda xatolik: {str(e)[:200]}")


@dp.callback_query(F.data.startswith("dl:"))
async def handle_track_download(callback: CallbackQuery):
    await callback.answer("⏳ Yuklanmoqda...")

    _, search_id, idx_str = callback.data.split(":")
    idx = int(idx_str)

    tracks = SEARCH_CACHE.get(search_id)
    if not tracks or idx >= len(tracks):
        await callback.message.answer("⚠️ Qidiruv muddati tugagan. Qo‘shiq nomini qaytadan yozing.")
        return

    track = tracks[idx]
    temp_base = Path(__file__).with_name(f"track_{callback.from_user.id}_{idx}_{int(time.time())}")
    status_msg = await callback.message.answer(f"⏳ Yuklanmoqda: **{track['title']}**...", parse_mode="Markdown")

    audio_path = None
    try:
        audio_path, title = await asyncio.to_thread(download_specific_track_sync, track["url"], temp_base)

        if not audio_path or not audio_path.is_file():
            await status_msg.edit_text("❌ Faylni yuklab bo‘lmadi.")
            return

        await callback.message.answer_audio(
            audio=FSInputFile(audio_path),
            title=title,
        )
        await status_msg.delete()

    except TelegramAPIError:
        await status_msg.edit_text("❌ Fayl hajmi juda katta (50 MB dan oshiq).")
    except Exception as e:
        err_text = str(e)
        if "DRM" in err_text:
            await status_msg.edit_text("🔒 Bu versiya mualliflik huquqi (DRM) bilan himoyalangan. Ro‘yxatdagi boshqa raqamni bosib ko‘ring!")
        else:
            await status_msg.edit_text("❌ Yuklashda xatolik yuz berdi. Boshqa raqamni tanlab ko‘ring.")
    finally:
        if audio_path and audio_path.is_file():
            try:
                audio_path.unlink()
            except OSError:
                pass


# Render Web Service o'chib qolmasligi uchun HTTP server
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
