"""macOS vositalari: Windows'dagi ``windows/apps/system/browser/shell/_input`` modullarining o'rnini bosadi.

Nomlar va parametrlar bir xil (agent, skill, panel ikkala tizimda bir xil ishlaydi). Ishlatiladigan API'lar:
  - Accessibility (AXUIElement) — oynalar, tugmalar, maydonlar (System Settings > Privacy & Security >
    Accessibility'da terminal/Python'ga ruxsat kerak);
  - Quartz CGEvent — klaviatura va sichqoncha;
  - AppleScript (osascript) — ovoz, brauzer vkladkalari, tizim amallari;
  - NSWorkspace — ilovalar ro'yxati va ishga tushirish.
``tools/__init__.load_all`` macOS'da bu modullarni Windows modullari nomi ostida ro'yxatga oladi.
"""
