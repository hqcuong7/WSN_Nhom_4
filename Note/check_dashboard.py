import candidate as c, tempfile,struct,json,re,subprocess
from unittest.mock import patch
with tempfile.TemporaryDirectory() as tmp:
 s=c.DashboardStore(tmp,20,100,5001,'test',False)
 s.start_new_session('T8',100,True)
 states=[s.snapshot()]
 assert 'T8' in states[0]['presets'] and c.DEFAULT_EXPECTED_M==100
 def feed(buf):s.ingest_packet(c.parse_udp_payload(buf))
 for i in [1,1,2]:
  feed(struct.pack('>BBBBBIIIBHHbI',209,17,16,0,2,123,i,100,4,26000,32000,-85,8500))
 states.append(s.snapshot())
 assert states[-1]['weak_rssi_nodes']==['1.1.1']
 with patch.object(c.time,'time',return_value=c.time.time()+21):
  s.check_offline_watchdog()
  states.append(s.snapshot())
  assert '1.1.1' in states[-1]['offline_nodes'] and not states[-1]['weak_rssi_nodes']
 for i in range(3,101):feed(struct.pack('>BBBBBIIIBHHbI',209,17,16,0,2,123,i,100,4,26000,32000,-61,8500))
 feed(struct.pack('>BBBBBIIIIIIb',225,17,16,0,2,123,100,100,8500,4000,12000,-61))
 states.append(s.snapshot())
 n=next(x for x in states[-1]['nodes'] if x['addr']=='1.1.1')
 print(n['status'],n['rx_unique'],n['pdr_pct'],n['dup_count'],len(s.read_csv_bytes()[1]))
 assert n['rx_unique']==100 and n['pdr_pct']==100 and n['dup_count']==1 and b'GW_SUMMARY' in s.read_log_bytes()[1]
 js=c.INDEX_HTML.split('<script>')[1].split('</script>')[0].split('\npoll();')[0]
 ids=re.findall(' id="([^"]+)"',c.INDEX_HTML)
 harness="""const ctx=new Proxy({},{get:()=>()=>({width:20})});
 const window={devicePixelRatio:1}, document={getElementById:id=>els[id]};
 const els=Object.fromEntries(IDS.map(id=>[id,{open:true,style:{},classList:{add(){},remove(){}},getBoundingClientRect:()=>({width:550,height:260}),getContext:()=>ctx}]));
 """.replace('IDS',json.dumps(ids))
 subprocess.run(['node'],input=(harness+js+'\nfor(const state of '+json.dumps(states)+')renderState(state);console.log("render OK");').encode(),check=True)
