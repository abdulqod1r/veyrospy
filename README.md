# tg-msg-audit

Ko'p foydalanuvchili Telegram xabar-audit vositasi. Har bir odam **o'z Telegram Sozlamalaridan** (parolsiz, kodsiz) botni o'z hisobiga ulaydi va faqat **o'ziga kelgan xabarlarni** kuzatadi.

> ⚠️ Bu vosita Telegram'ning rasmiy **Business Chatbots** funksiyasidan foydalanadi (https://core.telegram.org/bots/business). Foydalanuvchi botga ruxsatni butunlay Telegram'ning o'z Sozlamalar ekranida beradi — bu bot hech qachon telefon raqami, login kodi yoki parol so'ramaydi, va hech qanday hisobga "kirmaydi". Ruxsatni istalgan vaqtda xuddi shu ekrandan bekor qilish mumkin.

---

## 1. Bu vosita nima qiladi va nima qilmaydi

**Qiladi:**
- Istalgan miqdordagi foydalanuvchi bitta botni Sozlamalar orqali o'z hisobiga ulashi mumkin
- Har bir foydalanuvchiga kelgan xabarni (matn + metama'lumot) saqlaydi — **faqat o'ziniki**
- Agar xabar keyin **tahrirlansa** — eski va yangi versiyani solishtirib ko'rsatadi
- Agar xabar keyin **o'chirilsa** — avval saqlangan nusxasini ko'rsatadi
- Har bir foydalanuvchi faqat o'z arxivini ko'radi

**Qilmaydi:**
- Hech qachon oldindan qo'lga olinmagan xabarni "tiklashga" urinmaydi
- Boshqa odamlarning hisoblarini kuzatmaydi, hech kimning hisobiga "kirmaydi"
- Bir foydalanuvchiga ikkinchisining ma'lumotini ko'rsatmaydi
- Telefon raqami, login kodi yoki parol so'ramaydi — bularning hech biri kerak emas
- AI-yordamchi, task/reminder, CRM yoki to'lov/obuna tizimiga ega emas

---

## 2. Bu qanday ishlaydi (Telegram Business Chatbots)

1. Foydalanuvchi Telegram'da: **Sozlamalar → Business → Chatbots** ga o'tadi
2. Bot username'ini kiritadi
3. Telegram botga ruxsat berilgani haqida signal yuboradi — shu bilan tugadi

Hech qanday parol, kod yoki telefon raqami kerak emas, chunki bot foydalanuvchi hisobiga umuman kirmaydi — Telegram'ning o'zi bot bilan foydalanuvchi o'rtasida rasmiy "ko'prik" yaratadi.

### Telegram API imkoniyatlari (aniq faktlar)

| Hodisa | Holat |
|---|---|
| **Yangi xabar** | To'liq ishonchli. |
| **Tahrirlangan xabar** | Ishonchli, lekin Telegram faqat **yangi** matnni yuboradi. "Oldin" versiyasi faqat biz avval saqlab qo'ygan bo'lsak ko'rsatiladi. |
| **O'chirilgan xabar** | Ishonchli — Business Bot API bu holatda **qaysi chatda o'chirilganini ham beradi** (oddiy foydalanuvchi hisobi orqali ulanishdagi noaniqlik bu yerda yo'q). |

---

## 3. Talablar

- macOS
- Python 3.12+
- Telegram akkaunt (Business Chatbots funksiyasi mavjud bo'lishi kerak — bu Premium talab qilmaydi)
- (ixtiyoriy) Docker Desktop

```bash
python3 --version
```

Kerak bo'lsa: `brew install python@3.13`

---

## 4. O'rnatish

```bash
cd tg-msg-audit
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

---

## 5. Bot yaratish va sozlash (@BotFather)

1. Telegramda [@BotFather](https://t.me/BotFather) ga o'ting, `/newbot` yuboring, nom bering, tokenni saqlab qo'ying.
2. **MUHIM — Secretary Mode'ni yoqing:**
   ```
   /mybots → botingizni tanlang → Bot Settings → Secretary Mode → Turn on
   ```
   Bu qadamsiz foydalanuvchilar botni Sozlamalar → Business → Chatbots bo'limida topa olmaydi.

---

## 6. `.env` faylini sozlash

```bash
cp .env.example .env
```

To'ldiring:

```bash
BOT_TOKEN=123456789:AAExampleTokenHere
DATABASE_URL=sqlite+aiosqlite:///./audit.db
TIMEZONE=Asia/Tashkent
```

> `.env` faylini hech qachon boshqa joyga yubormang.

---

## 7. Ishga tushirish

```bash
python -m app.main
```

```json
{"event": "sqlite_tables_created", ...}
{"event": "tg_msg_audit_started", ...}
```

---

## 8. Foydalanuvchi qanday ulanadi

Telegramda: **Sozlamalar → Business → Chatbots** → bot username'ini kiriting.

Ulanganini tekshirish uchun botga `/status` yuboring. Uzish uchun xuddi shu Sozlamalar ekranidan botni olib tashlash kifoya (`business_connection` hodisasi bizga avtomatik xabar beradi, arxiv saqlanib qoladi).

---

## 9. Botdan foydalanish

| Buyruq/tugma | Nima qiladi |
|---|---|
| `/start`, `/help` | Yo'riqnoma |
| `/status` | Ulanish holatini tekshirish |
| 📥 Incoming | So'nggi kelgan xabarlar |
| ✏️ Edited | Tahrirlangan xabarlar |
| 🗑 Deleted | O'chirilgan xabarlar |
| 🔎 Search / `/search [so'z]` | Qidiruv |
| `/history [ID]` | Bitta xabarning barcha versiyalari |
| ⚙️ Settings | Bildirishnomalarni yoqish/o'chirish |

---

## 10. Testlarni ishga tushirish

```bash
pytest
```

Barcha 50 test PASSED bo'lishi kerak.

---

## 11. Docker

```bash
docker compose up -d
```

Ma'lumotlar bazasi `./data` papkasida saqlanadi.

---

## 12. Railway'ga joylashtirish (24/7 ishlashi uchun)

Loyihada tayyor `railway.json` bor.

1. **GitHub'ga yuklang:** `git init && git add . && git commit -m "Initial commit"`, keyin GitHub'da repo yaratib push qiling. `.gitignore` `.env`/`*.db` fayllarni chiqarib tashlaydi.
2. **Railway:** [railway.app](https://railway.app) → New Project → Deploy from GitHub repo.
3. **Volume qo'shing** (majburiy — aks holda har deploy'da baza o'chib ketadi): Volumes → New Volume → mount path `/app/data`.
4. **Environment o'zgaruvchilar** (Railway → Variables):
   ```
   BOT_TOKEN=...
   DATABASE_URL=sqlite+aiosqlite:///./data/audit.db
   TIMEZONE=Asia/Tashkent
   ```
5. Deploy. `railway.json`da `restartPolicyType: ALWAYS` va `numReplicas: 1` allaqachon sozlangan (bittadan ortiq nusxa SQLite faylini buzishi mumkin — **buni o'zgartirmang**).

---

## 13. Muammolarni bartaraf etish

**Edit/Delete kelmayapti**
→ @BotFather'da **Secretary Mode** yoqilganini tekshiring. Business connection uchun botga `can_read_messages` huquqi berilgan bo'lishi kerak.

→ Startup logida `allowed_updates` ichida `business_connection`, `business_message`, `edited_business_message` va `deleted_business_messages` borligini tekshiring.

→ Testni bot ulanganidan KEYIN kelgan yangi xabarda qiling: avval `TEST 111` yuboring, keyin aynan shu xabarni `TEST 222` qilib edit qiling. Bot ulanmasidan oldingi xabar uchun haqiqiy "Oldin" nusxa mavjud bo'lmaydi.

→ Delete uchun ham avval bot xabarni qabul qilib saqlaganiga ishonch hosil qiling, keyin o'sha xabarni o'chiring.


**Bot "Business" bo'limida ko'rinmayapti**
→ @BotFather'da Secretary Mode yoqilganini tekshiring (5-bo'lim).

**"Siz hali hisobingizni ulamagansiz" xabari doim chiqadi**
→ Sozlamalar → Business → Chatbots bo'limida bot to'g'ri qo'shilganini tekshiring.

**`ModuleNotFoundError`**
→ `source .venv/bin/activate`, so'ng `pip install -r requirements.txt`.

---

## 14. Loyiha tuzilishi

```
tg-msg-audit/
├── app/
│   ├── main.py               # Kirish nuqtasi
│   ├── config.py             # .env o'zgaruvchilari
│   ├── database.py           # SQLAlchemy async engine/session
│   ├── models.py             # Owner, User, Message, MessageVersion, EditEvent, DeletionEvent, Settings
│   ├── repositories.py       # owner_id bilan filtrlangan so'rovlar
│   ├── capture/
│   │   └── logic.py          # Sof biznes-logika (testlanadigan)
│   ├── bot/
│   │   ├── bot.py            # aiogram Bot/Dispatcher
│   │   ├── handlers.py       # Menyu, qidiruv, sozlamalar
│   │   ├── business_handlers.py  # Business Bot hodisalari (ulanish, xabar, tahrir, o'chirish)
│   │   ├── keyboards.py
│   │   └── middlewares.py
│   └── utils/
├── tests/                    # 50 ta test
├── Dockerfile
├── docker-compose.yml
├── railway.json
├── requirements.txt
└── .env.example
```

---

## 15. Cheklovlar

- Hech qachon oldindan qo'lga olinmagan xabar tiklanmaydi.
- Faqat matn va metama'lumot saqlanadi; media faylning o'zi yuklab olinmaydi, faqat turi va (mavjud bo'lsa) nomi.
- Eski (Telethon-asosli) versiyadan yangilayotgan bo'lsangiz: eski `audit.db`ni o'chiring (yangi sxema mos emas), keyin foydalanuvchilar Sozlamalar → Business → Chatbots orqali qaytadan ulanadi.

## Monetization / manual payment approval

This build includes a Telegram-based admin panel for manual payment verification.

1. Set `ADMIN_TELEGRAM_IDS` to comma-separated numeric Telegram user IDs.
2. Set `PLAN_NAME`, `PLAN_PRICE`, `PLAN_CURRENCY`, `PLAN_DAYS`.
3. Set `PAYMENT_INSTRUCTIONS` to your real payment details.
4. User sends `/buy`, pays, then sends a receipt screenshot/photo or document.
5. Every admin receives the proof with **APPROVE / REJECT** buttons.
6. On approval, paid access is granted for the configured number of days. Additional approved payments extend an existing active subscription.
7. `/admin` opens the admin panel; admins can review pending payments and active access.

Payment proof is stored as a Telegram `file_id`, not as a local filesystem path, so it survives Railway/container restarts.

**Important:** screenshot verification is manual. Do not treat a screenshot as automatic proof of settlement; an admin should verify the actual payment before approving.


## Media archive

Captured media stores the Telegram `file_id` on both the current message and each immutable message version. Incoming, edited, deleted, search, and history views can re-send the real photo, voice, video, audio, document, animation, sticker, or video note instead of showing only a media label. SQLite startup migration adds the media columns to existing databases automatically.

## Monetization

`/buy` collects a payment proof (photo/document), sends it to configured admins, and provides Approve/Reject actions. Approved payments create or extend a time-limited access grant. Configure `ADMIN_TELEGRAM_IDS`, `PLAN_PRICE`, `PLAN_CURRENCY`, `PLAN_DAYS`, and `PAYMENT_INSTRUCTIONS` in `.env`.
