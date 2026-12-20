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