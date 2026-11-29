# Hissa qo'shish

Rahmat! Har qanday yordam qadrlanadi: xato haqida xabar, tarjima, plugin, yangi platforma qatlami.

## Ishga tushirish

```powershell
py -3 -m venv .venv
.venv\Scripts\pip install -e ".[all,dev]"
.venv\Scripts\python -m pytest -q
cd desktop; npm install          # desktop maskot ustida ishlasangiz
```

## Qoidalar

- Yangi funksiya iloji boricha **plugin** bo'lsin ([docs/PLUGINS.md](docs/PLUGINS.md)) — yadro kichik va barqaror qoladi.
- Har bir tuzatish uchun regressiya testi (`tests/`). Testlar haqiqiy LLM, mikrofon yoki foydalanuvchi
  fayllariga tegmasligi kerak (soxta LLM, `tmp_path`, `monkeypatch`).
- Kod izohlari o'zbekcha yoki inglizcha; model ko'radigan matnlar (vosita tavsiflari, system prompt) inglizcha.
- Shaxsiy ma'lumot (ismlar, kontaktlar, ichki manzillar, loglar) commit qilinmasin — `data/`, `logs/`,
  `.env`, `private/` `.gitignore`da.
- Xavfli amal (yuborish, o'chirish, pul, tizim sozlamasi) qo'shsangiz — `risk="confirm"`.

## O'zgarish yuborish (fork va pull request)

Asosiy repoga to'g'ridan-to'g'ri `git push` qilib bo'lmaydi — o'zgarish **pull request** (PR) orqali keladi,
muallif ko'rib chiqib qo'shadi.

1. GitHub'da repo sahifasida **Fork** tugmasini bosing — o'z akkauntingizda nusxa paydo bo'ladi.
2. Allaqachon `git clone` qilgan bo'lsangiz, fork'ni qo'shing va o'zgarishni alohida branch'ga oling:

   ```powershell
   git remote rename origin upstream
   git remote add origin https://github.com/<sizning-login>/AI-yordamchi.git
   git switch -c yangi-funksiya-nomi        # qilingan o'zgarishlar shu branch'ga o'tadi
   git add -A
   git commit -m "Nima qilingani qisqacha"
   git push -u origin yangi-funksiya-nomi
   ```

3. GitHub o'z fork'ingizda **Compare & pull request** tugmasini ko'rsatadi — bosing, nima va nima uchun
   o'zgarganini yozing, yuboring.
4. Asosiy repo yangilansa, branch'ingizni yangilab turing:

   ```powershell
   git fetch upstream
   git rebase upstream/main
   git push --force-with-lease
   ```

Bitta PR — bitta mavzu (kichik PR tez ko'rib chiqiladi). `pytest -q` yashil bo'lsin.
