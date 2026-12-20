"""Minimal password policy. Length matters far more than 'complexity'."""

MIN_LENGTH = 10

_COMMON = {
    "password", "passw0rd", "qwerty", "qwertyuiop", "letmein", "welcome",
    "iloveyou", "admin", "abc", "abcdef", "monkey", "dragon", "football",
}


def check_password_strength(password: str) -> str | None:
    """Return a problem description, or None if the password is acceptable."""
    if len(password) < MIN_LENGTH:
        return f"Too short: use at least {MIN_LENGTH} characters (a few random words works well)."
    if password.isdigit():
        return "Digits only is too easy to guess."
    if len(set(password)) < 5:
        return "Too repetitive."
    lowered = password.lower()
    if lowered in _COMMON or lowered.rstrip("0123456789") in _COMMON:
        return "That is a very common password."
    return None