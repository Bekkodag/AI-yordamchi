# macOS'da ishlatish

macOS qatlami birinchi versiyada (beta). Vositalar nomi va ishlashi Windows'dagidek. Ular macOS'ning o'z
imkoniyatlariga tayanadi:

| Vazifa | macOS'da nima bilan |
|---|---|
| Oynalar, tugmalar, maydonlar, menyu satri | Accessibility (AXUIElement) |
| Klaviatura va sichqoncha | Quartz CGEvent (o'zbek harflari, kirill — tartibdan qat'i nazar) |
| Ilovalar ro'yxati va ishga tushirish | `/Applications`, `/System/Applications`, `open -a` |
| Ovoz, media tugmalari, quvvat | AppleScript, media klavishlari |
| Brauzer vkladkalari va havola | AppleScript (Safari, Chrome, Edge, Brave, Arc ...) |
| Ekrandagi matn (OCR) | Apple Vision (internet va model yuklash kerak emas) |
| Eski `.doc` | `textutil` (macOS'da bor) |
| Terminal buyrug'i | `run_shell` (zsh), Windows'dagi `run_powershell` o'rnida |

## O'rnatish

macOS bilan kelgan Python 3.9 eski. Loyiha 3.11+ talab qiladi. Tizimga tegmaslik uchun
[uv](https://docs.astral.sh/uv/) ishlatiladi. U Python'ni faqat o'z papkasiga qo'yadi.

```zsh
curl -LsSf https://astral.sh/uv/install.sh | sh        # keyin terminalni qayta oching
git clone https://github.com/Bekkodag/AI-yordamchi.git
cd AI-yordamchi
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -e ".[all]"
python -m yordamchi --panel --open                     # panelda sozlamalarni kiriting
```

Desktop maskot uchun (ixtiyoriy) [Node.js](https://nodejs.org) kerak:

```zsh
cd desktop && npm install && cd ..
```

Ishga tushirish:

```zsh
source .venv/bin/activate
python -m yordamchi --voice
```

## Ruxsatlar (bir marta)

macOS har bir imkoniyat uchun alohida ruxsat so'raydi. Ruxsat yordamchini ishga tushirgan dasturga beriladi
(Terminal, iTerm yoki VS Code). Ruxsat berilgandan keyin yordamchini qayta ishga tushiring.

**System Settings → Privacy & Security** bo'limida:

1. **Accessibility** — oynalar, tugmalar, klaviatura va sichqoncha. Birinchi ishga tushishda tizim o'zi so'raydi.
2. **Microphone** — ovozli rejim.
3. **Screen Recording** — `read_screen_text` (ekranni OCR qilish) va ko'rish plugini.
4. **Automation** — Safari, Chrome, System Events'ni boshqarish. Har bir dastur uchun birinchi marta
   "... boshqarishga ruxsat berasizmi?" deb so'raydi, **OK** bosing.
5. **Input Monitoring** — Control+Option+X (to'xtatish) va Control+Option+J (gapirish) tugmalari. Ishga
   tushganda "ro'yxatdan o'tmadi" chiqsa, shu yerda terminalni yoqing.

Ruxsat yetishmasa, yordamchi qaysi sozlamani yoqish kerakligini aytadi.

## Tugmalar

macOS'da `cmd` ishlatiladi. Model ba'zan Windows uslubida `ctrl+c` deydi, `press_keys` uni avtomatik o'giradi:

| So'ralgan | Yuboriladi |
|---|---|
| `ctrl+c` / `ctrl+v` / `ctrl+s` | `cmd+c` / `cmd+v` / `cmd+s` |
| `ctrl+left` / `ctrl+right` | `option+left` / `option+right` (so'z bo'yicha) |
| `ctrl+home` / `ctrl+end` | `cmd+up` / `cmd+down` |
| `alt+f4` | `cmd+w` |
| `alt+tab` | `cmd+tab` |
| `win` | `cmd+space` (Spotlight) |

Terminal ilovalarida (Terminal, iTerm, Warp ...) `ctrl` o'zgarmaydi, chunki u yerda `ctrl+c` buyruqni to'xtatadi.

Kill switch (joriy vazifani darhol to'xtatish): **Control+Option+X**.

## Hozircha yo'q

- **O'rgatish rejimi** (skill yozish va takrorlash) — Windows hook'lariga bog'liq. Mac'da so'ralsa, yordamchi
  buni aytadi va vazifani oddiy vositalar bilan bajaradi.
- **Echo cancellation** — Jarvis o'z ovozini mikrofondan ayira olmaydi. Naushnik ishlating yoki karnay ovozini
  pasaytiring, aks holda gapini bo'lish (barge-in) o'z ovozidan ishga tushishi mumkin.
- **Boshqa ilovalar ovozini pasaytirish** (ducking) — macOS'da ilovalar bo'yicha ovoz API'si yo'q.
- **Ovoz chiqayotganini tekshirish** — `youtube_play` videoni ochadi, lekin tovush borligini tekshira olmaydi.
- **Ekran yorqinligi** — `brew install brightness` o'rnatilgan bo'lsa ishlaydi.

## Muammo bo'lsa

Xato chiqsa, terminal chiqishini va `logs/` papkasidagi oxirgi faylni yuboring.
