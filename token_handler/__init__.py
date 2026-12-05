"""Sovereignty AI Studio token handlers.

TokenManager provides provider aliasing, key-format checks, encrypted local
store support where the cryptography dependency is present, and verified
provider-key rotation. The encrypted file store is not an OS Keychain.
SessionTokenManager provides process-local session tokens and rotation.
"""
from .manager import (
    CredentialRotationError,
    TokenManager,
    TokenStoreError,
)
from .session import SessionTokenManager

__all__ = [
    "CredentialRotationError",
    "TokenManager",
    "TokenStoreError",
    "SessionTokenManager",
]
