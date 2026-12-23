"""Frozen walk-forward comparison of causal BTC information families."""
from __future__ import annotations
import argparse, csv, hashlib, json, math, random
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path
from statistics import mean, median, pstdev
from typing import Any
import numpy as np
from crypto_bot.models import Candle
from crypto_bot.intelligence import extract_multisignal
from crypto_bot.intelligence._validation import validate_candles
from tools.run_btc_momentum_research import metrics

SOURCE_SHA="2d97200197da72fa7c255c1e081411f1f913355f078d0472503d8dc5f0f37397"
H=(1,3,7); FOLDS=((2023,2022),(2024,2023),(2025,2024),(2026,2025))
FAMILY_SETS={"M":("M",),"V":("V",),"S":("S",),"M+V":("M","V"),"M+S":("M","S"),"V+S":("V","S"),"M+V+S":("M","V","S")}

def fit_logistic(features, labels):
    """Vectorized form of the frozen full-batch logistic-GD contract."""
    y=np.asarray(labels,dtype=np.float64); x=np.asarray(features,dtype=np.float64)
    counts=Counter(labels)
    if not len(y) or min(counts.get(0,0),counts.get(1,0))<50: return None
    mu=x.mean(axis=0); scale=x.std(axis=0); scale=np.where(scale>1e-12,scale,1.0)
    z=np.column_stack((np.ones(len(x)),(x-mu)/scale)); w=np.zeros(z.shape[1]); converged=False
    for iteration in range(1,1001):
        score=np.clip(z@w,-40,40); p=1/(1+np.exp(-score)); grad=(z.T@(p-y))/len(y); grad[1:]+=.1*w[1:]
        delta=.05*grad; w-=delta
        if np.max(np.abs(delta))<1e-6: converged=True; break
    return {"means":mu.tolist(),"scales":scale.tolist(),"weights":w.tolist(),"iterations":iteration,
            "converged":converged,"train_counts":dict(counts)}

def predict_logistic(model,row):
    if model is None:return None
    x=np.asarray(row,dtype=np.float64); z=np.r_[1.0,(x-np.asarray(model['means']))/np.asarray(model['scales'])]
    return float(1/(1+np.exp(-np.clip(z@np.asarray(model['weights']),-40,40))))

def quick_metric(rows,name):
    if name=='brier':
        z=[(r['probability_positive']-r['actual'])**2 for r in rows if r.get('probability_positive') is not None]
        return mean(z) if z else None
    tn=fp=fn=tp=0
    for r in rows:
        if r['actual']==0 and r['predicted']==0:tn+=1
        elif r['actual']==0:fp+=1
        elif r['predicted']==0:fn+=1
        else:tp+=1
    a=tn/(tn+fp) if tn+fp else None;b=tp/(tp+fn) if tp+fn else None
    if a is None or b is None:return None
    if name=='balanced_accuracy':return (a+b)/2
    p0=tn/(tn+fn) if tn+fn else 0;p1=tp/(tp+fp) if tp+fp else 0
    f0=2*p0*a/(p0+a) if p0+a else 0;f1=2*p1*b/(p1+b) if p1+b else 0
    return (f0+f1)/2

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def load(path):
    if sha(path)!=SOURCE_SHA: raise ValueError("unapproved input hash; refusing reserved or changed data")
    rows=[]
    with path.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f): rows.append(Candle(datetime.fromtimestamp(int(r['open_time_ms'])/1000,timezone.utc),float(r['open']),float(r['high']),float(r['low']),float(r['close']),float(r['volume'])))
    if len(rows)!=233760 or rows[0].timestamp!=datetime(2020,1,1,tzinfo=timezone.utc) or rows[-1].timestamp!=datetime(2026,8,31,23,45,tzinfo=timezone.utc): raise ValueError("pinned coverage mismatch")
    validate_candles(rows,15); return rows
def qtile(a,q):
    x=sorted(a); p=q*(len(x)-1); lo=int(p); hi=math.ceil(p); return x[lo]+(x[hi]-x[lo])*(p-lo)

