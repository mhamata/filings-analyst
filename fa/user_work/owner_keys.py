"""Recovery keys and the signed ``fa_owner`` cookie (D7.1).

A recovery key is ``fa1_`` plus lowercase unpadded base32 of 32 random
bytes. The server keeps only ``sha256(key)``; a fast hash is adequate for 256
random bits. The browser holds ``<owner_uuid>.<generation>.<hmac>``, signed
with the session secret under its own context label, so a session cookie's
signature can never validate as an owner cookie (or the reverse).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass

KEY_PREFIX = "fa1_"
KEY_PATTERN = re.compile(r"^fa1_[a-z2-7]{52}$")
OWNER_COOKIE = "fa_owner"
OWNER_COOKIE_MAX_AGE = 400 * 24 * 3600
CONTEXT_LABEL = b"fa_owner:v1"
_SIGNATURE_HEX_LENGTH = 64
_GENERATION_DIGITS = 9


def new_recovery_key() -> str:
    encoded = base64.b32encode(secrets.token_bytes(32)).decode("ascii").rstrip("=").lower()
    return KEY_PREFIX + encoded


def key_hash(recovery_key: str) -> bytes | None:
    """The stored lookup value, or None for anything that is not a well-formed key."""
    candidate = recovery_key.strip()
    if not KEY_PATTERN.match(candidate):
        return None
    return hashlib.sha256(candidate.encode("ascii")).digest()


@dataclass(frozen=True)
class OwnerClaim:
    """What a valid cookie asserts; the generation is checked against the store."""
    owner_id: uuid.UUID
    generation: int


class OwnerCookieSigner:
    def __init__(self, secret: bytes) -> None:
        self._secret = secret

    def _signature(self, owner_id: uuid.UUID, generation: int) -> str:
        message = CONTEXT_LABEL + b"\x00" + f"{owner_id}.{generation}".encode("ascii")
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def token(self, owner_id: uuid.UUID, generation: int) -> str:
        return f"{owner_id}.{generation}.{self._signature(owner_id, generation)}"

    def parse(self, value: str | None) -> OwnerClaim | None:
        """The claim inside a cookie value, or None for anything unsigned,
        tampered with, signed under another context, or malformed."""
        parts = (value or "").split(".")
        if len(parts) != 3:
            return None
        owner_text, generation_text, signature = parts
        owner_id = _canonical_uuid(owner_text)
        generation = _generation(generation_text)
        if owner_id is None or generation is None:
            return None
        # compare_digest raises TypeError on non-ASCII text; such a signature is never ours.
        if len(signature) != _SIGNATURE_HEX_LENGTH or not signature.isascii():
            return None
        if not hmac.compare_digest(signature, self._signature(owner_id, generation)):
            return None
        return OwnerClaim(owner_id=owner_id, generation=generation)


def _canonical_uuid(text: str) -> uuid.UUID | None:
    try:
        parsed = uuid.UUID(text)
    except ValueError:
        return None
    return parsed if str(parsed) == text else None


def _generation(text: str) -> int | None:
    if not text.isascii() or not text.isdigit() or len(text) > _GENERATION_DIGITS or text.startswith("0"):
        return None
    return int(text)
