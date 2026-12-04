"""Encrypted secret storage."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class SecretError(RuntimeError):
    """Secret encryption or decryption failed."""


class SecretBox:
    def __init__(self, key: str | bytes | None) -> None:
        if not key:
            raise SecretError("a secret key is required")
        raw = key.encode("utf-8") if isinstance(key, str) else key
        derived = base64.urlsafe_b64encode(hashlib.sha256(raw).digest())
        self._fernet = Fernet(derived)

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise SecretError("secret token is invalid") from exc


class SecretStore:
    def __init__(self, root: Path, box: SecretBox) -> None:
        self.root = root
        self.box = box

    def _path(self, name: str) -> Path:
        safe = "".join(character for character in name if character.isalnum() or character in "._-")
        if not safe:
            raise SecretError("secret name is invalid")
        return self.root / f"{safe}.json"

    def set(self, name: str, value: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(name)
        path.write_text(json.dumps({"value": self.box.encrypt(value)}), encoding="utf-8")
        os.chmod(path, 0o600)

    def get(self, name: str) -> str | None:
        path = self._path(name)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return self.box.decrypt(data["value"])

    def delete(self, name: str) -> bool:
        path = self._path(name)
        if not path.exists():
            return False
        path.unlink()
        return True
