import asyncio
import html
import logging
import os
import re
from collections import OrderedDict
from itertools import count
from urllib.parse import parse_qs, urlsplit

import aiohttp
from yt_dlp import YoutubeDL
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
) 
from dotenv import load_dotenv

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY", "").strip()
YOUTUBE_MP3_API = "https://youtube-mp36.p.rapidapi.com/dl"
YOUTUBE_MP3_HOST = "youtube-mp36.p.rapidapi.com"
PAGE_SIZE = 10
STARTUP_MAX_ATTEMPTS = 5
MAX_AUDIO_SIZE = 50 * 1024 * 1024

logging.basicConfig(level=logging.INFO)
dp = Dispatcher()

# Qidiruv natijalarini vaqtincha saqlash (oxirgi 500 ta qidiruv)
CACHE: "OrderedDict[int, dict]" = OrderedDict()
_sid = count(1)
_session: aiohttp.ClientSession | None = None
_bot_username = ""


def session() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
    return _session


def youtube_video_id(value: str) -> str | None:
    parsed = urlsplit(value.strip())
    host = (parsed.hostname or "").lower()
    if host not in {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
    }:
        return None

    if host.endswith("youtu.be"):
        video_id = parsed.path.strip("/").split("/", 1)[0]
    elif parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [""])[0]
    else:
        parts = parsed.path.strip("/").split("/")
        video_id = parts[1] if len(parts) == 2 and parts[0] in {"embed", "shorts", "live"} else ""

    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("YouTube video havolasi noto'g'ri yoki video ID topilmadi.")
    return video_id


async def fetch_youtube_mp3(video_id: str) -> tuple[str, bytes]:
    headers = {
        "X-RapidAPI-Key": RAPIDAPI_KEY,
        "X-RapidAPI-Host": YOUTUBE_MP3_HOST,
    }

    for attempt in range(6):
        async with session().get(
            YOUTUBE_MP3_API,
            params={"id": video_id},
            headers=headers,
        ) as response:
            response.raise_for_status()
            result = await response.json(content_type=None)

        if not isinstance(result, dict):
            raise RuntimeError("RapidAPI kutilmagan javob qaytardi.")
        if result.get("status") == "processing":
            if attempt < 5:
                await asyncio.sleep(2)
                continue
            raise RuntimeError(result.get("msg") or "Audio tayyor bo'lmadi.")

        audio_url = result.get("link")
        if result.get("status") != "ok" or not isinstance(audio_url, str):
            raise RuntimeError(result.get("msg") or "RapidAPI audio havolasini qaytarmadi.")

        parsed_audio_url = urlsplit(audio_url)
        if parsed_audio_url.scheme != "https" or not parsed_audio_url.hostname:
            raise RuntimeError("RapidAPI yaroqsiz audio havolasini qaytardi.")

        timeout = aiohttp.ClientTimeout(total=120)
        async with session().get(audio_url, timeout=timeout) as response:
            response.raise_for_status()
            if response.content_length and response.content_length > MAX_AUDIO_SIZE:
                raise ValueError("Audio fayli Telegram yuborish limitidan katta.")

            chunks = []
            size = 0
            async for chunk in response.content.iter_chunked(64 * 1024):
                size += len(chunk)
                if size > MAX_AUDIO_SIZE:
                    raise ValueError("Audio fayli Telegram yuborish limitidan katta.")
                chunks.append(chunk)

        if not size:
            raise RuntimeError("Audio fayli bo'sh.")
        title = str(result.get("title") or "YouTube audio")
        return title, b"".join(chunks)

    raise RuntimeError("Audio tayyor bo'lmadi.")


def _search_youtube(query: str) -> list[dict]:
    options = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "noplaylist": True,
        "skip_download": True,
    }
    with YoutubeDL(options) as ydl:
        results = ydl.extract_info(f"ytsearch50:{query}", download=False)

    tracks = []
    for item in (results or {}).get("entries", []):
        video_id = item.get("id")
        if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            continue
        duration = item.get("duration") or 0
        tracks.append(
            {
                "id": video_id,
                "title": str(item.get("title") or "YouTube audio"),
                "artist": {"name": str(item.get("channel") or item.get("uploader") or "YouTube")},
                "duration": int(duration) if isinstance(duration, (int, float)) else 0,
            }
        )
    return tracks


async def search_music(q: str) -> tuple[str, list[dict]]:
    tracks = await asyncio.to_thread(_search_youtube, q)
    return f"🔎 {q}", tracks


def fmt_dur(sec: int) -> str:
    return f"{sec // 60}:{sec % 60:02d}"


