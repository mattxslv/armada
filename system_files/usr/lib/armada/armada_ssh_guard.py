"""Refuse to enable SSH while the image's default password is still set."""
import ctypes
import ctypes.util

DEFAULT_USER = "armada"
DEFAULT_PASSWORD = "armada"
SHADOW = "/etc/shadow"
MESSAGE = "Change the default password before enabling SSH: open a terminal and run passwd"


def system_crypt(password, setting):
    lib = ctypes.CDLL(ctypes.util.find_library("crypt") or "libcrypt.so.2")
    lib.crypt.restype = ctypes.c_char_p
    lib.crypt.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    result = lib.crypt(password.encode(), setting.encode())
    return result.decode() if result else None


def default_password_active(shadow=SHADOW, crypt=system_crypt):
    try:
        with open(shadow, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return False
    for line in lines:
        fields = line.split(":")
        if len(fields) < 2 or fields[0] != DEFAULT_USER:
            continue
        stored = fields[1]
        if not stored or stored[0] in "!*":
            return False
        try:
            return crypt(DEFAULT_PASSWORD, stored) == stored
        except (OSError, AttributeError, TypeError, ValueError):
            return False
    return False


def ensure_ssh_allowed(shadow=SHADOW, crypt=system_crypt):
    if default_password_active(shadow, crypt):
        raise RuntimeError(MESSAGE)
