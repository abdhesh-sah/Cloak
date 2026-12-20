"""Password policy. Length matters far more than 'complexity'.

This is a quick sanity filter, not a strength meter: it rejects short passwords,
very common ones (also when disguised with digits, symbols or l33t-speak), keyboard
walks and simple repetitions. A long passphrase of random words always passes.
"""

import re
import unicodedata

MIN_LENGTH = 12

# A few hundred of the most common passwords/words people build passwords from.
_COMMON = frozenset("""
password passw0rd passwd pass pwd secret admin administrator root user guest login
welcome letmein trustno1 iloveyou iloveu monkey dragon football baseball basketball
soccer hockey master shadow sunshine princess superman batman spiderman starwars
pokemon naruto hello hello123 hunter michael jennifer jessica ashley charlie daniel
thomas robert andrew joshua matthew hannah jordan tigger buster ginger pepper cookie
summer winter spring autumn december january february march april june july august
september october november monday friday sunday computer internet laptop samsung
iphone android google facebook youtube twitter instagram amazon microsoft windows
linux ubuntu apple orange banana cheese chocolate coffee pizza banana killer
ninja pirate wizard hacker cracker liverpool arsenal chelsea barcelona realmadrid
yankees lakers cowboys steelers mustang ferrari porsche mercedes toyota honda
nepal kathmandu everest namaste pokhara lalitpur bhaktapur india delhi mumbai
qwerty qwertyuiop qwertyui asdfgh asdfghjkl zxcvbn zxcvbnm azerty qazwsx qazwsxedc
1qaz2wsx 1q2w3e4r 1q2w3e 123qwe qwe123 zaq12wsx abc abcd abcdef abcdefg abcdefgh
abc123 abcd1234 a1b2c3 test testing test123 temp temp123 changeme default password1
mypassword mypass newpassword letmein1 welcome1 passw0rd1 p4ssw0rd p455w0rd
loveyou lovely forever freedom whatever nothing blessed angel angels heaven jesus
godisgood lovers baby babygirl sweety sweetie honey butterfly flower flowers rainbow
mother father brother sister family friends friend cheese tiger lion eagle wolf
""".split())

_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890")
_LEET = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t",
                       "8": "b", "@": "a", "$": "s", "!": "i", "|": "l", "+": "t"})


def _normalize(password: str) -> str:
    """The same normalization the key derivation uses, so lengths mean the same thing."""
    return unicodedata.normalize("NFKC", password)


def _is_walk(text: str) -> bool:
    """Is the whole text a run along the keyboard (forwards or backwards) or the alphabet?"""
    t = text.lower()
    runs = (*_KEYBOARD_ROWS, "abcdefghijklmnopqrstuvwxyz")
    return any(len(t) >= 6 and (t in r or t[::-1] in r) for r in runs)


def _is_repeated_block(text: str) -> bool:
    """abcabcabc, 12341234, passpass ..."""
    return bool(re.fullmatch(r"(.{1,6}?)\1{2,}", text)) or bool(re.fullmatch(r"(.{2,6}?)\1+", text))


def _variants(text: str) -> set[str]:
    """Ways a person might have disguised a common word: digits/symbols around it,
    l33t-speak inside it, or both."""
    edge = r"^[\W\d_]+|[\W\d_]+$"
    lowered = text.lower()
    tail_stripped = re.sub(r"[\W\d_]+$", "", lowered)
    return {
        re.sub(edge, "", lowered),                          # Password123!  -> password
        re.sub(edge, "", lowered.translate(_LEET)),         # P@ssw0rd      -> password
        re.sub(edge, "", tail_stripped.translate(_LEET)),   # P@ssw0rd2024! -> password
        re.sub(r"[\W\d_]+", "", lowered),                  # pass-word-1   -> password
    }


def check_password_strength(password: str) -> str | None:
    """Return a problem description, or None if the password is acceptable."""
    password = _normalize(password)
    if len(password) < MIN_LENGTH:
        return f"Too short: use at least {MIN_LENGTH} characters (a few random words works well)."
    if password.isdigit():
        return "Digits only is too easy to guess."
    if len(set(password)) < 5:
        return "Too repetitive."
    lowered = password.lower()
    variants = _variants(password)
    if _is_walk(lowered) or any(_is_walk(v) for v in variants):
        return "Keyboard patterns and simple sequences are easy to guess."
    if _is_repeated_block(lowered):
        return "A short pattern repeated is easy to guess."
    if lowered in _COMMON or variants & _COMMON:
        return "That is a very common password."
    return None
