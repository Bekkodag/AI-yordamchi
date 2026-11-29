"""AI-yordamchi — o'zbekcha ovozli kompyuter yordamchisi."""

import os as _os

# Ovoz detektori (pysilero_vad, ggml + OpenMP) oqimlari standart holatda ish tugagach ham "aylanib" kutadi:
# bo'sh turganda 3 ta yadro 100% band bo'lib, kuler to'xtamay ishlaydi. PASSIVE — kutayotgan oqim uxlaydi
# (o'lchov: ~300% → ~3% CPU; har 32 ms bo'lak ~0.2 → ~1 ms). OpenMP DLL yuklanishidan oldin o'rnatilishi shart.
_os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")

__version__ = "0.1.0"
__author__ = "Bek-dag Farhod Eliboyev"
__url__ = "https://github.com/Bekkodag/AI-yordamchi"