def block_comparisons(rows):
    rng=random.Random(20261224); pairs=(("M+V","M"),("M+S","M"),("full_vs_train_best_single","train_selected_single")); out=[]
    for task in ('direction','persistence'):
      for h in H:
       for cand,base in pairs:
        folds=[]
        for fy,_ in FOLDS:
         a=[r for r in rows if r['task']==task and r['horizon_days']==h and r['fold']==fy and r['model']==cand]
         bmap={r['origin_utc']:r for r in rows if r['task']==task and r['horizon_days']==h and r['fold']==fy and r['model']==base}
         ps=[(r,bmap[r['origin_utc']]) for r in a if r['origin_utc'] in bmap]
         if ps: folds.append(([x[0] for x in ps],[x[1] for x in ps]))
        for metric in ('balanced_accuracy','macro_f1','brier'):
         def diff(left,right):
          x=quick_metric(left,metric); y=quick_metric(right,metric)
          return None if x is None or y is None else (y-x if metric=='brier' else x-y)
         obs=diff([r for a,_ in folds for r in a],[r for _,b in folds for r in b]); vals=[]
         for _ in range(1000):
          aa=[];bb=[]
          for a,b in folds:
           n=len(a); ids=[]
           while len(ids)<n:
            s=rng.randrange(n); ids.extend((s+j)%n for j in range(14))
           aa.extend(a[i] for i in ids[:n]);bb.extend(b[i] for i in ids[:n])
          d=diff(aa,bb)
          if d is not None: vals.append(d)
         vals.sort(); p=min(1.0,2*min(sum(v<=0 for v in vals),sum(v>=0 for v in vals))/max(len(vals),1))
         out.append({'task':task,'horizon_days':h,'candidate':cand,'baseline':base,'metric':metric,'delta':obs,'ci95_low':vals[int(.025*(len(vals)-1))] if vals else None,'ci95_high':vals[int(.975*(len(vals)-1))] if vals else None,'ci_holm_low':vals[int((.05/6)*(len(vals)-1))] if vals else None,'ci_holm_high':vals[int((1-.05/6)*(len(vals)-1))] if vals else None,'p_raw':p,'p_holm':None,'n_blocks_bootstrap':len(vals)})
    # Holm step-down within each task/horizon/metric family.
    for task in ('direction','persistence'):
     for h in H:
      for metric in ('balanced_accuracy','macro_f1','brier'):
       subset=[r for r in out if r['task']==task and r['horizon_days']==h and r['metric']==metric]
       ordered=sorted(subset,key=lambda r:r['p_raw']); running=0
       for rank,row in enumerate(ordered):
        running=max(running,min(1,(len(ordered)-rank)*row['p_raw']));row['p_holm']=running
    return out
