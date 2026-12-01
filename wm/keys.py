import re
import ctypes
from loguru import logger
from functools import cache
from dataclasses import dataclass

# typed name -> ours, Mod follows the Modifier setting
MODIFIER_ALIASES = {
    "mod": "Mod",
    "$mod": "Mod",
    "super": "Super",
    "mod4": "Super",
    "win": "Super",
    "logo": "Super",
    "alt": "Alt",
    "mod1": "Alt",
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "shift": "Shift",
}
MOD_CHOICES = ("Super", "Alt", "Ctrl")
KEY_NAME = re.compile(r"[A-Za-z0-9_]+")
XKB_KEYSYM_CASE_INSENSITIVE = 1


class ChordError(ValueError):
    pass


@dataclass(frozen=True)
class Chord:
    modifiers: tuple[str, ...]
    key: str

    def __str__(self) -> str:
        return "+".join([*self.modifiers, self.key])

    def with_mod(self, mod: str) -> "Chord":
        modifiers = (mod if m == "Mod" else m for m in self.modifiers)
        return Chord(tuple(dict.fromkeys(modifiers)), self.key)


@cache
def get_xkb():
    try:
        xkb = ctypes.CDLL("libxkbcommon.so.0")
    except OSError:
        logger.error("libxkbcommon not found, typed keybinds can't be checked")
        return None
    xkb.xkb_keysym_from_name.restype = ctypes.c_uint32
    xkb.xkb_keysym_from_name.argtypes = [ctypes.c_char_p, ctypes.c_int]
    xkb.xkb_keysym_get_name.argtypes = [
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_size_t,
    ]
    return xkb


def get_key_name(key: str) -> str | None:
    if not KEY_NAME.fullmatch(key):
        return None
    xkb = get_xkb()
    if xkb is None:
        return key
    keysym = xkb.xkb_keysym_from_name(key.encode(), XKB_KEYSYM_CASE_INSENSITIVE)
    if not keysym:
        return None
    name = ctypes.create_string_buffer(64)
    xkb.xkb_keysym_get_name(keysym, name, len(name))
    return name.value.decode()


def get_mod_choice(value) -> str:
    value = str(value or "").title()
    return value if value in MOD_CHOICES else MOD_CHOICES[0]


def parse_chord(keys: str) -> Chord:
    *names, key = (part.strip() for part in keys.split("+"))
    modifiers = []
    for name in names:
        modifier = MODIFIER_ALIASES.get(name.lower())
        if modifier is None:
            raise ChordError(
                f"Unknown modifier {name!r}" if name else "Missing a modifier"
            )
        if modifier in modifiers:
            raise ChordError(f"{modifier} is in there twice")
        modifiers.append(modifier)
    if not key:
        raise ChordError("Missing the key")
    if key.lower() in MODIFIER_ALIASES:
        raise ChordError("Ends on a modifier, add a key")
    name = get_key_name(key)
    if name is None:
        raise ChordError(f"Unknown key {key!r}")
    return Chord(tuple(modifiers), name)
