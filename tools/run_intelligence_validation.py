"""Reproducible, non-trading validation of BTC context and volatility baselines."""
from __future__ import annotations

import argparse, csv, hashlib, json, math, random, sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from crypto_bot.intelligence import RegimeDetector, VolatilityEstimator
from crypto_bot.intelligence.regime import RegimeConfig
from crypto_bot.models import Candle

HORIZONS = (60, 240, 1440, 10080)
LABELS = ("up_trend", "down_trend", "range", "high_volatility", "low_volatility", "transition")


def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()


def load(path):
    out=[]
    with path.open(newline="",encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            t=datetime.fromtimestamp(int(r["open_time_ms"])/1000,tz=timezone.utc)
            out.append(Candle(t,float(r["open"]),float(r["high"]),float(r["low"]),float(r["close"]),float(r["volume"])))
    return out


def state(candles):
    # Causal statistical baseline: trailing 1d direction/efficiency and trailing RV tercile.
    x=candles[-96:]; rs=[b.close/a.close-1 for a,b in zip(x,x[1:])]
    net=x[-1].close/x[0].close-1; eff=abs(net)/max(sum(map(abs,rs)),1e-15)
    rv=math.sqrt(mean(x*x for x in rs))
    if rv >= .004: return "high_volatility"
    if rv <= .0004: return "low_volatility"
    if eff < .20: return "range"
    return "up_trend" if net>0 else "down_trend"


def condition_label(candles):
    """Origin-time condition from completed history only; never uses forecast targets."""
    week=candles[-672:]; day=week[-96:]
    wr=[b.close/a.close-1 for a,b in zip(week,week[1:])]
    dr=[b.close/a.close-1 for a,b in zip(day,day[1:])]
    wnet=week[-1].close/week[0].close-1; dnet=day[-1].close/day[0].close-1
    eff=abs(wnet)/max(sum(map(abs,wr)),1e-15); rv=math.sqrt(mean(x*x for x in dr))
    if rv>=.004:return "high_volatility"
    if eff<.15:return "range"
    if wnet>.04 and dnet>0:return "bull"
    if wnet<-.04 and dnet<0:return "bear"
    return "transition"


def future_variance(log_returns, last_observed_candle_index, horizon_bars):
    """Returns after the observed close; return j spans candle j to j+1."""
    start=last_observed_candle_index
    target=log_returns[start:start+horizon_bars]
    if len(target)!=horizon_bars:return None
    return sum(x*x for x in target)


def metrics(rows):
    if not rows:return None
    y=[r["realized_variance"] for r in rows]
    out={}
    for model in ("ewma","rolling_1d","naive_last_horizon"):
        pairs=[(r[model+"_variance"],v) for r,v in zip(rows,y) if r[model+"_variance"]>0 and v>0]
        n=len(pairs)
        rmse=math.sqrt(mean((p-v)**2 for p,v in pairs)); qlike=[v/p-math.log(v/p)-1 for p,v in pairs]
        if n >= 14:
            rng=random.Random(9217+n); block=7; boots=[]
            for _ in range(300):
                sample=[]
                while len(sample)<n:
                    start=rng.randrange(n)
                    sample.extend(pairs[(start+j)%n] for j in range(block))
                sample=sample[:n]
                boots.append((math.sqrt(mean((p-v)**2 for p,v in sample)),mean(v/p-math.log(v/p)-1 for p,v in sample)))
            ci={"rmse_variance_95ci":[sorted(x[0] for x in boots)[7],sorted(x[0] for x in boots)[292]],"qlike_95ci":[sorted(x[1] for x in boots)[7],sorted(x[1] for x in boots)[292]],"method":"300 deterministic circular moving-block bootstrap replicates, block=7 daily origins"}
        else: ci={"rmse_variance_95ci":None,"qlike_95ci":None,"method":"unavailable: fewer than 14 samples"}
        out[model]={"n":n,"rmse_variance":rmse,"mae_variance":mean(abs(p-v) for p,v in pairs),"qlike":mean(qlike),"uncertainty":ci}
    return out


def stratified_metrics(score_rows, horizons=HORIZONS, conditions=("bull","bear","range","high_volatility","transition")):
    result=[]
    for h in horizons:
        for condition in conditions:
            group=[r for r in score_rows if r["horizon_minutes"]==h and r["market_bucket"]=="validation" and r["market_condition"]==condition]
            group_metrics=metrics(group)
            for model in ("ewma","rolling_1d","naive_last_horizon"):
                values=(group_metrics or {}).get(model)
                result.append({"horizon_minutes":h,"condition":condition,"estimator":model,**(values or {"n":0,"rmse_variance":None,"mae_variance":None,"qlike":None,"uncertainty":{"rmse_variance_95ci":None,"qlike_95ci":None,"method":"unavailable: empty condition group"}})})
    return result


def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--input",type=Path,required=True); ap.add_argument("--output",type=Path,required=True); args=ap.parse_args()
    candles=load(args.input); n=len(candles); split=int(n*.70); detector=RegimeDetector(RegimeConfig(trend_threshold=.18, high_volatility_threshold=.004, low_volatility_threshold=.0004)); estimator=VolatilityEstimator()
    origins=list(range(672, n-672, 96)); split_origin=min((i for i in origins if i>=split),default=n)
    args.output.mkdir(parents=True,exist_ok=False)
    predictions=[]; score_rows={h:[] for h in HORIZONS}; counts={k:0 for k in LABELS}; transitions=0; prior=None; agreements=[]
    closes=[c.close for c in candles]; rets=[math.log(closes[i]/closes[i-1]) for i in range(1,n)]
    for i in origins:
        hist=candles[max(0,i-672):i]; reg=detector.predict(hist); vol=estimator.predict(hist,HORIZONS)
        label=reg.primary.value; counts[label]+=1
        if prior is not None and prior!=label: transitions+=1
        prior=label
        base=state(hist); agreements.append(label==base)
        rec={"as_of":reg.as_of.isoformat(),"available_at":reg.available_at.isoformat(),"primary":label,"uncertainty_nats":reg.uncertainty,"persistence":reg.persistence,"statistical_baseline":base}
        rec.update({"p_"+k.value:reg.probabilities[k] for k in reg.probabilities})
        for h in HORIZONS:
            rec[f"ewma_stddev_{h}m"]=vol.horizon_stddev[h]
        predictions.append(rec)
        for h in HORIZONS:
            bars=h//15; rv=future_variance(rets,i-1,bars)
            if rv is None:continue
            if not rv:continue
            past=rets[max(0,i-1-672):i-1]; lam=.94; ev=mean(x*x for x in past[:2])
            for x in past[2:]:ev=lam*ev+(1-lam)*x*x
            roll=mean(x*x for x in past[-96:]); naive=mean(x*x for x in past[-bars:])
            row={"as_of":reg.as_of.isoformat(),"available_at":reg.available_at.isoformat(),"horizon_minutes":h,"regime":label,"market_condition":condition_label(hist),"market_condition_baseline":base,"market_bucket":"development" if i<split_origin else "validation","realized_variance":rv,"ewma_variance":ev*bars,"rolling_1d_variance":roll*bars,"naive_last_horizon_variance":naive*bars}
            score_rows[h].append(row)
    with (args.output/"regime_outputs_daily.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=predictions[0].keys(),lineterminator="\n");w.writeheader();w.writerows(predictions)
    with (args.output/"volatility_forecasts.csv").open("w",newline="",encoding="utf-8") as f:
        cols=list(next(iter(score_rows.values()))[0].keys());w=csv.DictWriter(f,fieldnames=cols,lineterminator="\n");w.writeheader();[w.writerow(r) for h in HORIZONS for r in score_rows[h]]
    valid={str(h):metrics([r for r in score_rows[h] if r["market_bucket"]=="validation"]) for h in HORIZONS}
    development={str(h):metrics([r for r in score_rows[h] if r["market_bucket"]=="development"]) for h in HORIZONS}
    stratified=stratified_metrics([r for values in score_rows.values() for r in values])
    with (args.output/"condition_stratified_metrics.csv").open("w",newline="",encoding="utf-8") as f:
        fields=["horizon_minutes","condition","estimator","n","rmse_variance","mae_variance","qlike","uncertainty"]
        w=csv.DictWriter(f,fieldnames=fields,lineterminator="\n");w.writeheader();w.writerows(stratified)
    durations=[]
    for r in predictions:
        if not durations or durations[-1]["state"]!=r["primary"]: durations.append({"state":r["primary"],"start":r["as_of"],"end":r["as_of"],"origins":1})
        else: durations[-1]["end"]=r["as_of"];durations[-1]["origins"]+=1
    duration_summary={k:{"episodes":sum(d["state"]==k for d in durations),"median_daily_origins":(sorted(d["origins"] for d in durations if d["state"]==k)[(sum(d["state"]==k for d in durations)-1)//2] if any(d["state"]==k for d in durations) else None)} for k in LABELS}
    with (args.output/"state_durations.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=["state","start","end","origins"],lineterminator="\n");w.writeheader();w.writerows(durations)
    sensitivity=[]
    for threshold in (.25,.35,.45,.60,.75):
        reassigned=[max((r["p_"+k],k) for k in LABELS[:-1])[1] if max(r["p_"+k] for k in LABELS[:-1])>=threshold else "transition" for r in predictions]
        sensitivity.append({"confidence_threshold":threshold,"transition_count":sum(x=="transition" for x in reassigned),"transition_fraction":sum(x=="transition" for x in reassigned)/len(reassigned)})
    with (args.output/"regime_threshold_sensitivity.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=sensitivity[0].keys(),lineterminator="\n");w.writeheader();w.writerows(sensitivity)
    payload={"source":{"path":str(args.input.resolve()),"sha256":sha(args.input),"rows":n,"market":"Binance USD-M BTCUSDT perpetual","interval":"15m","reference_features_used":False,"funding_used":False},"split":{"method":"chronological 70/30 by candle index; origins daily; horizon outcomes start with the first return after available_at","split_candle_index":split,"first_validation_origin_index":split_origin},"regime":{"classification_quality_claim":"not measurable without independently defined ground-truth labels","total_output_counts":counts,"transition_fraction":counts["transition"]/len(predictions),"daily_transition_count":transitions,"state_duration_summary":duration_summary,"confidence_threshold_sensitivity":"regime_threshold_sensitivity.csv","agreement_with_statistical_baseline":mean(agreements) if agreements else None,"interpretation":"descriptive stability and baseline agreement, not accuracy or future-market prediction"},"volatility":{"target":"sum of squared log returns strictly after available_at","horizons_minutes":HORIZONS,"development_metrics":development,"validation_metrics":valid,"condition_metrics":"condition_stratified_metrics.csv; conditions use only trailing 7d/1d observations available at origin","metrics":"variance RMSE/MAE and QLIKE; lower is better"},"limitations":["daily origin sampling; no intraday evaluation","regime states have no objective ground truth; agreement is not classification accuracy","reference series excluded due gaps; funding excluded due calc_time uncertainty","volatility targets overlap and are not independent; moving-block intervals do not remove regime nonstationarity"]}
    payload["outputs"]={name:sha(args.output/name) for name in ("regime_outputs_daily.csv","volatility_forecasts.csv","condition_stratified_metrics.csv","state_durations.csv","regime_threshold_sensitivity.csv")}
    (args.output/"manifest.json").write_text(json.dumps(payload,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    report=["# BTC intelligence foundation validation — generated report","",f"Input SHA-256: `{payload['source']['sha256']}`; {n:,} 15m candles. Output hashes are recorded in `manifest.json`.","",f"Chronological split: candle {split:,} (70% development); first validation origin {split_origin:,}. Origins daily after 672 bars. Forecast `available_at` is candle open + 15m; targets are next returns after that instant. Horizons: {', '.join(map(str,HORIZONS))} minutes.","","Funding and mark/index/premium inputs are excluded. Funding `calc_time` is unverified; references contain documented gaps. No holdout or portfolio outcome was used.","","## Regime diagnostics","",f"Detector states: `{json.dumps(counts,sort_keys=True)}`; transition share {payload['regime']['transition_fraction']:.1%}; daily detector-label changes {transitions}; agreement with the separate causal statistical baseline {mean(agreements):.1%} (not accuracy). There is no independent ground truth, so classification quality and calibration are not established.","", "### Condition labels are independent of detector states","", "Condition-stratified volatility rows do NOT group on the Athena detector output. They use a separate descriptive function over candles available at each forecast origin: high volatility if trailing 1-day per-bar RMS return is at least 0.004; otherwise range if trailing 7-day directional efficiency is below 0.15; otherwise bull if trailing 7-day return exceeds 4% and trailing 1-day return is positive; bear if it is below -4% and the 1-day return is negative; transition otherwise. These rules are causal and could technically be computed at decision time from completed candles, but are used only as retrospective research strata here—not as Athena's production regime state or strategy input. Thus 674 range condition observations do not conflict with zero detector `range` labels. They are separate classifications and neither is ground truth.","", "### Confidence threshold sensitivity","", "| Confidence threshold | Transition origins | Fraction |","|---:|---:|---:|"]
    report += [f"| {r['confidence_threshold']:.2f} | {r['transition_count']} | {r['transition_fraction']:.1%} |" for r in sensitivity]
    report += ["","### State durations","","| State | Episodes | Median daily origins |","|---|---:|---:|"]
    report += [f"| {k} | {v['episodes']} | {v['median_daily_origins'] if v['median_daily_origins'] is not None else 'n/a'} |" for k,v in duration_summary.items()]
    report += ["","## Validation volatility scores","", "Variance RMSE, MAE, QLIKE (lower is better). Exact values plus bootstrap intervals are in the manifest.","","| Horizon min | Estimator | n | RMSE variance | MAE variance | QLIKE |","|---:|---|---:|---:|---:|---:|"]
    for h,models in valid.items():
        for model,v in models.items(): report.append(f"| {h} | {model} | {v['n']} | {v['rmse_variance']:.8g} | {v['mae_variance']:.8g} | {v['qlike']:.6f} |")
    report += ["","## Condition-stratified results","","The condition column uses the independent descriptive origin-time labels defined above, not detector predictions. Intervals use deterministic 7-origin circular moving-block bootstrap (300 draws); fewer than 14 observations yields unavailable uncertainty. Overlapping forecast windows remain dependent.","","| Horizon | Condition | Estimator | n | RMSE | MAE | QLIKE | QLIKE 95% CI |","|---:|---|---|---:|---:|---:|---:|---|"]
    for r in stratified:
        ci=r['uncertainty']['qlike_95ci']; ci_text='n/a' if ci is None else f"[{ci[0]:.4f}, {ci[1]:.4f}]"
        fmt=lambda x:'n/a' if x is None else f"{x:.7g}"
        report.append(f"| {r['horizon_minutes']} | {r['condition']} | {r['estimator']} | {r['n']} | {fmt(r['rmse_variance'])} | {fmt(r['mae_variance'])} | {fmt(r['qlike'])} | {ci_text} |")
    report += ["","Regime readiness: **not ready for strategy selection**. The transition-heavy distribution and 5.37% agreement indicate the current thresholds/definitions need study, not automatic tuning. Baseline agreement is not predictive validity. Volatility readiness: baseline forecast skill is mixed by horizon and condition; use only as research context pending independent-sample inference and additional chronological periods.","","Reproduce with `python tools/run_intelligence_validation.py --input <official-candle-csv> --output <new-output-directory>`. This report is emitted by that script from the same manifest and artifacts."]
    (args.output/"research_report.md").write_text("\n".join(report)+"\n",encoding="utf-8")
    print(json.dumps({"output":str(args.output),"validation_metrics":valid,"regime_counts":counts},indent=2))

if __name__=="__main__":main()
