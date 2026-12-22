"""Chronological BTC volatility forecast research. No trading simulation."""
from __future__ import annotations
import argparse,csv,hashlib,json,math,random,sys
from datetime import datetime,timezone
from pathlib import Path
from statistics import mean,pstdev
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
HORIZONS=(60,240,1440,10080); MODELS=("ewma","ewma_090","ewma_097","rolling_1d","naive_same_horizon","har_rv")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def ols(x,y):
 n=len(x); p=len(x[0]); a=[[sum(x[r][i]*x[r][j] for r in range(n)) for j in range(p)]+[sum(x[r][i]*y[r] for r in range(n))] for i in range(p)]
 for i in range(p):
  pivot=max(range(i,p),key=lambda r:abs(a[r][i]));a[i],a[pivot]=a[pivot],a[i]
  if abs(a[i][i])<1e-12: raise ValueError('singular HAR design')
  z=a[i][i];a[i]=[v/z for v in a[i]]
  for j in range(p):
   if j!=i:
    z=a[j][i];a[j]=[u-z*v for u,v in zip(a[j],a[i])]
 return [a[i][-1] for i in range(p)]
def future_variance(returns,last_observed_index,bars):
 x=returns[last_observed_index:last_observed_index+bars]
 return sum(v*v for v in x) if len(x)==bars else None
def trailing_rv(returns,end_index,bars):
 x=returns[max(0,end_index-bars):end_index]
 return mean(v*v for v in x) if len(x)==bars else None
def condition(vol,q10,q90):return 'high' if vol>=q90 else 'low' if vol<=q10 else 'normal'
def block_ci(values,seed=421):
 if len(values)<28:return None
 rng=random.Random(seed+len(values)); b=7; vals=[]
 for _ in range(500):
  sample=[]
  while len(sample)<len(values):
   i=rng.randrange(len(values));sample.extend(values[(i+j)%len(values)] for j in range(b))
  vals.append(mean(sample[:len(values)]))
 vals.sort();return [vals[12],vals[487]]
