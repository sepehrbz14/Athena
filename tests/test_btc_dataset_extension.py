import csv,hashlib,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parents[1]/'tools'))
from validate_btc_dataset_extension import validate

FIELDS=['open_time_ms','open','high','low','close','volume','close_time_ms','quote_volume','trade_count','taker_buy_base_volume','taker_buy_quote_volume']
def package(root,stamps):
 (root/'normalized').mkdir(parents=True);p=root/'normalized'/'candles_15m.csv'
 with p.open('w',newline='',encoding='utf-8') as f:
  w=csv.DictWriter(f,fieldnames=FIELDS,lineterminator='\n');w.writeheader()
  for t in stamps:w.writerow(dict(zip(FIELDS,[t,'100','101','99','100','1',t+899999,'100','2','.5','50'])))
 (root/'checksums.sha256').write_text(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  normalized/candles_15m.csv\n",encoding='utf-8')

class BTCDataExtensionTests(unittest.TestCase):
 def test_contiguous_boundary_and_checksum_are_accepted(self):
  with tempfile.TemporaryDirectory() as temp:
   r=Path(temp);old=r/'old';new=r/'new';package(old,[0,900000]);package(new,[1800000,2700000]);result=validate(old,new)
   self.assertEqual(result['boundary_delta_ms'],900000);self.assertEqual(result['overlap_rows'],0)
 def test_boundary_gap_is_rejected(self):
  with tempfile.TemporaryDirectory() as temp:
   r=Path(temp);old=r/'old';new=r/'new';package(old,[0,900000]);package(new,[2700000,3600000])
   with self.assertRaisesRegex(ValueError,'boundary'):validate(old,new)
 def test_corrupted_package_checksum_is_rejected(self):
  with tempfile.TemporaryDirectory() as temp:
   r=Path(temp);old=r/'old';new=r/'new';package(old,[0,900000]);package(new,[1800000,2700000]);(new/'checksums.sha256').write_text('0'*64+'  normalized/candles_15m.csv\n')
   with self.assertRaisesRegex(ValueError,'checksum'):validate(old,new)

if __name__=='__main__':unittest.main()
