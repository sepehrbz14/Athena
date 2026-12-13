"""Causal descriptive comparison of BTC regime definitions; no trading evaluation."""
import argparse,csv,hashlib,json,math,sys
from datetime import datetime,timezone
from pathlib import Path
from statistics import mean,pstdev
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from crypto_bot.models import Candle
from crypto_bot.intelligence import RegimeDetector
from crypto_bot.intelligence.regime import RegimeConfig

STATES=("bull","bear","range","high_volatility","low_volatility","transition")
def load(p):
 out=[]
 with p.open(newline="",encoding="utf-8-sig") as f:
  for r in csv.DictReader(f):out.append(Candle(datetime.fromtimestamp(int(r['open_time_ms'])/1000,tz=timezone.utc),float(r['open']),float(r['high']),float(r['low']),float(r['close']),float(r['volume'])))
 return out
def features(c):
 w=c[-672:]; d=w[-96:]; wr=[math.log(b.close/a.close) for a,b in zip(w,w[1:])]; dr=wr[-95:]
 mu=mean(wr); sd=pstdev(wr); tstat=mu/max(sd,1e-12)*math.sqrt(len(wr)); net=w[-1].close/w[0].close-1; eff=abs(net)/max(sum(map(abs,wr)),1e-12); vol=math.sqrt(mean(x*x for x in dr)); dnet=d[-1].close/d[0].close-1
 return {"week_return":net,"day_return":dnet,"efficiency":eff,"trend_tstat":tstat,"daily_bar_vol":vol}
def episodes(labels):
 out=[]
 for x in labels:
  if not out or out[-1]['state']!=x:out.append({'state':x,'origins':1})
  else:out[-1]['origins']+=1
 return out
def classify(f,q10,q90):
 if f['daily_bar_vol']>=q90:return 'high_volatility'
 if f['daily_bar_vol']<=q10:return 'low_volatility'
 if f['trend_tstat']>=2:return 'bull'
 if f['trend_tstat']<=-2:return 'bear'
 if abs(f['trend_tstat'])<.5 and f['efficiency']<.25:return 'range'
 return 'transition'
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--input',type=Path,required=True);ap.add_argument('--output',type=Path,required=True);a=ap.parse_args(); cs=load(a.input); n=len(cs); split=int(.7*n); origins=list(range(672,n,96)); fs=[features(cs[max(0,i-672):i]) for i in origins]
 dev=[f['daily_bar_vol'] for i,f in zip(origins,fs) if i<split]; q=sorted(dev); q10=q[int(.1*(len(q)-1))];q90=q[int(.9*(len(q)-1))]
 out=a.output;out.mkdir(parents=True,exist_ok=False); rows=[]
 for i,f in zip(origins,fs):
  hist=cs[i-672:i]; old=RegimeDetector(RegimeConfig(trend_threshold=.18,high_volatility_threshold=.004,low_volatility_threshold=.0004)).predict(hist)
  old_label=old.primary.value.replace('up_trend','bull').replace('down_trend','bear')
  rows.append({'as_of':hist[-1].timestamp.isoformat(),'available_at':(hist[-1].timestamp+__import__('datetime').timedelta(minutes=15)).isoformat(),'period':'development' if i<split else 'validation','legacy':old_label,'tstat_definition':classify(f,q10,q90),'efficiency_definition':'high_volatility' if f['daily_bar_vol']>=q90 else 'low_volatility' if f['daily_bar_vol']<=q10 else 'bull' if f['efficiency']>=.35 and f['week_return']>=.02 else 'bear' if f['efficiency']>=.35 and f['week_return']<=-.02 else 'range' if f['efficiency']<.15 else 'transition',**f})
 with (out/'regime_candidates_daily.csv').open('w',newline='',encoding='utf-8') as f:
  w=csv.DictWriter(f,fieldnames=rows[0].keys(),lineterminator='\n');w.writeheader();w.writerows(rows)
 names=('legacy','tstat_definition','efficiency_definition'); diag={}
 for name in names:
  valid=[r[name] for r in rows if r['period']=='validation']; ep=episodes(valid); cnt={s:valid.count(s) for s in STATES}
  diag[name]={'validation_counts':cnt,'transition_fraction':cnt['transition']/len(valid),'label_changes':sum(x!=y for x,y in zip(valid,valid[1:])),'episodes':{s:sum(e['state']==s for e in ep) for s in STATES},'median_duration_origins':{s:(sorted(e['origins'] for e in ep if e['state']==s)[(sum(e['state']==s for e in ep)-1)//2] if any(e['state']==s for e in ep) else None) for s in STATES}}
 sensitivity=[]
 for threshold in (.25,.35,.45,.6,.75):
  model=RegimeDetector(RegimeConfig(trend_threshold=.18,high_volatility_threshold=.004,low_volatility_threshold=.0004,confidence_threshold=threshold))
  labs=[model.predict(cs[i-672:i]).primary.value for i in origins if i>=split]
  sensitivity.append({'legacy_confidence_threshold':threshold,'counts':{s:sum(x==s for x in labs) for s in ('bull_trend','bear_trend','range','high_volatility','low_volatility','transition')},'transition_fraction':sum(x=='transition' for x in labs)/len(labs)})
 outputs={'regime_candidates_daily.csv':hashlib.sha256((out/'regime_candidates_daily.csv').read_bytes()).hexdigest()}
 with (out/'regime_diagnostics.json').open('w') as f:json.dump({'source_sha256':hashlib.sha256(a.input.read_bytes()).hexdigest(),'row_count':n,'split_index':split,'origins':len(rows),'development_vol_q10':q10,'development_vol_q90':q90,'candidate_configuration':{'lookback_bars':672,'sampling_bars':96,'volatility_cutoffs':'development-only q10/q90','tstat_trend_cutoff':2,'range_tstat_abs_max':.5,'range_efficiency_max':.25,'efficiency_trend_min':.35,'efficiency_directional_return_min':.02,'efficiency_range_max':.15,'legacy_config':{'trend_threshold':.18,'high_volatility_threshold':.004,'low_volatility_threshold':.0004,'confidence_threshold':.45}},'validation':diag,'threshold_sensitivity':sensitivity,'outputs':outputs,'caveat':'These are descriptive definitions; no ground-truth labels or predictive accuracy claims.'},f,indent=2,sort_keys=True)
 print(json.dumps(diag,indent=2))
if __name__=='__main__':main()
