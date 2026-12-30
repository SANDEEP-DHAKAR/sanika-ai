"""Lists the speech voices installed in Windows."""

import logging
import winreg
from dataclasses import dataclass

log = logging.getLogger(__name__)
_ROOT = r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens"


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    female: bool


def installed_voices() -> list[Voice]:
    """Female voices first."""
    voices = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _ROOT) as root:
            for index in range(winreg.QueryInfoKey(root)[0]):
                token = winreg.EnumKey(root, index)
                try:
                    name = winreg.QueryValue(root, token)
                    with winreg.OpenKey(root, token + r"\Attributes") as attributes:
                        gender = winreg.QueryValueEx(attributes, "Gender")[0]
                except OSError:
                    continue
                voices.append(Voice(token, name or token, gender.lower() == "female"))
    except OSError:
        log.warning("Windows voices could not be listed")
    return sorted(voices, key=lambda v: (not v.female, v.name))
