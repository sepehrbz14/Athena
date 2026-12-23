import datetime as dt
import math
import unittest
import csv, hashlib, json
from pathlib import Path

from crypto_bot.intelligence import extract_multisignal
from crypto_bot.models import Candle
from tools.run_btc_multisignal_research import fit_logistic, predict_logistic
from tools.run_btc_momentum_research import logistic_fit, logistic_predict


def candles(n=2881):
    out=[]; price=100.0
    for i in range(n):
        price *= math.exp(0.0001 * math.sin(i/23) + 0.00003)
        t=dt.datetime(2020,1,1,tzinfo=dt.timezone.utc)+dt.timedelta(minutes=15*i)
        out.append(Candle(t,price,price*1.001,price*.999,price,1.0))
    return out


class BTCMultiSignalTests(unittest.TestCase):
    def test_completed_artifact_package_has_expected_rows_and_valid_hashes(self):
        root=Path(__file__).resolve().parents[1]/"reports"/"btc_multisignal_research_artifacts"
        manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
        inventory=json.loads((root/"checksums.json").read_text(encoding="utf-8"))
        repo=Path(__file__).resolve().parents[1]
        self.assertIn("feature_extractor_sha256",inventory)
        with (root/"forecasts.csv").open(encoding="utf-8",newline="") as f: forecasts=list(csv.DictReader(f))
        with (root/"paired_block_bootstrap.csv").open(encoding="utf-8",newline="") as f: comparisons=list(csv.DictReader(f))
        self.assertEqual(len(forecasts),manifest["forecast_rows"])
        self.assertEqual(len(comparisons),54)
        with (root/"metrics.csv").open(encoding="utf-8",newline="") as f: metric_rows=list(csv.DictReader(f))
        self.assertTrue(any(x.get("stratum")=="bear" and x.get("n")=="0" for x in metric_rows))
        self.assertTrue(all(int(x["n_blocks_bootstrap"])==1000 for x in comparisons))
        self.assertEqual(inventory["source_input_sha256"],"2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397")
        for name,digest in inventory["outputs"].items(): self.assertEqual(hashlib.sha256((root/name).read_bytes()).hexdigest(),digest,name)
        report=(Path(__file__).resolve().parents[1]/"reports"/"btc_multisignal_research_report.md").read_bytes()
        self.assertEqual(report,(root/"research_report.md").read_bytes())

    def test_vectorized_logistic_matches_frozen_scalar_optimizer(self):
        x=[[math.sin(i/9),math.cos(i/17),i/100] for i in range(160)]
        y=[int(row[0]+row[1]*.2>0) for row in x]
        scalar=logistic_fit(x,y); vector=fit_logistic(x,y)
        self.assertEqual(scalar["iterations"],vector["iterations"])
        self.assertEqual(scalar["converged"],vector["converged"])
        self.assertTrue(all(abs(a-b)<1e-9 for a,b in zip(scalar["weights"],vector["weights"])))
        self.assertAlmostEqual(logistic_predict(scalar,x[10]),predict_logistic(vector,x[10]),places=10)

    def test_feature_families_are_deterministic_and_available_after_origin_close(self):
        data=candles(); a=extract_multisignal(data); b=extract_multisignal(data)
        self.assertEqual(a,b)
        self.assertEqual(a.available_at,a.as_of+dt.timedelta(minutes=15))
        self.assertEqual(tuple(a.families()),("M","V","S"))
        self.assertEqual(len(a.momentum),len(a.momentum_names))
        self.assertEqual(len(a.volatility),len(a.volatility_names))
        self.assertEqual(len(a.structure),len(a.structure_names))

    def test_future_candle_mutation_cannot_change_origin_features(self):
        data=candles(3000); origin=2890
        first=extract_multisignal(data[:origin+1])
        altered=list(data)
        for i in range(origin+1,len(data)):
            old=data[i]; p=old.close*math.exp(-.01*(i-origin))
            altered[i]=Candle(old.timestamp,p,p*1.001,p*.999,p,old.volume)
        self.assertEqual(first,extract_multisignal(altered[:origin+1]))

    def test_failed_breakout_uses_extreme_before_breakout_candle(self):
        data=candles()
        previous=data[-2]; current=data[-1]
        data[-2]=Candle(previous.timestamp,120,121,119,120,1)
        data[-1]=Candle(current.timestamp,100,101,99,100,1)
        snapshot=extract_multisignal(data)
        self.assertEqual(snapshot.structure[-2],1.0)
        self.assertEqual(snapshot.structure[-1],0.0)

    def test_rejects_insufficient_gapped_invalid_configuration_and_data(self):
        with self.assertRaisesRegex(ValueError,"insufficient history"): extract_multisignal(candles(2880))
        data=candles(); gapped=data[:100]+data[101:]
        with self.assertRaisesRegex(ValueError,"ordered, unique, and contiguous"): extract_multisignal(gapped)
        with self.assertRaisesRegex(ValueError,"ewma_lambda"): extract_multisignal(data,ewma_lambda=1)


if __name__=="__main__": unittest.main()
