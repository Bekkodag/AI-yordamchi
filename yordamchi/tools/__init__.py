"""Barcha tool modullarini yuklaydi va umumiy registry'ni qaytaradi."""

from __future__ import annotations

from .base import Risk, Tool, ToolError, ToolRegistry, registry


# macOS'da Windows modullari o'rniga shular (nomlari bir xil — boshqa modullar `from .windows import ...` qiladi)
MAC_MODULES = ("_input", "windows", "apps", "system", "browser", "shell")


def _alias_mac_modules() -> None:
    import importlib
    import sys

    for name in MAC_MODULES:
        sys.modules[f"{__name__}.{name}"] = importlib.import_module(f"{__name__}.mac.{name}")


def load_all() -> ToolRegistry:
    import sys

    if sys.platform == "darwin":
        _alias_mac_modules()
    from . import apps, browser, files, memory, reader, session, shell, skills, system, web, windows  # noqa: F401
    from .. import usertools

    usertools.ensure_loaded()  # paneldan yaratilgan vositalar (data/tools/*.json)
    return registry


__all__ = ["Risk", "Tool", "ToolError", "ToolRegistry", "load_all", "registry"]
