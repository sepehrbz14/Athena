from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from crypto_bot import data_custody as custody
from crypto_bot import custody_access


def _process_read_once(arguments):
    root, audit, trust_key, policy, repo, grant, dataset_id = arguments
    broker = custody.CustodyBroker(
        track_b_root=root, audit_log=audit, trust_keys={"track_b_reader_test": trust_key},
        policy=policy, repo_root=repo,
    )
    try:
        broker.open_dataset(track="track_b", dataset_id=dataset_id, authorization=grant,
                            period_role="validation")
        return "granted"
    except custody.CustodyError as exc:
        return exc.code


class DataCustodyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve(strict=True)
        self.package_counter = 0
        self.track_a = self.base / "track-a"
        self.track_b = self.base / "track-b"
        self.audit_dir = self.base / "audit"
        self.track_a.mkdir()
        self.track_b.mkdir()
        self.audit_dir.mkdir()
        self.audit = self.audit_dir / "custody.jsonl"
        self.private = Ed25519PrivateKey.generate()
        self.admitter_private = Ed25519PrivateKey.generate()
        self.track_a_private = Ed25519PrivateKey.generate()
        public = self.private.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw,
        )
        track_a_public = self.track_a_private.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw,
        )
        admitter_public = self.admitter_private.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw,
        )
        self.trust = {
            "track_b_reader_test": custody.TrustKey(public, frozenset({"track_b"}), frozenset({custody.TRACK_B_WORKFLOW}), frozenset({"track-b-research"})),
            "track_b_admitter_test": custody.TrustKey(admitter_public, frozenset({"track_b"}), frozenset({custody.TRACK_B_WORKFLOW}), frozenset({"track-b-custodian"})),
            "track_a_test": custody.TrustKey(track_a_public, frozenset({"track_a"}), frozenset({custody.TRACK_A_WORKFLOW}), frozenset({"track-a-evaluation"})),
        }
        self.policy = custody.CustodyPolicy(
            "synthetic-policy-v1", "synthetic-track-a", "synthetic-track-b",
            (
                custody.ProtectedPeriod(self._dt("2020-01-01T00:00:00Z"), self._dt("2026-09-01T00:00:00Z"),
                                        "previously examined development and targets", "temporal_same_instrument"),
                custody.ProtectedPeriod(self._dt("2026-09-01T00:00:00Z"), self._dt("2027-09-01T00:00:00Z"),
                                        "reserved Track A interval", "all_track_b"),
            ),
        )
        self.broker = self._broker()

    def tearDown(self):
        self.temp.cleanup()

    def _broker(self):
        return custody.CustodyBroker(
            track_a_root=self.track_a, track_b_root=self.track_b, audit_log=self.audit,
            trust_keys=self.trust, policy=self.policy, repo_root=Path(__file__).resolve().parents[1],
        )

    @staticmethod
    def _dt(value):
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    @staticmethod
    def _instrument(venue="Binance", market="USD-M perpetual", symbol="BTCUSDT"):
        return {
            "venue": venue, "market_type": market, "symbol": symbol,
            "contract_type": "linear_perpetual", "base_asset": "BTC", "quote_asset": "USDT",
            "settlement_asset": "USDT", "quantity_unit": "BTC",
            "spec_source_url": "https://example.test/instrument", "spec_snapshot_sha256": "a" * 64,
            "spec_effective_start_utc": None, "spec_effective_end_exclusive_utc": None,
        }

    def _package(self, *, track="track_b", start="2027-09-01T00:00:00Z", rows=None,
                 venue="Binance", manifest_mutator=None, admission_id=None):
        dataset_id = "synthetic-btc-15m" if track == "track_b" else "synthetic-track-a"
        start_dt = self._dt(start)
        if rows is None:
            rows = [
                f"{start},100,101,99,100,10",
                f"{(start_dt + timedelta(minutes=15)).isoformat().replace('+00:00', 'Z')},100,102,100,101,12",
            ]
        end = (start_dt + timedelta(minutes=15 * len(rows))).isoformat().replace("+00:00", "Z")
        raw = b"synthetic publisher archive bytes\n"
        raw_hash = hashlib.sha256(raw).hexdigest()
        normalized = ("timestamp,open,high,low,close,volume\n" + "\n".join(rows) + "\n").encode()
        sidecar = f"{raw_hash}  archive.zip\n".encode("ascii")
        admission_id = admission_id or ("admit-synthetic-0001" if track == "track_b" else "admit-tracka-0001")
        members = {
            "raw/archive.zip": ("raw", raw),
            "raw/archive.zip.CHECKSUM": ("publisher_checksum", sidecar),
            "normalized/candles_15m.csv": ("normalized", normalized),
        }
        manifest = {
            "schema_version": "athena.independent_dataset_manifest.v1",
            "dataset_id": dataset_id,
            "data_track": track,
            "classification": "track_b_candidate" if track == "track_b" else "track_a_reserved",
            "independence_type": "temporal_same_instrument",
            "purpose": "synthetic custody access-control test fixture",
            "source": {
                "publisher": venue,
                "source_urls": ["https://example.test/archive.zip"],
                "retrieved_at_utc": "2027-09-02T00:00:00Z",
                "request_or_archive_id": "fixture-1",
                "response_headers_sha256": None,
                "publisher_authentication": "verified_publisher_sha256",
                "publisher_checksum_url": "https://example.test/archive.zip.CHECKSUM",
                "publisher_checksum": raw_hash,
                "terms_url": "https://example.test/terms",
                "terms_version_or_review_date": "synthetic fixture terms",
            },
            "instrument": self._instrument(venue=venue),
            "data": {
                "kind": "trade_klines", "interval": "15m", "raw_timestamp_unit": "unix_ms",
                "normalized_timestamp_unit": "iso8601_utc",
                "timestamp_semantics": "UTC candle-open time; final value available after candle close",
                "availability_rule": "available at candle close; only completed bars are eligible",
                "availability_evidence": "publisher_documented", "schema_version": "synthetic-candle-csv-v1",
            },
            "capture": {"collector_commit": "1" * 40, "collector_identity": "synthetic-test", "capture_method": "fixture", "request_parameter_digest": None},
            "coverage": {
                "start_inclusive_utc": start, "end_exclusive_utc": end,
                "first_observed_utc": start,
                "last_observed_utc": (start_dt + timedelta(minutes=15 * (len(rows) - 1))).isoformat().replace("+00:00", "Z"),
                "row_count": len(rows), "gaps": [],
            },
            "integrity": {"files": [
                {"relative_path": name, "role": role, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "derived_from_sha256": None}
                for name, (role, content) in members.items()
            ]},
            "transformations": [{"name": "fixture-normalization", "version": "1", "code_commit": "2" * 40,
                                  "description": "synthetic deterministic fixture construction", "configuration_sha256": None}],
            "quality": {"duplicate_rows": 0, "out_of_order_rows": 0, "invalid_rows": 0, "missing_intervals": 0,
                        "continuity_status": "continuous", "exclusions": []},
            "custody": {"root_id": "synthetic-track-b" if track == "track_b" else "synthetic-track-a",
                        "immutable_raw": True, "immutable_normalized": True, "access_group": "synthetic",
                        "audit_log_uri": "external://synthetic/audit", "backup_manifest_sha256": None,
                        "last_restore_check_utc": None},
            "authorization": {"authorization_id": admission_id, "approved_purpose": "synthetic custody access-control test fixture",
                              "approved_by": "synthetic-approver", "approved_at_utc": "2027-09-01T00:00:00Z"},
        }
        if manifest_mutator:
            manifest_mutator(manifest)
        self.package_counter += 1
        package_root = self.base / ("incoming-" + track + f"-{self.package_counter}" )
        package_root.mkdir()
        for name, (_, content) in members.items():
            path = package_root / Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        manifest_bytes = custody.canonical_json(manifest)
        (package_root / "manifest.json").write_bytes(manifest_bytes)
        return package_root, manifest, manifest_bytes

    def _grant(self, manifest, manifest_bytes, *, track="track_b", operation="admit", authorization_id=None,
               period_role="admission", workflow=None, instrument=None, coverage=None, classification=None,
               independence=None, evaluation_id=None, private=None, key_id=None):
        start = manifest["coverage"]["start_inclusive_utc"]
        end = manifest["coverage"]["end_exclusive_utc"]
        authorization_id = authorization_id or manifest["authorization"]["authorization_id"]
        payload = {
            "schema_version": "athena.data-custody-authorization.v1", "authorization_id": authorization_id,
            "principal": ("track-a-evaluation" if track == "track_a" else
                          ("track-b-custodian" if operation == "admit" else "track-b-research")),
            "track": track, "workflow_id": workflow or (custody.TRACK_A_WORKFLOW if track == "track_a" else custody.TRACK_B_WORKFLOW),
            "operation": operation, "dataset_id": manifest["dataset_id"],
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "purpose": manifest["purpose"], "classification": classification or manifest["classification"],
            "independence_type": independence or manifest["independence_type"],
            "instrument": instrument or self._instrument(venue=manifest["instrument"]["venue"]),
            "coverage_start_utc": coverage[0] if coverage else start,
            "coverage_end_exclusive_utc": coverage[1] if coverage else end,
            "issued_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "expires_at_utc": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
            "evaluation_id": evaluation_id, "period_role": period_role,
        }
        private = private or (self.track_a_private if track == "track_a" else
                              (self.admitter_private if operation == "admit" else self.private))
        key_id = key_id or ("track_a_test" if track == "track_a" else
                            ("track_b_admitter_test" if operation == "admit" else "track_b_reader_test"))
        sig = private.sign(custody.canonical_json(payload))
        return {
            "schema_version": "athena.data-custody-signed-authorization.v1", "payload": payload,
            "signature": {"algorithm": "Ed25519", "key_id": key_id,
                          "value_base64": base64.b64encode(sig).decode("ascii")},
        }

    def _admit(self, package_root, manifest, manifest_bytes, *, authorization_id=None):
        grant = self._grant(manifest, manifest_bytes, authorization_id=authorization_id)
        return self.broker.admit_track_b(package_root / "manifest.json", grant)

    def _admit_valid(self):
        package, manifest, raw_manifest = self._package()
        final = self._admit(package, manifest, raw_manifest)
        return final, manifest, raw_manifest

    def test_legitimate_track_b_dataset_admission_and_one_use_read(self):
        final, manifest, manifest_bytes = self._admit_valid()
        read_grant = self._grant(manifest, manifest_bytes, operation="read", authorization_id="read-synthetic-0001",
                                 period_role="validation", evaluation_id="evaluation-synthetic-1")
        handle = self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                          authorization=read_grant, period_role="validation")
        self.assertEqual(handle.read_bytes("normalized/candles_15m.csv").count(b"\n"), 3)
        self.assertTrue(final.is_dir())
        with self.assertRaisesRegex(custody.CustodyError, "already been consumed"):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=read_grant, period_role="validation")

    def test_unrecorded_materialization_cannot_be_opened(self):
        package, manifest, manifest_bytes = self._package()
        digest = hashlib.sha256(manifest_bytes).hexdigest()
        target = self.track_b / manifest["dataset_id"] / digest
        target.mkdir(parents=True)
        (target / "manifest.json").write_bytes(manifest_bytes)
        for record in manifest["integrity"]["files"]:
            path = target / record["relative_path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((package / record["relative_path"]).read_bytes())
        grant = self._grant(manifest, manifest_bytes, operation="read", authorization_id="read-unrecorded-0001",
                            period_role="validation", evaluation_id="evaluation-unrecorded")
        with self.assertRaisesRegex(custody.CustodyError, "no successful admission audit"):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=grant, period_role="validation")

    def test_track_a_synthetic_data_requires_exact_frozen_evaluation_workflow(self):
        package, manifest, manifest_bytes = self._package(track="track_a")
        digest = hashlib.sha256(manifest_bytes).hexdigest()
        target = self.track_a / manifest["dataset_id"] / digest
        target.mkdir(parents=True)
        for relative, content in (("manifest.json", manifest_bytes),):
            (target / relative).write_bytes(content)
        for row in manifest["integrity"]["files"]:
            dest = target / row["relative_path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((package / row["relative_path"]).read_bytes())
        grant = self._grant(manifest, manifest_bytes, track="track_a", operation="read",
                            authorization_id="track-a-read-synthetic-1", period_role="track_a_frozen_evaluation")
        handle = self.broker.open_dataset(track="track_a", dataset_id=manifest["dataset_id"],
                                          authorization=grant, period_role="track_a_frozen_evaluation")
        self.assertIn(b"timestamp,open", handle.read_bytes("normalized/candles_15m.csv"))
        wrong_workflow = self._grant(manifest, manifest_bytes, track="track_a", operation="read",
                                     authorization_id="track-a-wrong-workflow-1", period_role="track_a_frozen_evaluation",
                                     workflow=custody.TRACK_B_WORKFLOW)
        with self.assertRaisesRegex(custody.CustodyError, "not trusted"):
            self.broker.open_dataset(track="track_a", dataset_id=manifest["dataset_id"],
                                     authorization=wrong_workflow, period_role="track_a_frozen_evaluation")

    def test_admission_authorization_requires_admission_period_role(self):
        package, manifest, raw_manifest = self._package()
        wrong_role = self._grant(manifest, raw_manifest, period_role="validation")
        with self.assertRaisesRegex(custody.CustodyError, "period role"):
            self.broker.admit_track_b(package / "manifest.json", wrong_role)

    def test_cross_track_access_rejected_before_track_a_path_materialization(self):
        a = self.base / "incoming-track_a-sentinel"
        a.mkdir()
        package, manifest, raw_manifest = self._package(track="track_a")
        grant = self._grant(manifest, raw_manifest, track="track_a", operation="read",
                            authorization_id="track-a-cross-0001", period_role="track_a_frozen_evaluation")
        with self.assertRaises(custody.CustodyError):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=grant, period_role="track_a_frozen_evaluation")
        self.assertFalse((self.track_a / manifest["dataset_id"]).exists())

    def test_track_b_cannot_stage_from_track_a_root(self):
        sentinel = self.track_a / "sentinel"
        sentinel.mkdir()
        (sentinel / "manifest.json").write_text("{}", encoding="utf-8")
        package, manifest, raw_manifest = self._package()
        grant = self._grant(manifest, raw_manifest)
        with self.assertRaisesRegex(custody.CustodyError, "cannot stage or copy"):
            self.broker.admit_track_b(sentinel / "manifest.json", grant)
        alias = self.base / "track-a-alias"
        os.symlink(self.track_a, alias, target_is_directory=True)
        with self.assertRaisesRegex(custody.CustodyError, "cannot stage or copy"):
            self.broker.admit_track_b(alias / "sentinel/manifest.json", grant)

    def test_missing_modified_manifest_and_file_hash_mismatch_fail_closed(self):
        package, manifest, raw_manifest = self._package()
        grant = self._grant(manifest, raw_manifest)
        (package / "manifest.json").write_bytes(raw_manifest + b" ")
        with self.assertRaisesRegex(custody.CustodyError, "manifest bytes differ"):
            self.broker.admit_track_b(package / "manifest.json", grant)

        package, manifest, raw_manifest = self._package()
        (package / "manifest.json").unlink()
        grant = self._grant(manifest, raw_manifest)
        with self.assertRaisesRegex(custody.CustodyError, "does not exist"):
            self.broker.admit_track_b(package / "manifest.json", grant)

        package, manifest, raw_manifest = self._package()
        (package / "raw/archive.zip").write_bytes(b"tampered archive")
        grant = self._grant(manifest, raw_manifest)
        with self.assertRaisesRegex(custody.CustodyError, "differs from manifest"):
            self.broker.admit_track_b(package / "manifest.json", grant)

    def test_wrong_venue_or_instrument_declaration_is_rejected(self):
        package, manifest, raw_manifest = self._package(venue="Bybit")
        grant = self._grant(manifest, raw_manifest, instrument=self._instrument(venue="Binance"))
        with self.assertRaisesRegex(custody.CustodyError, "authorized instrument differs"):
            self.broker.admit_track_b(package / "manifest.json", grant)

    def test_ambiguous_timestamp_duplicate_and_gap_are_rejected(self):
        ordered = [
            "2027-09-01T00:00:00Z,100,101,99,100,1",
            "2027-09-01T00:15:00Z,100,101,99,100,1",
            "2027-09-01T00:30:00Z,100,101,99,100,1",
            "2027-09-01T00:15:00Z,100,101,99,100,1",
        ]
        cases = [
            (["2027-09-01T00:00:00,100,101,99,100,1", "2027-09-01T00:15:00Z,100,101,99,100,1"], "explicitly use UTC"),
            (["2027-09-01T00:00:00Z,100,101,99,100,1", "2027-09-01T00:00:00Z,100,101,99,100,1"], "duplicate candle"),
            (["2027-09-01T00:00:00Z,100,101,99,100,1", "2027-09-01T00:30:00Z,100,101,99,100,1"], "discontinuous"),
            (ordered, "not ascending"),
            (["2027-09-01T00:00:00Z,100,99,99,100,1", "2027-09-01T00:15:00Z,100,101,99,100,1"], "high/low do not contain"),
        ]
        for index, (rows, message) in enumerate(cases):
            with self.subTest(case=index):
                package, manifest, raw_manifest = self._package(rows=rows, admission_id=f"admit-bad-time-{index:04d}")
                grant = self._grant(manifest, raw_manifest)
                with self.assertRaisesRegex(custody.CustodyError, message):
                    self.broker.admit_track_b(package / "manifest.json", grant)

    def test_protected_period_and_reused_evaluation_period_fail_closed(self):
        package, manifest, raw_manifest = self._package(start="2026-08-31T23:30:00Z")
        grant = self._grant(manifest, raw_manifest, authorization_id="auth-protected-period-01")
        with self.assertRaisesRegex(custody.CustodyError, "protected research period"):
            self.broker.admit_track_b(package / "manifest.json", grant)

        final, manifest, raw_manifest = self._admit_valid()
        first = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-validation-0001",
                            period_role="validation", evaluation_id="evaluation-one")
        self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                 authorization=first, period_role="validation")
        second = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-development-0001",
                             period_role="development")
        with self.assertRaisesRegex(custody.CustodyError, "one-shot"):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=second, period_role="development")
        duplicate_evaluation = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-validation-2-0001",
                                           period_role="validation", evaluation_id="evaluation-two")
        with self.assertRaisesRegex(custody.CustodyError, "one-shot"):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=duplicate_evaluation, period_role="validation")

    def test_development_access_seals_interval_against_validation_and_final_test(self):
        for role in ("validation", "final_test"):
            with self.subTest(role=role):
                package, manifest, raw_manifest = self._package(admission_id=f"admit-dev-first-{role}")
                self._admit(package, manifest, raw_manifest)
                development = self._grant(manifest, raw_manifest, operation="read",
                                          authorization_id=f"dev-first-{role}-0001", period_role="development")
                self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                         authorization=development, period_role="development")
                held_out = self._grant(manifest, raw_manifest, operation="read",
                                       authorization_id=f"held-out-{role}-0001", period_role=role,
                                       evaluation_id=f"eval-{role}")
                with self.assertRaisesRegex(custody.CustodyError, "development period"):
                    self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                             authorization=held_out, period_role=role)

    def test_validation_is_one_shot_even_for_same_evaluation_id(self):
        _, manifest, raw_manifest = self._admit_valid()
        first = self._grant(manifest, raw_manifest, operation="read", authorization_id="validation-one-0001",
                            period_role="validation", evaluation_id="same-evaluation")
        self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                 authorization=first, period_role="validation")
        for eval_id, auth_id in (("same-evaluation", "validation-same-eval-02"),
                                 ("different-evaluation", "validation-other-eval-03")):
            repeated = self._grant(manifest, raw_manifest, operation="read", authorization_id=auth_id,
                                   period_role="validation", evaluation_id=eval_id)
            with self.assertRaisesRegex(custody.CustodyError, "one-shot"):
                self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                         authorization=repeated, period_role="validation")

    def test_nonoverlapping_development_and_validation_periods_are_allowed(self):
        _, manifest_a, bytes_a = self._admit_valid()
        development = self._grant(manifest_a, bytes_a, operation="read", authorization_id="nonoverlap-dev-01",
                                  period_role="development")
        self.broker.open_dataset(track="track_b", dataset_id=manifest_a["dataset_id"],
                                 authorization=development, period_role="development")
        package, manifest_b, bytes_b = self._package(start="2027-09-01T00:30:00Z",
                                                     admission_id="admit-nonoverlap-0002")
        self._admit(package, manifest_b, bytes_b)
        validation = self._grant(manifest_b, bytes_b, operation="read", authorization_id="nonoverlap-val-01",
                                 period_role="validation", evaluation_id="nonoverlap-eval")
        self.broker.open_dataset(track="track_b", dataset_id=manifest_b["dataset_id"],
                                 authorization=validation, period_role="validation")

    def test_track_b_read_rejects_admission_role(self):
        _, manifest, raw_manifest = self._admit_valid()
        admission_role_read = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-admission-role-01",
                                          period_role="admission")
        with self.assertRaises(custody.CustodyError):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=admission_role_read, period_role="admission")

    def test_track_a_rejects_role_and_operation_mismatch(self):
        package, manifest, raw_manifest = self._package(track="track_a")
        digest = hashlib.sha256(raw_manifest).hexdigest()
        target = self.track_a / manifest["dataset_id"] / digest
        target.mkdir(parents=True)
        (target / "manifest.json").write_bytes(raw_manifest)
        for operation, role, access_role in (("read", "development", "development"),
                                             ("admit", "track_a_frozen_evaluation", "track_a_frozen_evaluation")):
            grant = self._grant(manifest, raw_manifest, track="track_a", operation=operation,
                                authorization_id=f"track-a-mismatch-{operation}-01", period_role=role)
            with self.assertRaises(custody.CustodyError):
                self.broker.open_dataset(track="track_a", dataset_id=manifest["dataset_id"],
                                         authorization=grant, period_role=access_role)

    def test_guarded_access_adapters_have_no_broker_or_readiness_fallback(self):
        with self.assertRaisesRegex(custody.CustodyError, "configured custody broker"):
            custody_access.open_track_b_research_dataset(broker=None, dataset_id="synthetic",  # type: ignore[arg-type]
                                                          authorization={}, period_role="development")
        with self.assertRaisesRegex(custody.CustodyError, "readiness gate"):
            custody_access.open_track_a_frozen_dataset(broker=self.broker, dataset_id="synthetic",
                                                       authorization={}, readiness_gate=lambda: False)

    def test_interrupted_authorization_consumption_fails_closed(self):
        _, manifest, raw_manifest = self._admit_valid()
        grant = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-interrupted-consume-01",
                            period_role="validation", evaluation_id="interrupted-consumption")
        original_append = self.broker._append_locked

        def fail_on_consumed(events, **kwargs):
            if kwargs["event_type"] == "authorization_consumed":
                raise OSError("synthetic interruption during consumption record")
            return original_append(events, **kwargs)

        with patch.object(self.broker, "_append_locked", side_effect=fail_on_consumed):
            with self.assertRaises(custody.CustodyError):
                self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                         authorization=grant, period_role="validation")
        self.assertTrue(any(event["event_type"] == "dataset_access_started" for event in self.broker.verify_audit()))
        with self.assertRaisesRegex(custody.CustodyError, "already been consumed"):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=grant, period_role="validation")

    def test_path_traversal_and_admitted_file_mutation_are_detected(self):
        final, manifest, raw_manifest = self._admit_valid()
        read_grant = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-path-test-0001",
                                 period_role="validation", evaluation_id="evaluation-path")
        handle = self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                          authorization=read_grant, period_role="validation")
        with self.assertRaisesRegex(custody.CustodyError, "escapes the dataset"):
            handle.read_bytes("../outside.csv")
        data_path = final / "normalized/candles_15m.csv"
        data_path.chmod(0o600)
        data_path.write_bytes(b"silently altered")
        with self.assertRaisesRegex(custody.CustodyError, "no longer matches"):
            handle.read_bytes("normalized/candles_15m.csv")

    def test_symlink_member_and_symlink_root_are_rejected(self):
        package, manifest, raw_manifest = self._package()
        target = self.base / "outside.csv"
        target.write_text("secret", encoding="utf-8")
        symlink = package / "normalized/candles_15m.csv"
        symlink.unlink()
        try:
            os.symlink(target, symlink)
        except OSError as exc:
            self.fail(f"test environment cannot create required synthetic symlink fixture: {exc}")
        grant = self._grant(manifest, raw_manifest, authorization_id="auth-symlink-member-01")
        with self.assertRaises(custody.CustodyError):
            self.broker.admit_track_b(package / "manifest.json", grant)
        with self.assertRaises(custody.CustodyError):
            custody.CustodyBroker(track_b_root=symlink, audit_log=self.audit, trust_keys=self.trust,
                                  policy=self.policy, repo_root=Path(__file__).resolve().parents[1])

    def test_interrupted_publication_leaves_no_visible_partial_dataset(self):
        package, manifest, raw_manifest = self._package()
        grant = self._grant(manifest, raw_manifest)
        original = custody._verify_package
        calls = {"n": 0}

        def fail_on_staging(root, manifest_bytes, parsed):
            calls["n"] += 1
            if calls["n"] == 2:
                raise custody.CustodyError("SYNTHETIC_INTERRUPTION", "interrupted before atomic publish")
            return original(root, manifest_bytes, parsed)

        with patch.object(custody, "_verify_package", side_effect=fail_on_staging):
            with self.assertRaisesRegex(custody.CustodyError, "interrupted before"):
                self.broker.admit_track_b(package / "manifest.json", grant)
        self.assertFalse((self.track_b / manifest["dataset_id"] / hashlib.sha256(raw_manifest).hexdigest()).exists())
        self.assertFalse(any(path.name.startswith(".txn-") for path in self.track_b.iterdir()))

    def test_concurrent_reuse_has_exactly_one_success_and_audit_chain_verifies(self):
        final, manifest, raw_manifest = self._admit_valid()
        grant = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-race-00000001",
                            period_role="validation", evaluation_id="evaluation-race")

        def attempt(_):
            try:
                return self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                                authorization=grant, period_role="validation")
            except custody.CustodyError:
                return None

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(8)))
        self.assertEqual(sum(value is not None for value in results), 1)
        events = self.broker.verify_audit()
        self.assertTrue(any(event["event_type"] == "authorization_consumed" for event in events))
        self.assertTrue(any(event["event_type"] == "dataset_access_rejected" for event in events))
        self.assertTrue(all(event["principal"] in {"track-b-research", "track-b-custodian"}
                            for event in events if event["principal"]))
        self.audit.write_bytes(self.audit.read_bytes().replace(b"dataset_admitted", b"dataset_admittex", 1))
        with self.assertRaisesRegex(custody.CustodyError, "hash chain"):
            self.broker.verify_audit()
        unused = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-after-audit-tamper-1",
                             period_role="validation", evaluation_id="evaluation-after-tamper")
        with self.assertRaisesRegex(custody.CustodyError, "hash chain"):
            self.broker.open_dataset(track="track_b", dataset_id=manifest["dataset_id"],
                                     authorization=unused, period_role="validation")

    def test_cross_process_authorization_consumption_is_atomic(self):
        _, manifest, raw_manifest = self._admit_valid()
        grant = self._grant(manifest, raw_manifest, operation="read", authorization_id="read-process-race-01",
                            period_role="validation", evaluation_id="evaluation-process-race")
        args = (str(self.track_b), str(self.audit), self.trust["track_b_reader_test"], self.policy,
                str(Path(__file__).resolve().parents[1]), grant, manifest["dataset_id"])
        with ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn")) as pool:
            results = list(pool.map(_process_read_once, (args, args)))
        self.assertEqual(results.count("granted"), 1)
        self.assertEqual(results.count("AUTHORIZATION_REUSED"), 1)

    def test_publisher_sidecar_and_external_trust_store_are_hash_pinned(self):
        package, manifest, raw_manifest = self._package()
        sidecar = package / "raw/archive.zip.CHECKSUM"
        altered_sidecar = ("0" * 64 + "  archive.zip\n").encode("ascii")
        sidecar.write_bytes(altered_sidecar)
        sidecar_record = next(row for row in manifest["integrity"]["files"] if row["role"] == "publisher_checksum")
        sidecar_record["bytes"] = len(altered_sidecar)
        sidecar_record["sha256"] = hashlib.sha256(altered_sidecar).hexdigest()
        raw_manifest = custody.canonical_json(manifest)
        (package / "manifest.json").write_bytes(raw_manifest)
        grant = self._grant(manifest, raw_manifest)
        with self.assertRaisesRegex(custody.CustodyError, "sidecar does not authenticate"):
            self.broker.admit_track_b(package / "manifest.json", grant)

        public = self.private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        trust_document = {
            "schema_version": "athena.data-custody-trust-store.v1", "trust_store_id": "synthetic-trust-v1",
            "keys": {"synthetic-key": {
                "public_key_base64": base64.b64encode(public).decode("ascii"),
                "tracks": ["track_b"], "workflows": [custody.TRACK_B_WORKFLOW], "principals": ["track-b-research"],
            }},
        }
        trust_path = self.audit_dir / "trust-store.json"
        trust_bytes = custody.canonical_json(trust_document)
        trust_path.write_bytes(trust_bytes)
        loaded = custody.load_trust_store(trust_path, expected_sha256=hashlib.sha256(trust_bytes).hexdigest(),
                                          repo_root=Path(__file__).resolve().parents[1],
                                          custody_roots=(self.track_a, self.track_b))
        self.assertIn("synthetic-key", loaded)
        with self.assertRaisesRegex(custody.CustodyError, "externally pinned"):
            custody.load_trust_store(trust_path, expected_sha256="0" * 64,
                                     repo_root=Path(__file__).resolve().parents[1])

    def test_external_policy_is_schema_checked_and_hash_pinned(self):
        source = Path(__file__).resolve().parents[1] / "reports" / "athena_data_custody_policy.template.json"
        value = json.loads(source.read_text(encoding="utf-8"))
        value["policy_id"] = "synthetic-policy-file-v1"
        value["track_a_root_id"] = "synthetic-track-a"
        value["track_b_root_id"] = "synthetic-track-b"
        value["track_a_reader_principal"] = "track-a-evaluation"
        value["track_b_admitter_principal"] = "track-b-custodian"
        value["track_b_reader_principal"] = "track-b-research"
        policy_path = self.audit_dir / "policy.json"
        data = custody.canonical_json(value)
        policy_path.write_bytes(data)
        policy = custody.load_custody_policy(policy_path, expected_sha256=hashlib.sha256(data).hexdigest(),
                                             repo_root=Path(__file__).resolve().parents[1],
                                             custody_roots=(self.track_a, self.track_b))
        self.assertEqual(policy.policy_id, "synthetic-policy-file-v1")
        with self.assertRaisesRegex(custody.CustodyError, "externally pinned"):
            custody.load_custody_policy(policy_path, expected_sha256="0" * 64,
                                        repo_root=Path(__file__).resolve().parents[1],
                                        custody_roots=(self.track_a, self.track_b))

    def test_tampered_signed_grant_is_rejected_before_data_access(self):
        package, manifest, manifest_bytes = self._package()
        grant = self._grant(manifest, manifest_bytes)
        signature = bytearray(base64.b64decode(grant["signature"]["value_base64"]))
        signature[0] ^= 0x01
        grant["signature"]["value_base64"] = base64.b64encode(signature).decode("ascii")
        with self.assertRaisesRegex(custody.CustodyError, "signature verification failed"):
            self.broker.admit_track_b(package / "manifest.json", grant)
        reader_key_admission = self._grant(manifest, manifest_bytes, private=self.private,
                                           key_id="track_b_reader_test")
        with self.assertRaisesRegex(custody.CustodyError, "not trusted"):
            self.broker.admit_track_b(package / "manifest.json", reader_key_admission)


if __name__ == "__main__":
    unittest.main()
