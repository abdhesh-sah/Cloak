# tests/test_policy.py
import pytest

from cloak.policy import check_password_strength


@pytest.mark.parametrize("weak", [
    "short", "1234567890", "password12345", "aaaaaaaaaaaa", "qwertyuiop", "Password1",
])
def test_weak_passwords_rejected(weak):
    assert check_password_strength(weak) is not None


@pytest.mark.parametrize("strong", [
    "correct horse battery staple", "नमस्ते-नेपाल-काठमाडौं", "x7#Qm2!vLp9zR",
])
def test_strong_passwords_accepted(strong):
    assert check_password_strength(strong) is None

@pytest.mark.parametrize("disguised", [
    "Password123!", "P@ssw0rd2024!!", "1iloveyou1234", "qwertyuiop1234",
    "abcabcabcabc", "Kathmandu2024!!", "pass-word-12345", "zxcvbnm123456",
])
def test_disguised_common_passwords_rejected(disguised):
    assert check_password_strength(disguised) is not None


def test_length_is_measured_after_normalization():
    # The two are the same text; length must not depend on how it was typed.
    composed, decomposed = "é" * 6, "e\u0301" * 6
    assert (check_password_strength(composed) is None) == (check_password_strength(decomposed) is None)


def test_minimum_length_is_twelve():
    assert check_password_strength("x7#Qm2!vLp9") is not None      # 11 characters
    assert check_password_strength("x7#Qm2!vLp9z") is None         # 12 characters
