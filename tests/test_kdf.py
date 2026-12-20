import sys
from pathlib import Path

import pytest

# Ensure the project root is importable when pytest is launched outside Cloak's
# project directory (for example, from an IDE terminal).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cloak.kdf import KEY_LEN, SALT_LEN, KdfParams, derive_key, new_salt  # type: ignore[import-not-found]
# Weak, fast settings so the tests run quickly. Never use these for real files.
FAST = KdfParams(time_cost=1, memory_kib=64, parallelism=1)


def test_key_has_correct_length():
    assert len(derive_key("password", new_salt(), FAST)) == KEY_LEN


def test_same_inputs_give_same_key():
    salt = new_salt()
    assert derive_key("password", salt, FAST) == derive_key("password", salt, FAST)


def test_different_salt_gives_different_key():
    assert derive_key("password", new_salt(), FAST) != derive_key("password", new_salt(), FAST)


def test_different_password_gives_different_key():
    salt = new_salt()
    assert derive_key("password1", salt, FAST) != derive_key("password2", salt, FAST)


def test_unicode_forms_are_equivalent():
    salt = new_salt()
    composed = "caf\u00e9"        # é as one character
    decomposed = "cafe\u0301"     # e + combining accent
    assert derive_key(composed, salt, FAST) == derive_key(decomposed, salt, FAST)


def test_devanagari_password_works():
    assert len(derive_key("नमस्ते123", new_salt(), FAST)) == KEY_LEN


def test_empty_password_rejected():
    with pytest.raises(ValueError):
        derive_key("", new_salt(), FAST)


def test_wrong_salt_length_rejected():
    with pytest.raises(ValueError):
        derive_key("password", b"short", FAST)


def test_salt_is_random_and_right_length():
    a, b = new_salt(), new_salt()
    assert len(a) == SALT_LEN and a != b