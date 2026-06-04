from __future__ import annotations

import base64
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


class Signer:

    def __init__(self, private_key: Ed25519PrivateKey) -> None:
        self._private_key = private_key
        self._public_key: Ed25519PublicKey = private_key.public_key()

    @classmethod
    def generate(cls) -> "Signer":
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_private_key_file(cls, path: Path) -> "Signer":
        pem_data = Path(path).read_bytes()
        private_key = serialization.load_pem_private_key(pem_data, password=None)
        if not isinstance(private_key, Ed25519PrivateKey):
            raise TypeError("Not an Ed25519 private key")
        return cls(private_key)

    def save_private_key(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(
            self._private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )

    def save_public_key(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(
            self._public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )

    def public_key_pem(self) -> bytes:
        return self._public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )

    def private_key_pem(self) -> bytes:
        return self._private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )

    def sign(self, chain_hash: str) -> str:
        raw_bytes: bytes = self._private_key.sign(chain_hash.encode("utf-8"))
        return base64.urlsafe_b64encode(raw_bytes).rstrip(b"=").decode("ascii")

    def verify(self, chain_hash: str, signature: str) -> bool:
        return _do_verify(self._public_key, chain_hash, signature)

    @property
    def public_key(self) -> Ed25519PublicKey:
        return self._public_key


def verify_with_public_key(
    public_key: Ed25519PublicKey,
    chain_hash: str,
    signature: str,
) -> bool:
    return _do_verify(public_key, chain_hash, signature)


def load_public_key_pem(pem_data: bytes) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(pem_data)
    if not isinstance(key, Ed25519PublicKey):
        raise TypeError("Not an Ed25519 public key")
    return key


def _do_verify(
    public_key: Ed25519PublicKey,
    chain_hash: str,
    signature: str,
) -> bool:
    try:
        padded = signature + "=="
        raw_sig = base64.urlsafe_b64decode(padded)
        public_key.verify(raw_sig, chain_hash.encode("utf-8"))
        return True
    except Exception:
        return False