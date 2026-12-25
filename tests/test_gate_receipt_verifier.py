from __future__ import annotations

import base64
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import oqs
from blake3 import blake3

from backend.mcp.gate_receipt_verifier import GateOneReceiptVerifier, GateReceiptReplayStore


def _signed_receipt(sign, now):
    unsigned = {
        "schema_version": "sovereignty.gate.authorization.v1",
        "hash_algorithm": "BLAKE3-512",
        "signature_algorithm": "ML-DSA-87",
        "issuer": "gateone",
        "audiences": ["sovereignty-ai-gate", "devassist420", "sovereignty-ai-studio", "git-sovereign"],
        "task_id": "task-1",
        "authorization_id": "approval-1",
        "allowed": True,
        "actor_id": "owner:device",
        "capability_id": "cap-workspace-read",
        "scopes": ["workspace_read"],
        "policy_hash": "policy-v1",
        "evidence_sequence": 12,
        "issued_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=2)).isoformat(),
    }
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    digest = blake3(canonical).hexdigest(length=64)
    return {
        **unsigned,
        "digest": digest,
        "signature_b64": base64.b64encode(sign(bytes.fromhex(digest))).decode("ascii"),
    }


class GateReceiptVerifierTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.tmp_path = Path(self._temporary.name)

    def test_gateone_receipt_is_verified_once_for_studio_audience(self):
        now = datetime.now(timezone.utc)
        with oqs.Signature("ML-DSA-87") as signer:
            public_key = signer.generate_keypair()
            receipt = _signed_receipt(signer.sign, now)
            verifier = GateOneReceiptVerifier(
                public_key_b64=base64.b64encode(public_key).decode("ascii"),
                owner_identity="owner:device",
                expected_audience="sovereignty-ai-studio",
                replay_store=GateReceiptReplayStore(self.tmp_path / "gate-replay.sqlite3"),
            )
            verified = verifier.verify(receipt, task_id="task-1", capability="workspace_read")
            self.assertIsNotNone(verified)
            self.assertEqual(verified.authorization_id, "approval-1")
            self.assertEqual(verified.digest, receipt["digest"])
            self.assertIsNone(verifier.verify(receipt, task_id="task-1", capability="workspace_read"))

    def test_gateone_receipt_rejects_wrong_task_actor_scope_and_tampering(self):
        now = datetime.now(timezone.utc)
        with oqs.Signature("ML-DSA-87") as signer:
            public_key = signer.generate_keypair()
            public_key_b64 = base64.b64encode(public_key).decode("ascii")
            receipt = _signed_receipt(signer.sign, now)
            verifier = GateOneReceiptVerifier(
                public_key_b64=public_key_b64,
                owner_identity="owner:device",
                expected_audience="sovereignty-ai-studio",
                replay_store=GateReceiptReplayStore(self.tmp_path / "replay.sqlite3"),
            )
            self.assertIsNone(verifier.verify(receipt, task_id="other-task", capability="workspace_read"))
            self.assertIsNone(verifier.verify(receipt, task_id="task-1", capability="workspace_write"))
            wrong_actor = dict(receipt, actor_id="owner:other")
            self.assertIsNone(verifier.verify(wrong_actor, task_id="task-1", capability="workspace_read"))
            tampered = dict(receipt, policy_hash="policy-admin")
            self.assertIsNone(verifier.verify(tampered, task_id="task-1", capability="workspace_read"))


if __name__ == "__main__":
    unittest.main()
