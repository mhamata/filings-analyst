"""Recovery keys and the signed owner cookie (D7.1)."""
from __future__ import annotations

import hashlib
import hmac
import uuid

import pytest

from api import session
from fa.user_work import owner_keys

SECRET = b"s" * 32
OWNER = uuid.UUID("3f1d3c55-2a5e-4f7b-9d0e-7b3a3f0c6a11")
signer = owner_keys.OwnerCookieSigner(SECRET)


def test_a_recovery_key_is_fa1_and_lowercase_unpadded_base32_of_32_bytes():
    key = owner_keys.new_recovery_key()
    assert owner_keys.KEY_PATTERN.match(key) and len(key) == len("fa1_") + 52


def test_each_recovery_key_is_new():
    assert len({owner_keys.new_recovery_key() for _ in range(100)}) == 100


def test_the_stored_value_is_the_sha256_of_the_key():
    key = owner_keys.new_recovery_key()
    assert owner_keys.key_hash(key) == hashlib.sha256(key.encode("ascii")).digest()


@pytest.mark.parametrize("value", ["", "fa1_", "fa1_" + "A" * 52, "fa2_" + "a" * 52, "fa1_" + "a" * 51, "fa1_" + "1" * 52])
def test_a_malformed_key_has_no_lookup_value(value):
    assert owner_keys.key_hash(value) is None


def test_a_signed_cookie_round_trips():
    assert signer.parse(signer.token(OWNER, 3)) == owner_keys.OwnerClaim(OWNER, 3)


def test_a_tampered_generation_is_rejected():
    owner_text, _generation, signature = signer.token(OWNER, 1).split(".")
    assert signer.parse(f"{owner_text}.2.{signature}") is None


def test_a_cookie_signed_with_another_secret_is_rejected():
    assert signer.parse(owner_keys.OwnerCookieSigner(b"x" * 32).token(OWNER, 1)) is None


def test_a_signature_without_the_owner_context_label_is_rejected():
    plain = hmac.new(SECRET, f"{OWNER}.1".encode(), hashlib.sha256).hexdigest()
    assert signer.parse(f"{OWNER}.1.{plain}") is None


def test_a_session_cookie_never_validates_as_an_owner_cookie():
    owner = owner_keys.OwnerCookieSigner(session._SECRET)
    assert owner.parse(session.session_token(session.new_session_id())) is None


@pytest.mark.parametrize("value", [None, "", "a.b", f"{str(OWNER).upper()}.1.{'0' * 64}", f"{OWNER}.01.{'0' * 64}",
                                   f"{OWNER}.1.{'é' * 64}", f"{OWNER}.1.{'0' * 63}", f"{OWNER}.1.{'0' * 64}.x"])
def test_malformed_cookies_are_rejected(value):
    assert signer.parse(value) is None
