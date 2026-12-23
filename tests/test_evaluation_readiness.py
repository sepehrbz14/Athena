from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from crypto_bot import evaluation_readiness as readiness
from crypto_bot.evaluation_readiness import check_readiness, canonical_json, sha256
from environment_fixtures import ScopedEnvironment
from evaluation_readiness_fixtures import write_signed_gate


class EvaluationReadinessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.signals = self.root / "signals.csv"
        self.metadata = self.root / "metadata.json"
        self.candles = self.root / "candles.csv"
        self.input_manifest = self.root / "input_manifest.json"
        self.signals.write_text(
            "signal_id,timestamp,available_at,strategy,direction,confidence,ensemble_selected,reference_price,stop_price,take_profit,forward_outcomes\n"
            '1,2025-01-01T00:00:00Z,2025-01-01T00:15:00Z,synthetic,long,0.8,true,100,90,130,NOT_JSON_AND_NEVER_USED\n',
            encoding="utf-8",
        )
        self.candles.write_text(
            "timestamp,open,high,low,close,volume\n"
            "2025-01-01T00:00:00Z,100,101,99,100,1000\n"
            "2025-01-01T00:15:00Z,100,101,99,100,1000\n"
            "2025-01-01T00:30:00Z,100,101,99,100,1000\n",
            encoding="utf-8",
        )
        self.metadata.write_text(json.dumps({"signals": 1, "candles": 3}), encoding="utf-8")
        self.input_manifest.write_text(json.dumps({
            "schema_version": "athena.frozen-signal-input-manifest.v1",
            "signal_schema_version": "athena.frozen_signal_csv.v1",
            "metadata_schema_version": "athena.frozen-signal-capture-metadata.v1",
            "candle_schema_version": "athena.ohlcv.csv.v1",
            "candle_interval_minutes": 15,
            "signals_sha256": self._hash(self.signals),
            "metadata_sha256": self._hash(self.metadata),
            "candles_sha256": self._hash(self.candles),
        }), encoding="utf-8")
        self.gate = write_signed_gate(
            self.root, signal_path=self.signals, metadata_path=self.metadata,
            candles_path=self.candles, input_manifest_path=self.input_manifest,
        )
        self.mock_pins = patch.multiple(
            readiness,
            FROZEN_INPUT_HASHES={
                "signals": self._hash(self.signals), "metadata": self._hash(self.metadata),
                "candles": self._hash(self.candles),
            },
        )
        self.mock_pins.start()
        self.env = ScopedEnvironment({
            readiness.TRUST_HASH_ENV: self.gate["trust_hash"],
            readiness.AUTHORIZATION_LEDGER_ENV: str(self.gate["authorization_ledger"]),
            "ATHENA_RESTRICTED_VM_VERIFIED": "1",
            "ATHENA_RESTRICTED_VM_IMAGE_DIGEST": "sha256:" + "1" * 64,
            "ATHENA_RESTRICTED_VM_INSTANCE_ID": "synthetic-vm-01",
        })
        self.env.start()
        self.source = patch.object(readiness, "_source_state",
                                   return_value=(self.gate["request"]["source_commit"], False))
        self.source.start()
        self.platform = patch.object(readiness.sys, "platform", "linux")
        self.platform.start()

    def tearDown(self):
        self.platform.stop()
        self.source.stop()
        self.env.stop()
        self.mock_pins.stop()
        self.temp.cleanup()

    @staticmethod
    def _hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def _check(self, *, evidence: bytes | None = None, trust: bytes | None = None,
               request: bytes | None = None):
        return check_readiness(
            request_bytes=request or self.gate["request_bytes"],
            evidence_bytes=self.gate["evidence_bytes"] if evidence is None else evidence,
            trust_bundle_bytes=self.gate["trust_bytes"] if trust is None else trust,
            expected_trust_bundle_sha256=self.gate["trust_hash"],
            repo_root=Path(readiness.__file__).resolve().parents[1],
        )

    def test_signed_complete_synthetic_bundle_returns_ready_without_execution_or_input_writes(self):
        frozen = {p: p.read_bytes() for p in (self.signals, self.metadata, self.candles, self.input_manifest)}
        result = self._check()
        self.assertEqual(result.status, "READY", result.blockers)
        self.assertTrue(all(row["status"] == "PASS" for row in result.as_dict()["checks"]))
        output = result.as_dict()
        self.assertFalse(output["evaluation_started"])
        self.assertFalse(output["holdout_accessed"])
        self.assertIn("ONE_RUN_AUTHORIZATION_UNUSED", [row["code"] for row in output["checks"]])
        self.assertEqual(list(self.gate["authorization_ledger"].iterdir()), [])
        self.assertEqual(frozen, {p: p.read_bytes() for p in frozen})
        self.assertFalse(Path(self.gate["request"]["output_path"]).exists())

    def test_missing_original_manifest_is_a_blocker_and_is_never_reconstructed(self):
        request = dict(self.gate["request"])
        request["input_manifest_path"] = str(self.root / "absent-original-manifest.json")
        result = self._check(request=canonical_json(request))
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("INPUT_PRESENT_INPUT_MANIFEST", result.blockers)
        self.assertIn("ORIGINAL_MANIFEST_VALID", result.blockers)

    def test_consumed_exact_authorization_is_not_ready_for_reuse(self):
        marker_hash = readiness.consume_one_run_authorization(
            readiness.sha256(readiness.canonical_json(self.gate["request"])),
            self.gate["request"]["evaluation_id"], self.gate["request"]["source_commit"],
            Path(readiness.__file__).resolve().parents[1],
            expected_ledger_locator=str(self.gate["authorization_ledger"].resolve()),
        )
        self.assertEqual(len(marker_hash), 64)
        result = self._check()
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("ONE_RUN_AUTHORIZATION_UNUSED", result.blockers)

    def test_consumption_rejects_ledger_path_changed_after_preflight(self):
        with self.assertRaises(OSError):
            readiness.consume_one_run_authorization(
                readiness.sha256(readiness.canonical_json(self.gate["request"])),
                self.gate["request"]["evaluation_id"], self.gate["request"]["source_commit"],
                Path(readiness.__file__).resolve().parents[1],
                expected_ledger_locator=str(self.root / "different-ledger"),
            )

    def test_missing_external_authorization_ledger_fails_closed(self):
        with ScopedEnvironment({readiness.AUTHORIZATION_LEDGER_ENV: str(self.root / "absent-ledger")}):
            result = self._check()
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("ONE_RUN_AUTHORIZATION_UNUSED", result.blockers)

    def test_unpinned_or_wrong_external_trust_bundle_fails_closed(self):
        result = check_readiness(
            request_bytes=self.gate["request_bytes"], evidence_bytes=self.gate["evidence_bytes"],
            trust_bundle_bytes=self.gate["trust_bytes"], expected_trust_bundle_sha256="0" * 64,
            repo_root=Path(readiness.__file__).resolve().parents[1],
        )
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("TRUST_ROOT_PINNED", result.blockers)

    def test_roles_cannot_reuse_one_public_key_under_different_key_ids(self):
        trust = json.loads(self.gate["trust_bytes"])
        trust["roles"]["protocol_owner"]["public_key_base64"] = trust["roles"]["manifest_custodian"]["public_key_base64"]
        trust_bytes = canonical_json(trust)
        result = check_readiness(
            request_bytes=self.gate["request_bytes"], evidence_bytes=self.gate["evidence_bytes"],
            trust_bundle_bytes=trust_bytes, expected_trust_bundle_sha256=sha256(trust_bytes),
            repo_root=Path(readiness.__file__).resolve().parents[1],
        )
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("SIGNED_GATE_EVIDENCE", result.blockers)

    def test_changed_frozen_input_bytes_fail_even_with_other_valid_evidence(self):
        for path in (self.signals, self.metadata, self.candles):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b"\n")
                    result = self._check()
                    self.assertEqual(result.status, "NO_GO")
                    self.assertIn("FROZEN_DATASET_IDENTITY", result.blockers)
                    self.assertIn("FROZEN_INPUT_HASHES_MATCH", result.blockers)
                finally:
                    path.write_bytes(original)

    def test_scoped_test_environment_cleanup_preserves_inherited_git_configuration(self):
        def git_config_environment():
            return {key: value for key, value in os.environ.items() if key.startswith("GIT_CONFIG_")}

        before_environment = git_config_environment()
        before_git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
        with ScopedEnvironment({"ATHENA_SYNTHETIC_SCOPED_TEST_VALUE": "temporary"}):
            self.assertEqual(os.environ["ATHENA_SYNTHETIC_SCOPED_TEST_VALUE"], "temporary")
        after_environment = git_config_environment()
        after_git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
        self.assertEqual(after_environment, before_environment)
        self.assertEqual((after_git.returncode, after_git.stdout, after_git.stderr),
                         (before_git.returncode, before_git.stdout, before_git.stderr))

    def test_tampered_signature_or_payload_fails_closed(self):
        data = json.loads(self.gate["evidence_bytes"])
        data["records"]["m3_attestor"]["payload"]["status"] = "READY_WITH_UNTESTED_BYPASS"
        result = self._check(evidence=canonical_json(data))
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("SIGNED_GATE_EVIDENCE", result.blockers)
        self.assertIn("M3_PREREQUISITES_READY", result.blockers)
        self.assertIn("M4_QUALIFICATION_READY", result.blockers)

    def test_missing_m4_or_run_authorization_evidence_fails_closed(self):
        for role in ("m4_attestor", "evaluation_authorizer"):
            with self.subTest(role=role):
                data = json.loads(self.gate["evidence_bytes"])
                del data["records"][role]
                result = self._check(evidence=canonical_json(data))
                self.assertEqual(result.status, "NO_GO")
                self.assertIn("SIGNED_GATE_EVIDENCE", result.blockers)
                self.assertIn("M4_QUALIFICATION_READY", result.blockers)
                self.assertIn("EVALUATION_AUTHORIZED", result.blockers)

    def test_runtime_must_match_independently_attested_linux_vm(self):
        with ScopedEnvironment({"ATHENA_RESTRICTED_VM_VERIFIED": "0"}):
            result = self._check()
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("LINUX_ISOLATION_VERIFIED", result.blockers)
        self.assertIn("HOLDOUT_ISOLATION_VERIFIED", result.blockers)

    def test_missing_or_changed_isolation_archive_fails_closed(self):
        request = dict(self.gate["request"])
        Path(request["isolation_evidence_path"]).unlink()
        result = self._check()
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("ISOLATION_EVIDENCE_ARCHIVED", result.blockers)

        replacement = self.root / "replacement_isolation_evidence.tar"
        replacement.write_bytes(b"different evidence")
        request["isolation_evidence_path"] = str(replacement.absolute())
        result = self._check(request=canonical_json(request))
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("SIGNED_GATE_EVIDENCE", result.blockers)

    def test_output_collision_blocks_gate(self):
        output = Path(self.gate["request"]["output_path"])
        output.mkdir()
        result = self._check()
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("OUTPUT_PATH_EXCLUSIVE", result.blockers)

    def test_cli_writes_human_and_machine_no_go_without_starting_evaluation(self):
        report_dir = self.root / "readiness-output"
        exit_code = readiness.main([
            "--request", str(self.gate["request_path"]),
            "--report-dir", str(report_dir),
        ])
        self.assertEqual(exit_code, 2)
        machine = json.loads((report_dir / "readiness.json").read_text(encoding="utf-8"))
        human = (report_dir / "readiness.md").read_text(encoding="utf-8")
        self.assertEqual(machine["status"], "NO_GO")
        self.assertFalse(machine["evaluation_started"])
        self.assertFalse(machine["holdout_accessed"])
        self.assertIn("NO_GO", human)

    def test_readiness_request_cannot_change_configuration_or_policy(self):
        request = dict(self.gate["request"])
        request["configuration_record"] = dict(request["configuration_record"])
        request["configuration_record"]["risk_budget_usdt"] = 249.0
        request["configuration_sha256"] = sha256(canonical_json(request["configuration_record"]))
        result = self._check(request=canonical_json(request))
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("CONFIGURATION_IDENTITY", result.blockers)
        self.assertIn("SIGNED_GATE_EVIDENCE", result.blockers)

    def test_readiness_result_is_not_replay_authorization_when_flat_policy_is_proposed(self):
        request = dict(self.gate["request"])
        request["gap_policy"] = "flat-account-continuation.v1"
        config = dict(request["configuration_record"])
        config["market_gap_policy"] = request["gap_policy"]
        request["configuration_record"] = config
        request["configuration_sha256"] = sha256(canonical_json(config))
        result = self._check(request=canonical_json(request))
        self.assertEqual(result.status, "NO_GO")
        self.assertIn("GAP_POLICY_CAN_ADMIT_STREAM", result.blockers)
        self.assertIn("SIGNED_GATE_EVIDENCE", result.blockers)


if __name__ == "__main__":
    unittest.main()