def build_page(sid: int, page: int) -> tuple[str, InlineKeyboardMarkup]:
    item = CACHE[sid]
    tracks = item["tracks"]
    total_pages = (len(tracks) - 1) // PAGE_SIZE + 1
    page = max(0, min(page, total_pages - 1))
    chunk = tracks[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    lines = [f"<b>{html.escape(item['title'])}</b>  ({len(tracks)} ta)\n"]
    buttons = []
    for i, t in enumerate(chunk, start=1):
        lines.append(
            f"{i}. {html.escape(t['artist']['name'])} — {html.escape(t['title'])} "
            f"<i>{fmt_dur(t.get('duration', 0))}</i>"
        )
        buttons.append(InlineKeyboardButton(text=str(i), callback_data=f"t:{t['id']}"))

    rows = [buttons[i:i + 5] for i in range(0, len(buttons), 5)]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"p:{sid}:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"p:{sid}:{page + 1}"))
    rows.append(nav)
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@dp.message(CommandStart())
async def cmd_start(m: Message):
    await m.answer(
        "🎧 <b>JK music bot</b>ga xush kelibsiz!\n\n"
        "Artist yoki qo'shiq nomini yozing, masalan:\n"
        "• <code>Macan</code>\n"
        "• <code>Macan Asphalt 8</code>\n\n"
        "Ro'yxatdan raqamni bossangiz to'liq audio yuboriladi.\n"
        "YouTube havolasini ham yuborishingiz mumkin."
    )


@dp.message(Command("help"))
async def cmd_help(m: Message):
    await m.answer(
        "Artist yoki qo'shiq nomini yozing. Natijalar ro'yxat bo'lib chiqadi, "
        "raqamni bossangiz to'liq audio keladi. YouTube havolasini ham yuborishingiz mumkin. "
        "◀️ ▶️ tugmalari bilan sahifalarni almashtiring."
    )


@dp.message(F.text & ~F.text.startswith("/"))
async def on_text(m: Message, bot: Bot):
    q = m.text.strip()
    try:
        video_id = youtube_video_id(q)
    except ValueError as e:
        await m.answer(str(e))
        return

    if video_id:
        if not RAPIDAPI_KEY:
            await m.answer("❌ .env faylida <code>RAPIDAPI_KEY</code> sozlanmagan.")
            return

        wait = await m.answer("🎵 MP3 tayyorlanmoqda...")
        try:
            title, audio = await fetch_youtube_mp3(video_id)
            filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", title).strip(" .")[:120] or "audio"
            await bot.send_audio(
                chat_id=m.chat.id,
                audio=BufferedInputFile(audio, filename=f"{filename}.mp3"),
                title=title[:64],
                caption="🎧 @" + _bot_username,
            )
            try:
                await wait.delete()
            except TelegramAPIError:
                logging.warning("Could not remove YouTube MP3 progress message")
        except (
            aiohttp.ClientError,
            asyncio.TimeoutError,
            RuntimeError,
            ValueError,
            TelegramAPIError,
        ):
            logging.exception("YouTube MP3 error")
            await wait.edit_text(
                "❌ MP3 olib bo'lmadi. RapidAPI kaliti, limiti yoki video havolasini tekshiring."
            )
        return

    wait = await m.answer("🔎 Qidirilmoqda...")
    try:
        title, tracks = await search_music(q)
    except Exception:
        logging.exception("search error")
        await wait.edit_text("❌ Xatolik yuz berdi, birozdan keyin qayta urinib ko'ring.")
        return
    if not tracks:
        await wait.edit_text("😕 Hech narsa topilmadi. Boshqacha yozib ko'ring.")
        return

    sid = next(_sid)
    CACHE[sid] = {"title": title, "tracks": tracks}
    while len(CACHE) > 500:
        CACHE.popitem(last=False)

    text, kb = build_page(sid, 0)
    await wait.edit_text(text, reply_markup=kb)


@dp.callback_query(F.data.startswith("p:"))
async def on_page(c: CallbackQuery):
    _, sid, page = c.data.split(":")
    sid = int(sid)
    if sid not in CACHE:
        await c.answer("Qidiruv eskirgan, qaytadan yozing.", show_alert=True)
        return
    text, kb = build_page(sid, int(page))
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data == "noop")
async def on_noop(c: CallbackQuery):
    await c.answer()


@dp.callback_query(F.data.startswith("t:"))
async def on_track(c: CallbackQuery, bot: Bot):
    track_id = c.data.split(":")[1]
    await c.answer("⏳ Yuklanmoqda...")
    try:
        title, audio = await fetch_youtube_mp3(track_id)
        filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", title).strip(" .")[:120] or "audio"
        await bot.send_audio(
            chat_id=c.message.chat.id,
            audio=BufferedInputFile(audio, filename=f"{filename}.mp3"),
            title=title[:64],
            caption="🎧 @" + _bot_username,
        )
    except (
        aiohttp.ClientError,
        asyncio.TimeoutError,
        RuntimeError,
        ValueError,
        TelegramAPIError,
    ):
        logging.exception("send error")
        await c.message.answer(
            "❌ To'liq audio yuborilmadi. RapidAPI kaliti, limiti yoki video manbasini tekshiring."
        )


from aiohttp import web


async def _health_check(request):
    return web.Response(text="Bot is running!")


async def _start_web_server():
    app = web.Application()
    app.router.add_get("/", _health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main():
    global _bot_username
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi. .env faylga tokenni yozing.")
    await _start_web_server()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        for attempt in range(1, STARTUP_MAX_ATTEMPTS + 1):
            try:
                _bot_username = (await bot.get_me()).username or ""
                break
            except TelegramNetworkError:
                if attempt == STARTUP_MAX_ATTEMPTS:
                    raise
                delay = min(2 ** (attempt - 1), 30)
                logging.warning(
                    "Telegram API is unreachable; retrying in %s seconds (%s/%s).",
                    delay,
                    attempt,
                    STARTUP_MAX_ATTEMPTS,
                )
                await asyncio.sleep(delay)
        await dp.start_polling(bot)
    finally:
        if _session and not _session.closed:
            await _session.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
