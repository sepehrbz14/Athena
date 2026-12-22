import hashlib,json,unittest
from pathlib import Path

class IndependentVolatilityGateTests(unittest.TestCase):
 def test_gate_does_not_claim_independent_scores_or_access_restricted_data(self):
  root=Path(__file__).parents[1]; p=root/'reports'/'btc_volatility_independent_validation_20261214'
  gate=json.loads((p/'data_gate.json').read_text(encoding='utf-8'))
  self.assertEqual(gate['status'],'blocked_no_eligible_independent_period')
  self.assertFalse(gate['restricted_data']['accessed'])
  self.assertFalse(gate['restricted_data']['searched'])
  self.assertTrue(gate['known_dataset']['prior_7d_target_reaches_dataset_end'])
  self.assertEqual(gate['known_dataset']['prior_experiment_last_origin_utc'],'2026-08-24T00:00:00Z')
 def test_candidates_are_frozen_with_all_horizons_and_har_coefficients(self):
  root=Path(__file__).parents[1];p=root/'reports'/'btc_volatility_independent_validation_20261214'
  c=json.loads((p/'candidate_configurations.json').read_text(encoding='utf-8'))
  self.assertEqual(c['status'],'frozen_pending_independent_data')
  self.assertEqual(c['forecast_horizons_minutes'],[60,240,1440,10080])
  self.assertEqual(set(c['candidates'][-1]['coefficients_by_horizon_minutes']),{'60','240','1440','10080'})
 def test_manifest_hashes_report_and_configs(self):
  root=Path(__file__).parents[1];p=root/'reports'/'btc_volatility_independent_validation_20261214'
  m=json.loads((p/'manifest.json').read_text(encoding='utf-8'))
  for key,name in [('candidate_config_sha256','candidate_configurations.json'),('data_gate_sha256','data_gate.json')]:
   self.assertEqual(hashlib.sha256((p/name).read_bytes()).hexdigest(),m[key])
  self.assertEqual(hashlib.sha256((root/'reports'/'btc_volatility_independent_validation_report.md').read_bytes()).hexdigest(),m['report_sha256'])

if __name__=='__main__':unittest.main()
