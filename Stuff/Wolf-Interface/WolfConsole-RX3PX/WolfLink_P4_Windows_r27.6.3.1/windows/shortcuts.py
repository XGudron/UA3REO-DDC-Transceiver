"""Bindings use physical keyboard codes so Russian and US layouts work alike."""

import json, re
from language import tr

ROWS = [
    ("ptt", "PTT · удерживать", "ControlLeft"),
    ("tune", "TUNE · удерживать", "T"),
    ("mox", "Приём / передача", "Space"),
    ("down", "Частота − шаг", "ArrowLeft"),
    ("up", "Частота + шаг", "ArrowRight"),
    ("fastUp", "Частота + 10 шагов", "ArrowUp"),
    ("fastDown", "Частота − 10 шагов", "ArrowDown"),
    ("mute", "Звук в динамиках", "M"),
    ("escape", "Выход / сброс ввода", "Escape"),
    ("enter", "Применить частоту", "Enter"),
]
for a, b, step in zip(
    ("Q", "W", "E", "R", "Shift+T", "Y", "U"), "ASDFGHJ", (1000000, 100000, 10000, 1000, 100, 10, 1)
):
    ROWS.extend([(f"hz{step}", f"+{step} Hz", a), (f"hz-{step}", f"−{step} Hz", b)])
for group, label, up, down in [
    ("band", "Диапазон", "Shift+M", "N"),
    ("mode", "Вид модуляции", "X", "Shift+Z"),
]:
    ROWS.extend([(group + "Up", label + " +", up), (group + "Down", label + " −", down)])
ROWS.extend([(f"digit{i}", str(i), str(i)) for i in range(10)])
DEFAULT = {a: k for a, _, k in ROWS}


def normal(text):
    if not text.strip():
        return ""
    aliases = {
        "[": "BracketLeft",
        "]": "BracketRight",
        "esc": "Escape",
        "rightshift": "ShiftRight",
        "leftshift": "ShiftLeft",
        "leftcontrol": "ControlLeft",
        "rightcontrol": "ControlRight",
        "return": "Enter",
        "spacebar": "Space",
        "option": "Alt",
        "cmd": "Meta",
        "control": "Ctrl",
    }
    named = "Space Enter Escape ShiftRight ShiftLeft ControlLeft ControlRight ArrowUp ArrowDown ArrowLeft ArrowRight BracketLeft BracketRight Backspace Tab Home End PageUp PageDown Minus Equal Slash Period Comma Backquote Backslash Semicolon Quote".split()
    parts = [s.strip().lower() for s in text.split("+")]
    mods = [aliases.get(m, m.title()) for m in parts[:-1]]
    key = aliases.get(
        parts[-1], next((x for x in named if x.lower() == parts[-1]), parts[-1].upper())
    )
    if (
        len(mods) != len(set(mods))
        or any(m not in ("Shift", "Ctrl", "Alt", "Meta") for m in mods)
        or not (re.fullmatch(r"[A-Z0-9]|F(?:[1-9]|1[0-9]|2[0-4])", key) or key in named)
    ):
        raise ValueError(tr("Неизвестная клавиша") + " · " + text)
    return "+".join([m for m in ("Ctrl", "Alt", "Meta", "Shift") if m in mods] + [key])


def saved(prefs):
    try:
        override = json.loads(str(prefs.value("shortcuts", "{}")))
        return {k: ("ControlLeft" if k=="ptt" else "" if str(override.get(k,v)).split("+")[-1] in ("F12","ControlLeft") else override.get(k,v)) for k,v in DEFAULT.items()}
    except (AttributeError, ValueError):
        return dict(DEFAULT)


class KeySettings:
    def __init__(self, form, prefs):
        from PySide6.QtWidgets import QLineEdit, QPushButton, QLabel

        self.prefs = prefs
        self.fields = {}
        values = saved(prefs)
        help = QLabel(
            tr(
                "Укажите клавишу или сочетание, например Shift+T. Пустое поле отключает команду. Левый Control зарезервирован для PTT; для сочетаний используйте правый Control или Command. F12 не используется."
            )
        )
        help.setWordWrap(True)
        form.addRow(help)
        reset = QPushButton(tr("Исходные назначения"))
        form.addRow(reset)
        for action, title, _ in ROWS:
            box = QLineEdit(values[action])
            if action=="ptt":box.setReadOnly(True)
            form.addRow(tr(title), box)
            self.fields[action] = box
        reset.clicked.connect(self.reset)

    def reset(self):
        for action, box in self.fields.items():
            box.setText(DEFAULT[action])

    def values(self):
        bindings = {}
        used = set()
        for a, b in self.fields.items():
            key = "ControlLeft" if a=="ptt" else normal(b.text())
            if a!="ptt" and key.split("+")[-1] in ("F12","ControlLeft"):
                raise ValueError(tr("Левый Control зарезервирован для PTT; F12 отключена"))
            if key and key in used:
                raise ValueError(tr("Клавиша назначена дважды") + " · " + key)
            used.add(key)
            bindings[a] = key
        return bindings

    def apply(self):
        self.prefs.setValue("shortcuts", json.dumps(self.values()))
