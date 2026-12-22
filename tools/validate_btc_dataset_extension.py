"""Validate post-August BTC candle handoff continuity without merging files."""
from __future__ import annotations
import argparse,csv,hashlib,json
from pathlib import Path

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def records(path):
 out=[]
 with path.open(newline='',encoding='utf-8-sig') as f:
  for row in csv.DictReader(f):
   t=int(row['open_time_ms']); vals=[float(row[k]) for k in ('open','high','low','close','volume','quote_volume','taker_buy_base_volume','taker_buy_quote_volume')];
   if t%900000:raise ValueError(f'unaligned timestamp {t}')
   o,h,l,c,v,q,tb,tq=vals
   if min(o,h,l,c)<=0 or l>min(o,c) or h<max(o,c) or min(v,q,tb,tq)<0 or tb>v+1e-8 or tq>q+1e-6:raise ValueError(f'invalid OHLCV at {t}')
   out.append((t,tuple(vals)))
 if any(b[0]<=a[0] for a,b in zip(out,out[1:])):raise ValueError(f'duplicate/unordered rows in {path}')
 return out
def validate(existing,extension):
 old=records(existing/'normalized'/'candles_15m.csv');new=records(extension/'normalized'/'candles_15m.csv')
 step=900000; old_gaps=sum(max(0,(b[0]-a[0])//step-1) for a,b in zip(old,old[1:]));new_gaps=sum(max(0,(b[0]-a[0])//step-1) for a,b in zip(new,new[1:]))
 boundary=new[0][0]-old[-1][0];
 if boundary!=step:raise ValueError(f'extension boundary is {boundary}ms, expected {step}ms')
 if old_gaps or new_gaps:raise ValueError(f'gaps found old={old_gaps} extension={new_gaps}')
 sums=[]
 for line in (extension/'checksums.sha256').read_text(encoding='utf-8').splitlines():
  digest,rel=line.split('  ',1);p=extension/rel
  if sha(p)!=digest:sums.append(rel)
 if sums:raise ValueError(f'package checksum failures: {sums}')
 return {'existing':{'path':str(existing.resolve()),'rows':len(old),'first_open_ms':old[0][0],'last_open_ms':old[-1][0],'csv_sha256':sha(existing/'normalized'/'candles_15m.csv'),'gaps':old_gaps},'extension':{'path':str(extension.resolve()),'rows':len(new),'first_open_ms':new[0][0],'last_open_ms':new[-1][0],'csv_sha256':sha(extension/'normalized'/'candles_15m.csv'),'gaps':new_gaps},'boundary_delta_ms':boundary,'overlap_rows':0,'package_checksum_failures':0,'compatibility':'continuous exact 15-minute boundary; kept as separate datasets'}
def main():
 p=argparse.ArgumentParser();p.add_argument('--existing',type=Path,required=True);p.add_argument('--extension',type=Path,required=True);a=p.parse_args();r=validate(a.existing,a.extension); gate={'status':'does_not_meet_independent_validation_minimum','verified_extension_months':3,'minimum_required_months':12,'independent_forecasts_run':False,'reason':'Only complete September-November 2026 monthly archives are currently available; December is incomplete and excluded.','compatibility':r}
 (a.extension/'reports'/'compatibility_validation.json').write_text(json.dumps(r,indent=2,sort_keys=True)+'\n',encoding='utf-8');(a.extension/'reports'/'independent_validation_gate.json').write_text(json.dumps(gate,indent=2,sort_keys=True)+'\n',encoding='utf-8')
 with (a.extension/'checksums.sha256').open('w',encoding='utf-8',newline='\n') as f:
  for item in sorted(x for x in a.extension.rglob('*') if x.is_file() and x.name!='checksums.sha256'):
   f.write(f"{sha(item)}  {item.relative_to(a.extension).as_posix()}\n")
 print(json.dumps(gate,indent=2))
if __name__=='__main__':main()