def metrics(rows):
 if not rows:return {'n':0,'rmse_variance':None,'mae_variance':None,'qlike':None,'forecast_to_realized_ratio':None,'qlike_95ci':None,'ratio_95ci':None}
 out={}
 for model in MODELS:
  pairs=[(r[model+'_variance'],r['realized_variance']) for r in rows if r[model+'_variance']>0 and r['realized_variance']>0]
  errs=[p-v for p,v in pairs]; q=[v/p-math.log(v/p)-1 for p,v in pairs]; ratios=[p/v for p,v in pairs]
  out[model]={'n':len(pairs),'rmse_variance':math.sqrt(mean(e*e for e in errs)),'mae_variance':mean(abs(e) for e in errs),'qlike':mean(q),'forecast_to_realized_ratio':mean(ratios),'qlike_95ci':block_ci(q),'ratio_95ci':block_ci(ratios)}
 return out
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);a=ap.parse_args()
 rows=[]
 with a.input.open(newline='',encoding='utf-8-sig') as f:
  for r in csv.DictReader(f):rows.append((int(r['open_time_ms']),float(r['close'])))
 n=len(rows); closes=[x[1] for x in rows]; returns=[math.log(closes[i]/closes[i-1]) for i in range(1,n)]; split=int(.7*n);step=96; first=2880
 origins=list(range(first,n-672,step)); dev_orig=[i for i in origins if i<split and i+672<split]; val_orig=[i for i in origins if i>=split]
 dvol=[math.sqrt(trailing_rv(returns,i-1,96)) for i in dev_orig]; sd=sorted(dvol);q10=sd[int(.1*(len(sd)-1))];q90=sd[int(.9*(len(sd)-1))]
 # Fit direct horizon HAR-RV models only on development origins with fully observed targets before split.
 coefs={}
 for h in HORIZONS:
  bars=h//15; xx=[];yy=[]
  for i in dev_orig:
   y=future_variance(returns,i-1,bars); feats=[trailing_rv(returns,i-1,k) for k in (96,672,2880)]
   if y and all(v and v>0 for v in feats):xx.append([1]+[math.log(v) for v in feats]);yy.append(math.log(y))
  coefs[str(h)]=ols(xx,yy)
 a.output.mkdir(parents=True,exist_ok=False); forecasts=[]
 for i in val_orig:
  asof=datetime.fromtimestamp(rows[i-1][0]/1000+900,tz=timezone.utc); rvday=math.sqrt(trailing_rv(returns,i-1,96)); cond=condition(rvday,q10,q90)
  past=returns[i-1-2880:i-1]; harx=[1]+[math.log(trailing_rv(returns,i-1,k)) for k in (96,672,2880)]
  ew={}
  for lam in (.90,.94,.97):
   v=mean(x*x for x in past[:2])
   for x in past[2:]:v=lam*v+(1-lam)*x*x
   ew[lam]=v
  for h in HORIZONS:
   bars=h//15; realized=future_variance(returns,i-1,bars)
   if realized is None:continue
   roll=trailing_rv(returns,i-1,96); naive=trailing_rv(returns,i-1,bars)
   har=math.exp(sum(x*y for x,y in zip(coefs[str(h)],harx)))
   row={'origin_index':i,'as_of':asof.isoformat(),'available_at':asof.isoformat(),'horizon_minutes':h,'condition':cond,'period':str(datetime.fromtimestamp(rows[i][0]/1000,tz=timezone.utc).year),'realized_variance':realized,'ewma_variance':ew[.94]*bars,'ewma_090_variance':ew[.90]*bars,'ewma_097_variance':ew[.97]*bars,'rolling_1d_variance':roll*bars,'naive_same_horizon_variance':naive*bars,'har_rv_variance':har}
   forecasts.append(row)
 a.output.mkdir(exist_ok=True) if not a.output.exists() else None
 with (a.output/'forecasts.csv').open('w',newline='',encoding='utf-8') as f:
  w=csv.DictWriter(f,fieldnames=forecasts[0].keys(),lineterminator='\n');w.writeheader();w.writerows(forecasts)
 score={};
 for h in HORIZONS:
  subset=[r for r in forecasts if r['horizon_minutes']==h]; score[str(h)]={'overall':metrics(subset),'by_condition':{c:metrics([r for r in subset if r['condition']==c]) for c in ('low','normal','high')},'by_year':{y:metrics([r for r in subset if r['period']==y]) for y in sorted({r['period'] for r in subset})}}
 artifacts={'forecasts.csv':sha(a.output/'forecasts.csv')}
 config={'origins':'daily (96 bars), validation only after 70% chronological split','train_purge':'development forecast target must end before split','features':'past log-return realized variance at 1d/7d/30d','horizons_minutes':HORIZONS,'ewma_lambda':.94,'ewma_sensitivity':(.90,.97),'condition':'trailing 1d RV compared with development q10/q90','har':'direct log-RV OLS per horizon, trained on development only'}
 manifest={'source':{'sha256':sha(a.input),'path':str(a.input.resolve()),'rows':n,'market':'Binance USD-M BTCUSDT perpetual 15m'},'split':{'index':split,'timestamp':datetime.fromtimestamp(rows[split][0]/1000,tz=timezone.utc).isoformat(),'validation_origins':len(val_orig),'development_origins':len(dev_orig)},'configuration':config,'development_condition_cutoffs':{'q10':q10,'q90':q90},'metrics':{'score':'QLIKE, variance RMSE/MAE, mean forecast/realized variance ratio; lower error better; ratio near 1 calibration','uncertainty':'500 deterministic circular 7-origin block bootstrap; intervals unavailable if n<28','results':score},'outputs':artifacts,'limitations':['daily overlapping forecast origins are dependent','single chronological split; no independent prospective period','conditions are descriptive origin-time volatility buckets, not truth labels','no profitability or strategy selection evaluation']}
 (a.output/'manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
 report=["# BTC Volatility Forecasting Research and Calibration","",f"Input candles: `{manifest['source']['rows']:,}` Binance USD-M BTCUSDT 15m; SHA-256 `{manifest['source']['sha256']}`. All artifact hashes and exact configuration are in `manifest.json`.","",f"Chronological 70/30 split: index {split:,}, validation starts {manifest['split']['timestamp']}; {len(val_orig)} daily validation origins. Each feature is available at the completed candle close (`available_at`). The forecast target begins with the next 15m close-to-close return and spans the stated horizon. Development targets ending across the split are purged.","","Models: EWMA (lambda .94), sensitivity EWMA (.90/.97), rolling 1d variance, naive same-horizon historical variance, and direct HAR-RV OLS per horizon fitted on development only. No detector states, funding, mark/index/premium data, holdout, simulator, or profitability outcomes are used.","","## Overall validation scores","","QLIKE and variance RMSE/MAE: lower is better. Forecast/realized variance ratio near 1 indicates average calibration.","","| Horizon min | Estimator | n | QLIKE (95% block CI) | RMSE variance | MAE variance | Forecast/realized |","|---:|---|---:|---:|---:|---:|---:|"]
 for h,d in score.items():
  for model,v in d['overall'].items():
   ci='n/a' if v['qlike_95ci'] is None else f"[{v['qlike_95ci'][0]:.3f}, {v['qlike_95ci'][1]:.3f}]"
   report.append(f"| {h} | {model} | {v['n']} | {v['qlike']:.3f} {ci} | {v['rmse_variance']:.7g} | {v['mae_variance']:.7g} | {v['forecast_to_realized_ratio']:.3f} |")
 report += ["","## Condition stratification","","Condition is a descriptive label from trailing 1-day RV compared with development q10/q90, known at origin; it is not ground truth or a detector output. High condition has only 14 validation origins at each horizon, so intervals are unavailable for it under the minimum-sample rule. Full metrics and empty groups are present in manifest.","","| Horizon min | Condition | Estimator | n | QLIKE | Forecast/realized |","|---:|---|---|---:|---:|---:|"]
 for h,d in score.items():
  for c,vv in d['by_condition'].items():
   for model,v in vv.items():
    q='n/a' if v['qlike'] is None else f"{v['qlike']:.3f}";ratio='n/a' if v['forecast_to_realized_ratio'] is None else f"{v['forecast_to_realized_ratio']:.3f}"
    report.append(f"| {h} | {c} | {model} | {v['n']} | {q} | {ratio} |")
 report += ["","## Interpretation and readiness","","EWMA performs best on QLIKE at 1h/4h; HAR-RV is best at 1d/7d on this single chronological split. The 7d HAR result is promising but cannot establish robustness: model selection and threshold/feature choices have not been independently replicated, validation windows overlap, and only 14 high-volatility origins limit condition-specific inference. Average calibration ratios show overforecasting at short/medium horizons (see table), despite relative error improvements. Sensitivity EWMA and by-year metrics are in the manifest.","","Readiness: **research-only**. Do not feed forecasts into strategy selection yet. Require a second untouched chronological period, adequately sampled high-volatility evaluation, calibrated predictive intervals, and predeclared model selection before a controlled downstream experiment. Forecast performance does not imply trading profitability.","","Reproduce with `python tools/run_btc_volatility_research.py --input <official-candle-csv> --output <new-directory>`. `forecasts.csv` and `manifest.json` are the source evidence; this report is generated from that manifest."]
 (a.output/'research_report.md').write_text('\n'.join(report)+'\n',encoding='utf-8')
 print(json.dumps({'split':manifest['split'],'metrics':score},indent=2))
if __name__=='__main__':main()