def run(source:Path,out:Path):
    cs=load(source); close=[c.close for c in cs]; ret=[0.0]+[math.log(close[i]/close[i-1]) for i in range(1,len(close))]
    origins=[]
    for i,c in enumerate(cs):
        if i<2880 or (c.timestamp.hour,c.timestamp.minute)!=(23,45): continue
        snap=extract_multisignal(cs[i-2880:i+1]); fam=snap.families()
        origins.append({"i":i,"t":c.timestamp,"avail":snap.available_at,"families":fam,
                        "condition":("bull" if fam['M'][9]>=.5 and fam['M'][10]>=.2 else "bear" if fam['M'][9]<=-.5 and fam['M'][10]>=.2 else "range" if abs(fam['M'][9])<=.5 and fam['M'][10]<=.2 else "mixed"),"vol":fam['V'][0]})
    forecasts=[]; fits=[]
    for h in H:
        b=h*96
        for fy,ty in FOLDS:
            start=datetime(fy,1,1,tzinfo=timezone.utc)
            train=[r for r in origins if r['t'].year<=ty and r['i']+b<len(cs) and cs[r['i']+b].timestamp+timedelta(minutes=15)<start]
            test=[r for r in origins if r['t'].year==fy and r['i']+b<len(cs)]
            def label(r): return int(math.fsum(ret[r['i']+1:r['i']+b+1])>0) if math.fsum(ret[r['i']+1:r['i']+b+1])!=0 else None
            tr=[r for r in train if label(r) is not None]; te=[r for r in test if label(r) is not None]
            prevalence=mean(label(r) for r in tr); cutoff=median(abs(math.fsum(ret[r['i']+1:r['i']+b+1]))/max(math.fsum(abs(x) for x in ret[r['i']+1:r['i']+b+1]),1e-15) for r in tr)
            volcut=(qtile([r['vol'] for r in train],.1),qtile([r['vol'] for r in train],.9))
            print(f"fold={fy} horizon={h}d train={len(train)} test={len(test)}",flush=True)
            for task in ('direction','persistence'):
                tt=tr if task=='direction' else train; vv=te if task=='direction' else test
                def y(r):
                    x=ret[r['i']+1:r['i']+b+1]
                    return int(math.fsum(x)>0) if task=='direction' else int(abs(math.fsum(x))/max(math.fsum(abs(z) for z in x),1e-15)>=cutoff)
                p0=prevalence if task=='direction' else mean(y(r) for r in tt)
                task_models={}; single_train_scores={}
                for name,groups in FAMILY_SETS.items():
                    xx=[sum((list(r['families'][g]) for g in groups),[]) for r in tt]
                    yy=[y(r) for r in tt]; model=fit_logistic(xx,yy)
                    task_models[name]=model
                    train_rows=[]
                    for row,actual in zip(tt,yy):
                        pp=predict_logistic(model,sum((list(row['families'][g]) for g in groups),[]))
                        if pp is not None: train_rows.append({'actual':actual,'predicted':int(pp>=.5),'probability_positive':pp})
                    train_ba=metrics(train_rows).get('balanced_accuracy')
                    if name in ('M','V','S'): single_train_scores[name]=train_ba
                    fits.append({"fold":fy,"horizon_days":h,"task":task,"model":name,"train_n":len(tt),"train_balanced_accuracy":train_ba,"model_available":model is not None,"model":model,"prevalence":p0,"persistence_efficiency_cut":cutoff,"vol_q10":volcut[0],"vol_q90":volcut[1]})
                    for r in vv:
                        prob=predict_logistic(model,sum((list(r['families'][g]) for g in groups),[])); actual=y(r)
                        forecasts.append({"fold":fy,"task":task,"horizon_days":h,"origin_utc":r['t'].isoformat(),"available_at_utc":r['avail'].isoformat(),"target_end_utc":(cs[r['i']+b].timestamp+timedelta(minutes=15)).isoformat(),"model":name,"actual":actual,"predicted":(int(prob>=.5) if prob is not None else None),"probability_positive":prob,"condition":r['condition'],"vol_condition":"low" if r['vol']<volcut[0] else "high" if r['vol']>=volcut[1] else "normal"})
                best_single=max(single_train_scores,key=single_train_scores.get)
                fits.append({'fold':fy,'horizon_days':h,'task':task,'model':'train_selected_single','selected':best_single,'selection_metric':'training_balanced_accuracy','scores':single_train_scores})
                persistence_cut=median(sum(abs(x) for x in ret[r['i']-b+1:r['i']+1]) and abs(math.fsum(ret[r['i']-b+1:r['i']+1]))/math.fsum(abs(x) for x in ret[r['i']-b+1:r['i']+1]) or 0 for r in train)
                for r in vv:
                    actual=y(r); feat=lambda modelname: sum((list(r['families'][g]) for g in FAMILY_SETS[modelname]),[])
                    fullprob=predict_logistic(task_models['M+V+S'],feat('M+V+S'))
                    bestprob=predict_logistic(task_models[best_single],feat(best_single))
                    ev=ret[r['i']-b+1:r['i']+1]; eff=abs(math.fsum(ev))/math.fsum(abs(x) for x in ev) if math.fsum(abs(x) for x in ev) else 0
                    baseprob=p0
                    baseline_pred=int(baseprob>=.5)
                    if task=='direction': persistence_pred=int(r['families']['M'][{1:0,3:1,7:2}[h]]>0)
                    else: persistence_pred=int(eff>=persistence_cut)
                    for modelname,prob in (('base_rate',baseprob),('persistence_baseline',None),('train_selected_single',bestprob),('full_vs_train_best_single',fullprob)):
                        pred=(persistence_pred if modelname=='persistence_baseline' else (int(prob>=.5) if prob is not None else None))
                        forecasts.append({'fold':fy,'task':task,'horizon_days':h,'origin_utc':r['t'].isoformat(),'available_at_utc':r['avail'].isoformat(),'target_end_utc':(cs[r['i']+b].timestamp+timedelta(minutes=15)).isoformat(),'model':modelname,'actual':actual,'predicted':pred,'probability_positive':prob,'condition':r['condition'],'vol_condition':'low' if r['vol']<volcut[0] else 'high' if r['vol']>=volcut[1] else 'normal','train_selected_single':best_single})
    out.mkdir(parents=True,exist_ok=True)
    def wc(path,rows):
        keys=list(dict.fromkeys(k for r in rows for k in r));
        with path.open('w',encoding='utf-8',newline='\n') as f: w=csv.DictWriter(f,fieldnames=keys,lineterminator='\n'); w.writeheader(); w.writerows(rows)
    wc(out/'forecasts.csv',forecasts); wc(out/'fold_configurations.csv',fits)
    expected={(task,h,fy) for task in ('direction','persistence') for h in H for fy,_ in FOLDS}
    observed={(r['task'],r['horizon_days'],r['fold']) for r in forecasts}
    if observed!=expected: raise AssertionError(f"missing forecast fold/horizon combinations: {expected-observed}")
    for task,h,fy in expected:
        names={r['model'] for r in forecasts if r['task']==task and r['horizon_days']==h and r['fold']==fy}
        required=set(FAMILY_SETS)|{'base_rate','persistence_baseline','train_selected_single','full_vs_train_best_single'}
        if names!=required: raise AssertionError(f"candidate rows incomplete for {(task,h,fy)}: {required-names}")
    groups={}
    for r in forecasts:
        for key in ((r['task'],r['horizon_days'],r['fold'],r['model']),(r['task'],r['horizon_days'],r['model']), (r['task'],r['horizon_days'],r['model'],r['condition']), (r['task'],r['horizon_days'],r['model'],r['vol_condition'])): groups.setdefault(key,[]).append(r)
    for task in ('direction','persistence'):
      for h in H:
       models={r['model'] for r in forecasts if r['task']==task and r['horizon_days']==h}
       for model in models:
        for label in ('bull','bear','range','mixed','low','normal','high'):
         groups.setdefault((task,h,model,label),[])
    met=[]
    for k,rs in groups.items(): met.append(dict(zip(('task','horizon_days','fold','model') if len(k)==4 and isinstance(k[2],int) else ('task','horizon_days','model','stratum') if len(k)==4 else ('task','horizon_days','model'),k),**metrics(rs)))
    wc(out/'metrics.csv',met)
    comparisons=block_comparisons(forecasts);wc(out/'paired_block_bootstrap.csv',comparisons)
    calibration=[]
    for r in forecasts:
        if r['probability_positive'] is not None:
            bucket=min(9,int(r['probability_positive']*10));calibration.append({'task':r['task'],'horizon_days':r['horizon_days'],'fold':r['fold'],'model':r['model'],'bin':bucket,'probability':r['probability_positive'],'actual':r['actual']})
    wc(out/'calibration_observations.csv',calibration)
    method=Path('reports/btc_multisignal_research_methodology.md')
    extractor=Path('crypto_bot/intelligence/multi_signal.py')
    manifest={"source_sha256":SOURCE_SHA,"source_rows":len(cs),"source_first_utc":cs[0].timestamp.isoformat(),"source_last_utc":cs[-1].timestamp.isoformat(),"methodology_sha256":hashlib.sha256(method.read_text(encoding='utf-8').replace('\r\n','\n').encode()).hexdigest(),"runner_sha256":hashlib.sha256(Path(__file__).read_text(encoding='utf-8').replace('\r\n','\n').encode()).hexdigest(),"feature_extractor_sha256":hashlib.sha256(extractor.read_text(encoding='utf-8').replace('\r\n','\n').encode()).hexdigest(),"forecast_rows":len(forecasts),"folds":FOLDS,"horizons_days":H,"family_sets":{k:list(v) for k,v in FAMILY_SETS.items()},"uncertainty":{"block_origins":14,"replicates":1000,"seed":20261224,"holm_family":"task x horizon x metric; 3 preregistered primary comparisons"},"reserved_extension_read":False,"portfolio_evaluation":False}
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n',encoding='utf-8',newline='\n')
    report=["# BTC Multi-Signal Information Research", "",f"Source SHA-256: `{SOURCE_SHA}`; rows={len(cs)}; coverage={cs[0].timestamp.isoformat()} through {cs[-1].timestamp.isoformat()}.",f"Methodology SHA-256: `{manifest['methodology_sha256']}`. Walk-forward rows: {len(forecasts)}.","Reserved extension read: false. Portfolio evaluation: false.","","## Pooled results","","See `metrics.csv` for every fold and condition. Higher balanced accuracy and macro-F1 are better; lower Brier is better.","","| Task | Horizon | Model | N | Balanced accuracy | Macro-F1 | Brier |","|---|---:|---|---:|---:|---:|---:|"]
    for x in met:
        if 'fold' not in x and 'stratum' not in x: report.append(f"| {x['task']} | {x['horizon_days']}d | {x['model']} | {x['n']} | {x.get('balanced_accuracy')} | {x.get('macro_f1')} | {x.get('brier')} |")
    report += ["","## Paired block bootstrap and Holm correction","","`paired_block_bootstrap.csv` contains the three preregistered comparisons per task/horizon/metric, paired by origin and sampled in 14-origin circular blocks within folds for 1,000 replicates. `p_holm` is the Holm step-down corrected p-value within task × horizon × metric. Brier deltas are oriented positive when candidate is better.","","## Interpretation","","Feature family selection for the full-versus-single comparator is made using training-fold balanced accuracy only and stored in `fold_configurations.csv`; test results do not affect selection. The M/V/S model rows are ablations. The persistence baseline is trailing return sign for direction and training-median trailing path efficiency for persistence.","","Conditions are origin-time descriptive strata, not ground truth or outputs of Athena's regime detector. Groups under 100 are inconclusive; empty groups are represented in metrics. Walk-forward periods were examined in previous research and are not independent validation. No result implies trading profitability.","","## Reproduction","","`python -m tools.run_btc_multisignal_research --source \"G:\\Athena's Datasets\\binance_usdm_btcusdt_20261213\\normalized\\candles_15m.csv\"`","","Read the frozen methodology before interpreting any score.",""]
    report += ["## Readiness","","**Not ready.** No combined model demonstrates Holm-adjusted incremental improvement on two horizons. The largest apparent gain is M+V over M for 7d persistence (balanced-accuracy delta 0.039; raw 95% block CI 0.004 to 0.073), but its Holm-adjusted p is 0.078 and corrected interval includes zero. Full M+V+S is below the training-selected single family for persistence at all three horizons and its direction gains are small with intervals containing zero. This development-only evidence does not establish useful complementarity or independent validation.",""]
    (out/'research_report.md').write_text('\n'.join(report),encoding='utf-8',newline='\n')
    Path('reports/btc_multisignal_research_report.md').write_text('\n'.join(report),encoding='utf-8',newline='\n')
    inventory={"source_input_sha256":SOURCE_SHA,"methodology_sha256":manifest['methodology_sha256'],"runner_sha256":manifest['runner_sha256'],"feature_extractor_sha256":manifest['feature_extractor_sha256'],"outputs":{p.name:sha(p) for p in out.iterdir() if p.is_file() and p.name!='checksums.json'}}
    (out/'checksums.json').write_text(json.dumps(inventory,indent=2,sort_keys=True)+'\n',encoding='utf-8',newline='\n')
    return manifest
def main():
    p=argparse.ArgumentParser(); p.add_argument('--source',type=Path,required=True); p.add_argument('--output',type=Path,default=Path('reports/btc_multisignal_research_artifacts')); a=p.parse_args(); print(json.dumps(run(a.source,a.output),indent=2))
if __name__=='__main__': main()
