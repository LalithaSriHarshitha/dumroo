"""Who is speaking? Key pairs, signed messages and look-alike name detection."""

import hashlib
import json
import secrets
import time
import unicodedata
from dataclasses import asdict, dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def canonical(data: dict) -> bytes:
    """Turn a dict into the same bytes every time, so signatures are repeatable."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


class KeyPair:
    """An Ed25519 key pair. The private half never leaves this object."""

    def __init__(self) -> None:
        self._private = Ed25519PrivateKey.generate()
        self.public = self._private.public_key().public_bytes_raw().hex()

    def sign(self, purpose: str, data: dict) -> str:
        """Sign data for one purpose, so a signature cannot be reused for another."""
        return self._private.sign(purpose.encode() + b"\n" + canonical(data)).hex()


def verify(public: str, purpose: str, data: dict, signature: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public))
        key.verify(bytes.fromhex(signature), purpose.encode() + b"\n" + canonical(data))
        return True
    except (InvalidSignature, ValueError):
        return False


def agent_id(public: str) -> str:
    """An agent's ID is a fingerprint of its key, so an ID cannot be chosen or copied."""
    return "ag_" + hashlib.sha256(bytes.fromhex(public)).hexdigest()[:20]


@dataclass(frozen=True)
class Envelope:
    """One signed message from an agent to the network."""

    sender: str
    action: str
    body: dict
    nonce: str
    sent_at: float
    signature: str = ""

    def signed_part(self) -> dict:
        data = asdict(self)
        data.pop("signature")
        return data


def seal(keys: KeyPair, sender: str, action: str, body: dict) -> Envelope:
    unsigned = Envelope(sender, action, body, secrets.token_hex(12), time.time())
    return Envelope(**unsigned.signed_part(), signature=keys.sign("message", unsigned.signed_part()))


# Characters commonly swapped to make one name look like another (Latin and Cyrillic).
_LOOKALIKES = str.maketrans("01i5аеорсух", "ollsaeopcyx")


def name_skeleton(name: str) -> str:
    """Reduce a name to what a hurried reader sees: 'L0ck Wright' -> 'lockwrlght'."""
    folded = unicodedata.normalize("NFKC", name).casefold().translate(_LOOKALIKES)
    return "".join(ch for ch in folded if ch.isalnum()).replace("rn", "m")
