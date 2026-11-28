# JK music bot

Telegram musiqa bot. Artist yoki qo'shiq nomi bo'yicha YouTube'dan natijalar chiqadi; tanlangan audio RapidAPI orqali MP3 ko'rinishida yuboriladi.
YouTube video havolasini yuborib ham MP3 olish mumkin.

## Ishga tushirish
1. Python 3.10+ o'rnatilgan bo'lsin.
2. Telegram'da @BotFather ga `/newbot` yozib, bot yarating va token oling.
3. `.env.example` faylni `.env` deb nusxalang va `BOT_TOKEN` hamda `RAPIDAPI_KEY` qiymatlarini kiriting.
4. Kutubxonalarni o'rnating:
   pip install -r requirements.txt
5. Botni ishga tushiring:
   python bot.py

## Imkoniyatlar
- Artist nomi bo'yicha eng mashhur 100 tagacha qo'shiq
- Qo'shiq nomi bo'yicha qidiruv
- Sahifalash (◀️ ▶️), 10 tadan ro'yxat
- Raqam tugmasi bilan audio yuborish
- YouTube havolasini yuborib, RapidAPI orqali MP3 audio olish
