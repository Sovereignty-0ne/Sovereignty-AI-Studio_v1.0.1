from pathlib import Path
from unittest.mock import patch

import pytest

import token_handler.manager as manager_module
from token_handler.manager import CredentialRotationError, TokenManager, TokenStoreError


def isolated_store(tmp_path):
    return (
        patch.object(manager_module, "_TOKEN_KEY_FILE", tmp_path / ".sg_token_key"),
        patch.object(manager_module, "_TOKEN_STORE_FILE", tmp_path / ".sg_token_store"),
    )


def test_failed_provider_verification_keeps_old_key(tmp_path):
    key_patch, store_patch = isolated_store(tmp_path)
    with key_patch, store_patch:
        manager = TokenManager()
        old_key = "sk-" + "a" * 40
        manager.set("openai", old_key)
        with pytest.raises(CredentialRotationError):
            manager.rotate("openai", "sk-" + "b" * 40, lambda provider, key: False)
        assert manager.get("openai") == old_key


def test_successful_rotation_replaces_only_after_provider_verification(tmp_path):
    key_patch, store_patch = isolated_store(tmp_path)
    with key_patch, store_patch:
        manager = TokenManager()
        old_key = "sk-" + "a" * 40
        new_key = "sk-" + "b" * 40
        manager.set("openai", old_key)
        calls = []

        def verify(provider, key):
            calls.append((provider, key))
            assert manager.get(provider) == old_key
            return True

        assert manager.rotate("openai", new_key, verify) == "gpt"
        assert calls == [("gpt", new_key)]
        assert manager.get("openai") == new_key
        assert TokenManager().get("openai") == new_key


def test_invalid_key_is_rejected_and_never_returned_in_auth_headers(tmp_path):
    key_patch, store_patch = isolated_store(tmp_path)
    with key_patch, store_patch:
        manager = TokenManager()
        with pytest.raises(ValueError):
            manager.set("openai", "not-an-openai-key")
        assert manager.get("openai") is None
        with pytest.raises(KeyError):
            manager.auth_headers("openai")


def test_provider_prefix_mismatch_is_rejected(tmp_path):
    key_patch, store_patch = isolated_store(tmp_path)
    with key_patch, store_patch:
        manager = TokenManager()
        with pytest.raises(ValueError):
            manager.set("anthropic", "sk-" + "f" * 40)


def test_missing_encryption_key_does_not_regenerate_and_orphan_store(tmp_path):
    key_patch, store_patch = isolated_store(tmp_path)
    with key_patch, store_patch:
        manager = TokenManager()
        manager.set("openai", "sk-" + "c" * 40)
        (tmp_path / ".sg_token_key").unlink()
        with pytest.raises(TokenStoreError):
            TokenManager()
        assert not (tmp_path / ".sg_token_key").exists()


def test_tampered_ciphertext_fails_closed(tmp_path):
    key_patch, store_patch = isolated_store(tmp_path)
    with key_patch, store_patch:
        manager = TokenManager()
        manager.set("openai", "sk-" + "d" * 40)
        path = Path(tmp_path / ".sg_token_store")
        raw = bytearray(path.read_bytes())
        raw[-1] ^= 0x01
        path.write_bytes(raw)
        with pytest.raises(TokenStoreError):
            TokenManager()


def test_store_and_key_are_private_and_ciphertext_contains_no_plaintext(tmp_path):
    key_patch, store_patch = isolated_store(tmp_path)
    with key_patch, store_patch:
        manager = TokenManager()
        secret = "sk-" + "e" * 40
        manager.set("openai", secret)
        store = (tmp_path / ".sg_token_store").read_bytes()
        assert secret.encode() not in store
        assert (tmp_path / ".sg_token_key").stat().st_mode & 0o077 == 0
        assert (tmp_path / ".sg_token_store").stat().st_mode & 0o077 == 0
