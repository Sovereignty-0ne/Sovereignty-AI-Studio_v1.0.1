from __future__ import annotations

import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

from sovereign.scar.durable import DurableSCARLedger, DurableSCARLedgerError
from sovereign.scar.ledger import EventClass, SCARActor


class HmacRoot:
    def __init__(self, key: bytes = b"unit-test-key-only") -> None:
        self.key = key

    def sign(self, payload: bytes) -> bytes:
        return hmac.new(self.key, payload, hashlib.sha256).digest()

    def verify(self, payload: bytes, signature: bytes) -> bool:
        return hmac.compare_digest(self.sign(payload), signature)


def make_ledger(path: Path, root: HmacRoot | None = None) -> DurableSCARLedger:
    return DurableSCARLedger("test-ledger", "device:test", root or HmacRoot(), path)


class DurableSCARTests(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.tmp_path = Path(self._temporary.name)

    def test_persistent_append_survives_reopen_and_verifies(self):
        path = self.tmp_path / "scar" / "events.jsonl"
        ledger = make_ledger(path)
        first = ledger.append_event(
            "ROUTE_DECISION", actor=SCARActor.DEVICE, event_class=EventClass.ROUTING,
            capability_id="route.local", metadata={"decision": "allow"},
        )
        reopened = make_ledger(path)
        second = reopened.append_event(
            "REQUEST_DENIED", actor=SCARActor.SYSTEM, event_class=EventClass.SECURITY,
        )
        self.assertEqual(first.sequence, 0)
        self.assertEqual(second.sequence, 1)
        first_record = json.loads(path.read_text().splitlines()[0])
        self.assertEqual(first_record["record_version"], 2)
        self.assertEqual(first_record["hash_algorithm"], "BLAKE3-512")
        self.assertTrue(first_record["event_hash"].startswith("blake3-512:"))
        self.assertTrue(reopened.verify_chain())
        self.assertEqual(len(reopened.events), 2)

    def test_signature_verifier_is_mandatory(self):
        class SignOnly:
            def sign(self, payload: bytes) -> bytes:
                return b"x"
        with self.assertRaisesRegex(DurableSCARLedgerError, "verify is required"):
            DurableSCARLedger("test-ledger", "device:test", SignOnly(), self.tmp_path / "events.jsonl")

    def test_tampered_payload_fails_closed(self):
        path = self.tmp_path / "events.jsonl"
        ledger = make_ledger(path)
        ledger.append_event("TEST", actor="device", event_class="system")
        row = json.loads(path.read_text().splitlines()[0])
        row["document"]["event_type"] = "FORGED"
        path.write_text(json.dumps(row) + "\n")
        with self.assertRaisesRegex(DurableSCARLedgerError, "event hash mismatch"):
            make_ledger(path)

    def test_invalid_signature_fails_closed(self):
        path = self.tmp_path / "events.jsonl"
        ledger = make_ledger(path)
        ledger.append_event("TEST", actor="device", event_class="system")
        bad_root = HmacRoot(b"different-key")
        with self.assertRaisesRegex(DurableSCARLedgerError, "invalid signature"):
            make_ledger(path, bad_root)

    def test_truncated_record_fails_closed(self):
        path = self.tmp_path / "events.jsonl"
        path.write_bytes(b'{"record_version":2,"hash_algorithm":"BLAKE3-512"}')
        with self.assertRaisesRegex(DurableSCARLedgerError, "truncated"):
            make_ledger(path)

    def test_symlink_ledger_rejected(self):
        target = self.tmp_path / "target.jsonl"
        target.write_text("")
        link = self.tmp_path / "events.jsonl"
        link.symlink_to(target)
        with self.assertRaisesRegex(DurableSCARLedgerError, "symlink"):
            make_ledger(link)

    def test_sequence_and_identity_are_bound(self):
        path = self.tmp_path / "events.jsonl"
        make_ledger(path).append_event("TEST", actor="device", event_class="system")
        with self.assertRaisesRegex(DurableSCARLedgerError, "identity mismatch"):
            DurableSCARLedger("test-ledger", "other-device", HmacRoot(), path)

    def test_provider_requires_capability(self):
        with self.assertRaisesRegex(DurableSCARLedgerError, "capability provenance"):
            make_ledger(self.tmp_path / "events.jsonl").append_event(
                "PROVIDER_CALL", actor="provider", event_class="ai_request",
            )


if __name__ == "__main__":
    unittest.main()
