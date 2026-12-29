from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator, FormatChecker
from crypto_bot.market_data_backup import (
    BackupIntegrityError,
    create_backup,
    incomplete_staging_paths,
    restore_backup,
    verify_backup,
)
from crypto_bot.market_data_feed import AppendOnlyCapture


class MarketDataBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "synthetic-capture"
        self.backups = self.root / "synthetic-backup-store"
        capture = AppendOnlyCapture(self.source)
        capture.append("capture_metadata", {"venue": "BINANCE_USDM", "synthetic": True})
        capture.append("candle", {"idempotency_key": "BINANCE_USDM|BTCUSDT|15m|2026-12-01T00:00:00Z",
                                   "event": {"candle_open_utc": "2026-12-01T00:00:00Z"},
                                   "canonical_candle": {"close": 100.0}})
        capture.append("integrity_event", {"reason": "synthetic-test-record"})
        self.source_capture_bytes = (self.source / "capture.jsonl").read_bytes()
        self.source_checkpoint_bytes = (self.source / "checkpoint.json").read_bytes()

    def test_verified_backup_restores_state_and_accepts_next_append(self):
        backup = create_backup(self.source, self.backups, source_identity="synthetic-feed-01",
                               backup_id="backup-001")
        package = self.backups / "backup-001"
        self.assertEqual(self.source_capture_bytes, (package / "capture.jsonl").read_bytes())
        self.assertEqual(self.source_checkpoint_bytes, (package / "checkpoint.json").read_bytes())
        self.assertEqual(3, backup.record_count)
        self.assertEqual(backup, verify_backup(package))
        schema = Path(__file__).resolve().parents[1] / "schemas" / "athena_market_data_capture_backup.v1.schema.json"
        schema_document = json.loads(schema.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema_document)
        Draft202012Validator(schema_document, format_checker=FormatChecker()).validate(
            json.loads((package / "manifest.json").read_text(encoding="utf-8")))

        restored_path = self.root / "clean-restore" / "capture"
        restored = restore_backup(package, restored_path)
        self.assertEqual(backup.terminal_hash, restored.terminal_hash)
        self.assertEqual(3, restored.record_count)
        self.assertEqual(("BINANCE_USDM|BTCUSDT|15m|2026-12-01T00:00:00Z",), restored.idempotency_keys)
        self.assertEqual("2026-12-01T00:00:00Z", restored.last_candle_open_utc)

        continued = AppendOnlyCapture(restored_path)
        continued.append("integrity_event", {"reason": "after-restore"})
        self.assertTrue(continued.verify())
        self.assertEqual(4, continued.record_count)
        self.assertEqual("2026-12-01T00:00:00Z", continued.last_candle_open_utc)

    def test_corruption_missing_and_truncation_are_rejected(self):
        package = self.backups / "backup-corrupt"
        create_backup(self.source, self.backups, source_identity="synthetic-feed-01",
                      backup_id="backup-corrupt")
        capture = package / "capture.jsonl"
        capture.write_bytes(capture.read_bytes().replace(b"synthetic-test-record", b"tampered-test-record"))
        with self.assertRaises(BackupIntegrityError):
            verify_backup(package)
        with self.assertRaises(BackupIntegrityError):
            restore_backup(package, self.root / "must-not-restore")

        capture.write_bytes(self.source_capture_bytes[:-2])
        with self.assertRaises(BackupIntegrityError):
            verify_backup(package)

        capture.write_bytes(self.source_capture_bytes)
        checkpoint = package / "checkpoint.json"
        saved_checkpoint = checkpoint.read_bytes()
        checkpoint.unlink()
        with self.assertRaises(BackupIntegrityError):
            verify_backup(package)
        checkpoint.write_bytes(saved_checkpoint)

        capture.write_bytes(b"".join(reversed(self.source_capture_bytes.splitlines(keepends=True))))
        with self.assertRaises(BackupIntegrityError):
            verify_backup(package)

    def test_interrupted_backup_is_visible_and_never_reused_or_marked_complete(self):
        from crypto_bot import market_data_backup

        write = market_data_backup._write_file
        calls = {"n": 0}

        def interrupted(path, content):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("synthetic interrupted transfer")
            write(path, content)

        with patch("crypto_bot.market_data_backup._write_file", side_effect=interrupted):
            with self.assertRaises(OSError):
                create_backup(self.source, self.backups, source_identity="synthetic-feed-01",
                              backup_id="backup-interrupted")
        partials = incomplete_staging_paths(self.backups)
        self.assertEqual((self.backups / ".staging-backup-interrupted",), partials)
        self.assertFalse((self.backups / "backup-interrupted").exists())
        with self.assertRaises(FileExistsError):
            create_backup(self.source, self.backups, source_identity="synthetic-feed-01",
                          backup_id="backup-interrupted")

    def test_duplicate_backup_id_never_overwrites_existing_package(self):
        package = self.backups / "immutable-id"
        create_backup(self.source, self.backups, source_identity="synthetic-feed-01", backup_id="immutable-id")
        original = (package / "capture.jsonl").read_bytes()
        with self.assertRaises(FileExistsError):
            create_backup(self.source, self.backups, source_identity="synthetic-feed-01", backup_id="immutable-id")
        self.assertEqual(original, (package / "capture.jsonl").read_bytes())

    def test_source_checkpoint_mismatch_fails_before_publication(self):
        (self.source / "checkpoint.json").write_text(
            '{"last_record_hash":"' + "0" * 64 + '","record_count":3,"schema_version":1}\n',
            encoding="ascii")
        with self.assertRaises(BackupIntegrityError):
            create_backup(self.source, self.backups, source_identity="synthetic-feed-01",
                          backup_id="bad-source")
        self.assertFalse((self.backups / "bad-source").exists())


if __name__ == "__main__":
    unittest.main()
