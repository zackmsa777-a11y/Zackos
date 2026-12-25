"""Account checks shared by the graphical, text and service entry points."""
import re


def check_hostname(name):
    # Linux limits the complete host name to 64 bytes and DNS labels to 63.
    if not isinstance(name, str) or len(name) > 64 or not all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
            for part in name.split(".")):
        raise ValueError("Use up to 64 letters, digits, dots or hyphens for the computer name.")


def check_username(name, base=None):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", name):
        raise ValueError("Start the username with a lowercase letter or _. "
                         "Use up to 32 lowercase letters, digits, underscores or hyphens.")
    if name in ("root", "lightdm"):
        raise ValueError("That username is reserved. Choose a different name for your account.")
    if base is not None:
        # useradd creates a private group with the same name on ZackOS.
        for file in ("passwd", "group"):
            if any(line.partition(":")[0] == name for line in (base / "etc" / file).read_text().splitlines()):
                raise ValueError("That name is already in use by an account or group. Choose another username.")


def check_password(value, libc="glibc"):
    if not isinstance(value, str) or not value.strip() or any(c in value for c in "\r\n\x00"):
        raise ValueError("Enter a nonblank password on one line.")
    # libxcrypt's 512-byte passphrase buffer includes the trailing NUL.
    if len(value.encode("utf-8")) > 511:
        raise ValueError("Use a shorter password. The limit is 511 UTF-8 bytes.")
    # musl's SHA-512 crypt rejects longer input even if setup accepts it.
    if libc == "musl" and len(value.encode("utf-8")) > 256:
        raise ValueError("The musl console supports passwords up to 256 UTF-8 bytes.")
