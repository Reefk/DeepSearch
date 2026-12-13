"""The global shortcut as text (``desktop.hotkey`` in config.yaml, e.g. ``ctrl+shift+space``)
turned into the two numbers Windows' ``RegisterHotKey`` takes: the modifier flags and the key's
virtual-key code. Pure logic, so it is tested on every system."""

from dataclasses import dataclass

# Windows modifier flags (RegisterHotKey's fsModifiers).
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008

MODIFIERS: dict[str, tuple[int, str]] = {
    "ctrl": (MOD_CONTROL, "Ctrl"),
    "control": (MOD_CONTROL, "Ctrl"),
    "shift": (MOD_SHIFT, "Shift"),
    "alt": (MOD_ALT, "Alt"),
    "win": (MOD_WIN, "Win"),
}

# Named keys and their virtual-key codes. Letters, digits and F1-F24 are computed.
NAMED_KEYS: dict[str, tuple[int, str]] = {
    "space": (0x20, "Space"),
    "tab": (0x09, "Tab"),
    "enter": (0x0D, "Enter"),
    "insert": (0x2D, "Insert"),
    "delete": (0x2E, "Delete"),
    "home": (0x24, "Home"),
    "end": (0x23, "End"),
    "pageup": (0x21, "PageUp"),
    "pagedown": (0x22, "PageDown"),
    "up": (0x26, "Up"),
    "down": (0x28, "Down"),
    "left": (0x25, "Left"),
    "right": (0x27, "Right"),
}


class HotkeyError(ValueError):
    """The shortcut text can't be used; the message says why, in plain words."""


@dataclass(frozen=True, slots=True)
class Hotkey:
    modifiers: int
    """``MOD_*`` flags, OR-ed together."""
    key: int
    """The key's virtual-key code."""
    label: str
    """How to show it, e.g. ``Ctrl+Shift+Space``."""


def parse_hotkey(text: str) -> Hotkey:
    """``"ctrl+shift+space"`` -> the flags and key code. Case and spaces don't matter.

    At least one modifier is required: a shortcut without one would take the key away from
    every other app (typing a space anywhere would open the window)."""
    parts = [part.strip().lower() for part in text.split("+")]
    if not text.strip() or any(not part for part in parts):
        raise HotkeyError(f"{text!r} isn't a shortcut. Write it like ctrl+shift+space.")
    modifiers = 0
    labels: list[str] = []
    for part in parts[:-1]:
        if part not in MODIFIERS:
            raise HotkeyError(
                f"{part!r} in {text!r} isn't a modifier key. Use ctrl, shift, alt or win."
            )
        flag, label = MODIFIERS[part]
        if modifiers & flag:
            raise HotkeyError(f"{label} appears twice in {text!r}.")
        modifiers |= flag
        labels.append(label)
    key, key_label = _key(parts[-1], text)
    if not modifiers:
        raise HotkeyError(
            f"{text!r} needs a modifier key (ctrl, shift, alt or win), so the key still works "
            "in other apps."
        )
    return Hotkey(modifiers=modifiers, key=key, label="+".join([*labels, key_label]))


def _key(name: str, text: str) -> tuple[int, str]:
    if name in MODIFIERS:
        raise HotkeyError(f"{text!r} ends with a modifier; add a key, like ctrl+shift+space.")
    if name in NAMED_KEYS:
        return NAMED_KEYS[name]
    if len(name) == 1 and ("a" <= name <= "z" or "0" <= name <= "9"):
        return ord(name.upper()), name.upper()  # VK codes of A-Z and 0-9 are their ASCII codes
    if name.startswith("f") and name[1:].isdigit() and 1 <= int(name[1:]) <= 24:
        return 0x70 + int(name[1:]) - 1, name.upper()  # VK_F1 is 0x70
    raise HotkeyError(
        f"{name!r} in {text!r} isn't a key this setting knows. Use a letter, a digit, F1-F24, "
        "or one of: " + ", ".join(NAMED_KEYS) + "."
    )
