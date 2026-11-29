"""O'rgatilgan skill'ni ishonchli ijroga tayyorlash (Telegram "Saved Messages" holati)."""

from yordamchi.teach import _norm_name, prepare


def _click(name, title, ctrl="ButtonControl", proc="telegram.exe"):
    return {"type": "click", "name": name, "ctrl": ctrl, "process": proc, "window_title": title,
            "rel": [0.1, 0.5], "win_size": [1000, 700]}


def test_occluded_menu_item_is_marked_and_expected_window_recorded():
    steps = [
        {"type": "text", "text": "tele"}, {"type": "key", "combo": "enter"},           # Start menyu yozuvi
        {"type": "launch", "process": "telegram.exe", "app": "Telegram", "window_title": "Telegram (241768)"},
        _click("Main menu", "Telegram (241768)"),
        _click("Hydrolife (1 unread chat)", "Telegram (241768)", "ListItemControl"),   # aslida "Saved Messages"
        _click("Write a message...", "‎Saved Messages – (241768)", "EditControl"),
        {"type": "text", "text": "Salom"}, {"type": "key", "combo": "enter"},
        {"type": "key", "combo": "esc"},
        _click("Minimize", "Telegram (241768)"),
        _click("Tugatish va saqlash", "AI-yordamchi - Google Chrome", proc="chrome.exe"),  # o'z paneli
    ]
    out = prepare(steps)
    assert out[0]["type"] == "launch"                                   # "tele"+Enter tashlandi
    assert all("AI-yordamchi" not in s.get("window_title", "") for s in out)
    item = next(s for s in out if s.get("name", "").startswith("Hydrolife"))
    assert item["name_unsure"] and item["after_title"].endswith("Saved Messages – (241768)")
    field = next(s for s in out if s.get("name") == "Write a message...")
    assert "after_title" not in field                                   # sarlavhani esc o'zgartirgan, bosish emas
    assert prepare(out) == out                                          # qayta qo'llash xavfsiz


def test_matching_destination_keeps_name():
    out = prepare([_click("Ali Valiyev", "Telegram", "ListItemControl"), _click("Write a message...", "Ali Valiyev")])
    assert out[0]["after_title"] == "Ali Valiyev" and not out[0].get("name_unsure")


def test_names_ignore_counters():
    assert _norm_name("Hydrolife (1 unread chat)") == _norm_name("Hydrolife (12 unread chats)") == "hydrolife"
