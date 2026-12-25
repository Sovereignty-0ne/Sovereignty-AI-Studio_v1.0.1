from __future__ import annotations

import base64
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import oqs
from gateone_attestation_issuer import issue_attestation_token

ROOT = Path(__file__).resolve().parents[1]
VERIFIER_PATH = ROOT / "gateone_pqc_verifier.py"


def _load_verifier(tmp_path: Path, public_key: bytes):
    environment = {
        "GATEONE_VERIFIER_TOKEN": "unit-test-bearer",
        "GATEONE_PQC_PUBLIC_KEY_B64": base64.b64encode(public_key).decode("ascii"),
        "GATEONE_AUDIT_LOG": str(tmp_path / "audit.jsonl"),
    }
    name = "gateone_pqc_verifier_test_instance"
    with patch.dict(os.environ, environment):
        spec = importlib.util.spec_from_file_location(name, VERIFIER_PATH)
        if spec is None or spec.loader is None:
            raise RuntimeError("could not load GateOne verifier")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


class GateOnePQCVerifierTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.tmp_path = Path(self._temporary.name)

    def test_device_attestation_v2_uses_blake3_mldsa_and_tpm_quote_binding(self):
        with oqs.Signature("ML-DSA-87") as signer:
            public_key = signer.generate_keypair()
            verifier = _load_verifier(self.tmp_path, public_key)
            token = issue_attestation_token(
                "device-1",
                tpm_quote={"quote": "signed-tpm-quote"},
                signer=signer.sign,
                now=datetime.now(timezone.utc),
                nonce="a" * 64,
            )
            valid = verifier.verify_attestation_token(
                token,
                public_key=public_key,
                tpm_verifier=lambda quote, nonce: quote == {"quote": "signed-tpm-quote"} and nonce == "a" * 64,
            )
            self.assertIs(valid["valid"], True)
            self.assertEqual(valid["algorithm"], "BLAKE3-512 + ML-DSA-87 + TPM 2.0")
            self.assertEqual(len(valid["digest"]), 128)

            data = json.loads(token)
            data["tpm_quote"] = {"quote": "substituted-quote"}
            tampered = verifier.verify_attestation_token(
                json.dumps(data),
                public_key=public_key,
                tpm_verifier=lambda quote, nonce: True,
            )
            self.assertIs(tampered["valid"], False)
            self.assertEqual(tampered["reason"], "digest_mismatch")

            with oqs.Signature("ML-DSA-87") as wrong_key:
                wrong_public_key = wrong_key.generate_keypair()
                wrong = verifier.verify_attestation_token(
                    token,
                    public_key=wrong_public_key,
                    tpm_verifier=lambda quote, nonce: True,
                )
                self.assertIs(wrong["valid"], False)
                self.assertEqual(wrong["reason"], "signature_invalid")

    def test_device_attestation_verifier_does_not_generate_or_hold_private_keys(self):
        with oqs.Signature("ML-DSA-87") as signer:
            public_key = signer.generate_keypair()
            verifier = _load_verifier(self.tmp_path, public_key)
            self.assertFalse(hasattr(verifier, "signer"))
            self.assertFalse(hasattr(verifier, "secret"))
            self.assertFalse(hasattr(verifier, "generate_attestation_token"))


if __name__ == "__main__":
    unittest.main()
