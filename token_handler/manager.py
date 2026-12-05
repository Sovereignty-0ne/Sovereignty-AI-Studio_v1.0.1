"""Provider API-key manager with fail-closed persistence and verified rotation.

Credentials are held in memory and, when the cryptography dependency is
available, encrypted in a local file store. That file store is not an OS
Keychain or hardware-backed secret store; iOS integrations should use a
Keychain-backed adapter at the application boundary.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("token_handler.manager")
_TOKEN_KEY_FILE = Path(".sg_token_key")
_TOKEN_STORE_FILE = Path(".sg_token_store")
_AAD = b"sovereignty-token-store-v1"

try:
    from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305 as _ChaCha
    _CRYPTO_OK = True
except ImportError:  # pragma: no cover
    _ChaCha = None
    _CRYPTO_OK = False


class TokenStoreError(RuntimeError):
    """Encrypted credential storage is unavailable or failed integrity checks."""


class CredentialRotationError(RuntimeError):
    """A provider credential rotation did not complete safely."""


def _check_regular_private_file(path: Path) -> None:
    if path.is_symlink():
        raise TokenStoreError(f"refusing symlink credential path: {path.name}")
    if path.exists():
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise TokenStoreError(f"credential path is not a regular file: {path.name}")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise TokenStoreError(f"credential file permissions are too broad: {path.name}")


def _get_or_create_token_key() -> bytes:
    """Read the existing key, or create it only when no encrypted store exists."""
    _check_regular_private_file(_TOKEN_KEY_FILE)
    if _TOKEN_KEY_FILE.exists():
        try:
            key = bytes.fromhex(_TOKEN_KEY_FILE.read_text(encoding="ascii").strip())
        except (ValueError, UnicodeError) as exc:
            raise TokenStoreError("local token encryption key is malformed") from exc
        if len(key) != 32:
            raise TokenStoreError("local token encryption key must be 32 bytes")
        return key
    if _TOKEN_STORE_FILE.exists():
        raise TokenStoreError("encrypted token store exists but its key is missing; refusing key regeneration")

    _TOKEN_KEY_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = os.urandom(32)
    try:
        fd = os.open(_TOKEN_KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return _get_or_create_token_key()
    try:
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(key.hex())
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            _TOKEN_KEY_FILE.unlink()
        except OSError:
            pass
        raise
    return key


def _persist_tokens(store: dict) -> bool:
    """Atomically persist encrypted credentials; surface every write failure."""
    if not _CRYPTO_OK:
        if _TOKEN_STORE_FILE.exists():
            raise TokenStoreError("cryptography is unavailable while an encrypted token store exists")
        return False

    _TOKEN_STORE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _check_regular_private_file(_TOKEN_STORE_FILE)
    key = _get_or_create_token_key()
    nonce = os.urandom(12)
    payload = json.dumps(
        {"version": 1, "providers": store},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    encrypted = nonce + _ChaCha(key).encrypt(nonce, payload, _AAD)

    fd, temp_name = tempfile.mkstemp(
        prefix=".sg-token-store.", suffix=".tmp", dir=str(_TOKEN_STORE_FILE.parent)
    )
    temp_path = Path(temp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(encrypted)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, _TOKEN_STORE_FILE)
        dir_fd = os.open(_TOKEN_STORE_FILE.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise
    return True


def _load_persisted_tokens() -> dict:
    """Load credentials; corruption or a missing key is an explicit error."""
    _check_regular_private_file(_TOKEN_STORE_FILE)
    if not _TOKEN_STORE_FILE.exists():
        return {}
    if not _CRYPTO_OK:
        raise TokenStoreError("cryptography is unavailable while an encrypted token store exists")
    key = _get_or_create_token_key()
    raw = _TOKEN_STORE_FILE.read_bytes()
    if len(raw) < 13:
        raise TokenStoreError("encrypted token store is truncated")
    try:
        plaintext = _ChaCha(key).decrypt(raw[:12], raw[12:], _AAD)
        document = json.loads(plaintext.decode("utf-8"))
    except Exception as exc:
        raise TokenStoreError("encrypted token store authentication failed") from exc
    if not isinstance(document, dict) or document.get("version") != 1:
        raise TokenStoreError("encrypted token store schema is unsupported")
    providers = document.get("providers")
    if not isinstance(providers, dict):
        raise TokenStoreError("encrypted token store provider map is invalid")
    for provider, entry in providers.items():
        if not isinstance(provider, str) or not isinstance(entry, dict):
            raise TokenStoreError("encrypted token store contains an invalid provider entry")
        if not isinstance(entry.get("key"), str) or not entry["key"]:
            raise TokenStoreError("encrypted token store contains an invalid credential")
        if not isinstance(entry.get("added"), int):
            raise TokenStoreError("encrypted token store contains invalid metadata")
    return providers


_ALIASES: dict[str, str] = {
    "anthropic": "claude", "claude": "claude",
    "openai": "gpt", "gpt": "gpt", "gpt-4": "gpt",
    "xai": "grok", "grok": "grok", "x.ai": "grok",
    "copilot": "copilot", "github": "copilot", "ghp": "copilot",
    "gemini": "gemini", "google": "gemini",
    "cohere": "cohere", "mistral": "mistral", "perplexity": "perplexity",
}
_PREFIX_MAP: list[tuple[str, str]] = [
    ("sk-ant-", "claude"), ("sk-proj-", "gpt"), ("sk-", "gpt"),
    ("xai-", "grok"), ("ghp_", "copilot"), ("AIza", "gemini"),
]
_VALIDATORS: dict[str, re.Pattern[str]] = {
    "claude": re.compile(r"^sk-ant-[A-Za-z0-9_\\-]{20,}$"),
    "gpt": re.compile(r"^sk-[A-Za-z0-9_\\-]{20,}$"),
    "grok": re.compile(r"^xai-[A-Za-z0-9_\\-]{20,}$"),
    "copilot": re.compile(r"^(ghp_|ghu_)[A-Za-z0-9]{20,}$"),
    "gemini": re.compile(r"^AIza[A-Za-z0-9_\\-]{30,}$"),
}


def _canonical(provider: str) -> str:
    return _ALIASES.get(provider.lower().strip(), provider.lower().strip())


def _detect_provider(key: str) -> Optional[str]:
    for prefix, provider in _PREFIX_MAP:
        if key.startswith(prefix):
            return provider
    return None


def _resolve_provider(provider: str, key: str) -> str:
    canonical = _canonical(provider)
    detected = _detect_provider(key)
    if detected and detected != canonical:
        raise ValueError("credential prefix does not match the requested provider")
    return canonical


class TokenManager:
    """Provider key manager with validation and verify-before-replace rotation."""

    def __init__(self) -> None:
        self._store: dict[str, dict] = _load_persisted_tokens()
        if self._store:
            log.info("Loaded %d persisted provider credential(s)", len(self._store))

    def _commit(self, candidate: dict) -> None:
        _persist_tokens(candidate)
        self._store = candidate

    def set(self, provider: str, key: str) -> str:
        key = key.strip()
        if not key:
            raise ValueError("API key cannot be empty")
        canonical = _resolve_provider(provider, key)
        if not self.validate_key(canonical, key):
            raise ValueError(f"API key format is invalid for provider: {canonical}")
        candidate = copy.deepcopy(self._store)
        candidate[canonical] = {
            "key": key, "added": int(time.time()), "valid": True, "provider": canonical
        }
        self._commit(candidate)
        log.info("Credential set for provider=%s", canonical)
        return canonical

    def rotate(
        self, provider: str, new_key: str, verifier: Callable[[str, str], bool]
    ) -> str:
        """Verify a candidate against its provider before replacing the active key.

        The verifier must perform a real authenticated provider request and
        return the boolean True only when the provider accepts the candidate.
        The active credential remains unchanged on verification or storage error.
        """
        candidate_key = new_key.strip()
        try:
            canonical = _resolve_provider(provider, candidate_key)
        except ValueError as exc:
            raise CredentialRotationError("replacement credential provider mismatch") from exc
        if not candidate_key or not self.validate_key(canonical, candidate_key):
            raise CredentialRotationError("replacement credential format is invalid")
        if not callable(verifier):
            raise TypeError("a provider credential verifier callback is required")
        try:
            verified = verifier(canonical, candidate_key)
        except Exception as exc:
            raise CredentialRotationError(
                "provider verification failed; active credential retained"
            ) from exc
        if verified is not True:
            raise CredentialRotationError(
                "provider rejected replacement; active credential retained"
            )

        previous = self._store
        replacement = copy.deepcopy(previous)
        replacement[canonical] = {
            "key": candidate_key,
            "added": int(time.time()),
            "valid": True,
            "provider": canonical,
            "rotation_verified": True,
        }
        try:
            self._commit(replacement)
        except Exception as exc:
            self._store = previous
            raise CredentialRotationError(
                "replacement persistence failed; active credential retained"
            ) from exc
        log.info("Credential rotated for provider=%s after provider verification", canonical)
        return canonical

    def get(self, provider: str) -> Optional[str]:
        entry = self._store.get(_canonical(provider))
        return entry["key"] if entry else None

    def delete(self, provider: str) -> bool:
        canonical = _canonical(provider)
        if canonical not in self._store:
            return False
        candidate = copy.deepcopy(self._store)
        candidate.pop(canonical, None)
        self._commit(candidate)
        log.info("Credential removed for provider=%s", canonical)
        return True

    def has(self, provider: str) -> bool:
        return self.get(provider) is not None

    def providers(self) -> list[str]:
        return list(self._store.keys())

    def status(self) -> dict[str, dict]:
        return {
            provider: {"valid": bool(entry.get("valid")), "added": entry["added"]}
            for provider, entry in self._store.items()
        }

    def validate_key(self, provider: str, key: str) -> bool:
        pattern = _VALIDATORS.get(_canonical(provider))
        return True if pattern is None else bool(pattern.fullmatch(key))

    def validate(self, provider: str) -> bool:
        key = self.get(provider)
        return key is not None and self.validate_key(provider, key)

    def auth_headers(self, provider: str) -> dict[str, str]:
        key = self.get(provider)
        if not key or not self.validate(provider):
            raise KeyError(f"No valid key stored for provider: {provider}")
        canonical = _canonical(provider)
        if canonical == "claude":
            return {"x-api-key": key, "anthropic-version": "2023-06-01"}
        if canonical in {"gpt", "grok", "copilot"}:
            return {"Authorization": f"Bearer {key}"}
        if canonical == "gemini":
            return {}
        return {"Authorization": f"Bearer {key}"}

    def export_meta(self) -> dict[str, dict]:
        return self.status()

    def import_from_env(self, env: dict[str, str]) -> list[str]:
        mapping = {
            "ANTHROPIC_API_KEY": "claude", "CLAUDE_API_KEY": "claude",
            "OPENAI_API_KEY": "gpt", "XAI_API_KEY": "grok", "GROK_API_KEY": "grok",
            "GITHUB_TOKEN": "copilot", "COPILOT_API_KEY": "copilot",
            "GEMINI_API_KEY": "gemini", "COHERE_API_KEY": "cohere",
            "MISTRAL_API_KEY": "mistral", "PERPLEXITY_API_KEY": "perplexity",
        }
        loaded: list[str] = []
        for env_key, provider in mapping.items():
            value = env.get(env_key, "").strip()
            if value:
                self.set(provider, value)
                loaded.append(provider)
        return loaded
