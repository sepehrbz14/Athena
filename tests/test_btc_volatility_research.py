import csv,hashlib,json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]/'tools'))
from run_btc_volatility_research import future_variance,condition,metrics,MODELS,HORIZONS

class BTCVolatilityResearchTests(unittest.TestCase):
 def test_future_target_starts_after_last_observed_close(self):
  rs=[.1,.2,.3,.4]
  self.assertAlmostEqual(future_variance(rs,2,2),.3**2+.4**2)
  self.assertIsNone(future_variance(rs,3,2))
 def test_condition_thresholds_are_causal_scalar_inputs(self):
  self.assertEqual(condition(.01,.001,.005),'high')
  self.assertEqual(condition(.0001,.001,.005),'low')
  self.assertEqual(condition(.003,.001,.005),'normal')
 def test_metrics_cover_models_and_small_sample_uncertainty_is_unavailable(self):
  rows=[{'realized_variance':.1,**{m+'_variance':.11 for m in MODELS}}]*10
  score=metrics(rows)
  self.assertEqual(set(score),set(MODELS))
  self.assertIsNone(score['ewma']['qlike_95ci'])
 def test_manifest_artifact_hashes_and_report_match(self):
  root=Path(__file__).parents[1]; out=root/'reports'/'btc_volatility_research_20261214'
  manifest=json.loads((out/'manifest.json').read_text(encoding='utf-8'))
  for name,digest in manifest['outputs'].items():self.assertEqual(hashlib.sha256((out/name).read_bytes()).hexdigest(),digest)
  self.assertEqual((out/'research_report.md').read_bytes(),(root/'reports'/'btc_volatility_research_report.md').read_bytes())
  self.assertEqual(manifest['metrics']['results']['60']['overall']['ewma']['n'],723)
  self.assertEqual(set(manifest['metrics']['results']),{str(x) for x in HORIZONS})

if __name__=='__main__':unittest.main()
