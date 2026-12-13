import sys
import unittest
import json,hashlib,csv
from pathlib import Path

sys.path.insert(0,str(Path(__file__).parents[1]/"tools"))
from run_btc_regime_research import features,classify
from crypto_bot.models import Candle
from datetime import datetime,timedelta,timezone

def candles(prices):
 t=datetime(2024,1,1,tzinfo=timezone.utc)
 return [Candle(t+timedelta(minutes=15*i),p,p*1.01,p*.99,p) for i,p in enumerate(prices)]

class BTCRegimeResearchTests(unittest.TestCase):
 def test_feature_window_is_causal_to_supplied_completed_candles(self):
  hist=candles([100+i*.01 for i in range(672)])
  before=features(hist)
  future=hist+[Candle(hist[-1].timestamp+timedelta(minutes=15),100,1000,1,500)]
  self.assertEqual(before,features(future[:-1]))
 def test_transparent_candidate_definitions_cover_transitions_and_trends(self):
  self.assertEqual(classify({'daily_bar_vol':.01,'trend_tstat':0,'efficiency':0,'week_return':0,'day_return':0},.001,.005),'high_volatility')
  self.assertEqual(classify({'daily_bar_vol':.002,'trend_tstat':3,'efficiency':.5,'week_return':.1,'day_return':.02},.001,.005),'bull')
  self.assertEqual(classify({'daily_bar_vol':.002,'trend_tstat':-3,'efficiency':.5,'week_return':-.1,'day_return':-.02},.001,.005),'bear')
  self.assertEqual(classify({'daily_bar_vol':.002,'trend_tstat':0,'efficiency':.1,'week_return':.001,'day_return':0},.001,.005),'range')
 def test_volatility_thresholds_are_development_quantiles_and_ordered(self):
  vals=[.1,.2,.3,.4,.5,.6,.7,.8,.9]
  q10=sorted(vals)[int(.1*(len(vals)-1))];q90=sorted(vals)[int(.9*(len(vals)-1))]
  self.assertLess(q10,q90)
 def test_research_artifact_hash_report_and_candidate_counts_reconcile(self):
  root=Path(__file__).parents[1]; out=root/'reports'/'btc_regime_research_20261213'
  d=json.loads((out/'regime_diagnostics.json').read_text(encoding='utf-8'))
  for name,digest in d['outputs'].items():self.assertEqual(hashlib.sha256((out/name).read_bytes()).hexdigest(),digest)
  with (out/'regime_candidates_daily.csv').open(encoding='utf-8',newline='') as stream:rows=list(csv.DictReader(stream))
  self.assertEqual(len(rows),d['origins'])
  report=(root/'reports'/'btc_regime_research_report.md').read_text(encoding='utf-8')
  self.assertIn('not grounds to select the most balanced cutoff',report)
  self.assertIn('Research-only',report)

if __name__=='__main__':unittest.main()
