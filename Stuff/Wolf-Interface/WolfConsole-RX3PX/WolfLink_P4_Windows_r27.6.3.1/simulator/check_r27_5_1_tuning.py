"""Actual UI with synthetic delayed ACK/STATE; local PCM/diagnostics. No RF hardware."""
from pathlib import Path
import sys, re, socket, time
root=Path(__file__).resolve().parents[1];m=root/'windows';sys.path.insert(0,str(m))
from cat_commands import TuningStats
from transport import Sound,SAMPLES
log=[];stats=TuningStats(log.append);state=[0,7100000,14200000,1,1,0,0,0,1]
stats.start(1,'dialA','7100100',state,1.);stats.ack(1,202,1.01);assert stats.count==0
state[1]=7100100;stats.observe(state,1.15);assert stats.count==1 and 'ack_ms=10.0 state_ms=150.0' in log[-1]
stats.start(2,'dialB','14201000',state,2.);state[2]=14201000;stats.observe(state,2.05);assert stats.count==1
stats.ack(2,202,2.1);assert stats.count==2 and 'state_ms=50.0' in log[-1]
stats.start(3,'dialA','7100200',state,3.);stats.ack(3,409,3.1);assert stats.failed==1
stats.start(4,'dialA','7100300',state,4.);stats.start(5,'dialA','7100400',state,4.1);assert stats.superseded==1
stats.expire(10.);assert stats.failed==2 and not stats.pending
stats.start(6,'dialA','7100500',state,11.);assert stats.quiet(11.5);stats.cancel();assert not stats.quiet(11.6)
assert 'confirmed=2 min_ms=50.0 avg_ms=100.0 max_ms=150.0' in stats.diagnostic()
print('PASS: ACK acceptance vs confirmed STATE, order, rejection, timeout, superseding, cancellation and timing statistics')
with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
 peer.bind(('127.0.0.1',0));s=Sound(*peer.getsockname(),profile='ultra');s.token=1;s.volume=1
 try:
  for profile,reserve in [('ultra',4),('balanced',8),('stable',16)]:
   s.set_profile(profile);s.queue.clear();s.primed=False;s.tail=b'';s.last_arrival=None
   for i in range(1,101):s.enqueue(SAMPLES.pack(*([i]*80)),i*.005)
   assert len(s.queue)<=reserve+8 and len(s.queue)>reserve
   assert SAMPLES.unpack(s.queue[-1])[0]==100
   assert SAMPLES.unpack(s.queue[0])[0]==101-len(s.queue)
   out=bytearray(160);s.playback(out,80,None,None);assert SAMPLES.unpack(out)[-1]>=101-(reserve+8)
  s.request_retune();s.playback(out,80,None,None);assert not s.queue and not s.primed and s.retune_flushes==1 and s.retune_packets>0 and s.tail==b''
  # The retune affects only playback; TX token/epoch, analysis queue are untouched.
  assert s.token==1 and s.tx_epoch==0
  s.set_profile('adaptive');s.last_arrival=None;s.enqueue(bytes(160),1.);s.enqueue(bytes(160),1.1);assert s.reserve>=21
  for i in range(15000):s.enqueue(bytes(160),1.105+i*.005);s.queue.clear()
  assert s.reserve==4
  assert 'limit_ms=60' in s.diagnostic()
 finally:s.close()
print('PASS: cap old PCM in fixed profiles, latest packets retained, confirmed-retune purge, adaptive shrink and untouched TX epoch')
from playwright.sync_api import sync_playwright
old=(root/'simulator/check_r26_4_panel.py').read_text();mock=old.split("mock='''",1)[1].split("'''",1)[0]
html=(m/'panel.html').read_text().replace('<script src="qrc:///qtwebchannel/qwebchannel.js"></script>','<script>'+mock+'</script>')
html=html.replace('<link rel="stylesheet" href="professional.css">','<style>'+(m/'professional.css').read_text()+'</style>');html=re.sub(r'<script src="([^"]+)"></script>',lambda x:'<script>'+(m/x[1]).read_text().replace('</script','<\\/script')+'</script>',html)
with sync_playwright() as pw:
 browser=pw.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox','--disable-dev-shm-usage']);page=browser.new_page(viewport={'width':1500,'height':1000});page.set_default_timeout(5000);errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.set_content(html);page.wait_for_function("calls.some(x=>x[0]==='sync')")
 page.evaluate("prefs({pan:false,audio:false,step:100});radio(0,1000,0,0);window.confirmFreq=(a,b,active=0,tx=0)=>signals.state(JSON.stringify({online:true,enabled:true,model:'WOLF-TS2000',bus:true,v:[null,active,a,b,1,1,null,tx,0,0],at:2000,m:{},stat:[]}));window.freqCommands=()=>calls.filter(x=>x[0]==='command'&&['dialA','dialB'].includes(x[2]))")
 # Burst coalesces to a single goal in 12ms; display is immediate before ACK.
 page.evaluate('turn(0,1);turn(0,1);turn(0,1)');assert page.locator('#hz0').inner_text()=='14.200.300' and page.locator('#hz0').get_attribute('data-pending') is not None
 page.wait_for_function('freqCommands().length===1');assert page.evaluate('freqCommands()[0].slice(2,4)')==['dialA','14200300']
 page.evaluate('for(let i=0;i<20;i++)turn(0,1)');page.wait_for_timeout(60);assert page.evaluate('freqCommands().length')==1
 assert page.locator('#hz0').inner_text()=='14.202.300'
 page.evaluate("ack(freqCommands()[0][1],202,'FA')");page.wait_for_timeout(40);assert page.evaluate('freqCommands().length')==1
 page.evaluate('confirmFreq(14200300,14201000)');page.wait_for_function('freqCommands().length===2');assert page.evaluate('freqCommands()[1].slice(2,4)')==['dialA','14202300']
 # State can arrive before ACK. Once both received, preview disappears.
 page.evaluate('confirmFreq(14202300,14201000)');page.evaluate("ack(freqCommands()[1][1],202,'FA')");page.wait_for_function("!document.getElementById('hz0').hasAttribute('data-pending')");assert page.locator('#hz0').inner_text()=='14.202.300'
 # Rejected request must restore confirmed readout, not leave false frequency.
 page.evaluate('turn(0,1)');page.wait_for_function('freqCommands().length===3');page.evaluate("ack(freqCommands()[2][1],412,'VFO changed')");page.wait_for_function("!document.getElementById('hz0').hasAttribute('data-pending')");assert page.locator('#hz0').inner_text()=='14.202.300'
 # Switching VFO cancels queued goals. TX blocks tuning; no stale request after release.
 page.evaluate('turn(0,1);confirmFreq(14202300,14201000,1)');page.wait_for_timeout(50);assert page.evaluate('freqCommands().length')==3
 page.evaluate('confirmFreq(14202300,14201000,1,1);turn(1,10)');page.wait_for_timeout(50);assert page.evaluate('freqCommands().length')==3
 page.evaluate('confirmFreq(14202300,14201000,1,0);turn(1,-2)');page.wait_for_function('freqCommands().length===4');assert page.evaluate('freqCommands()[3].slice(2,4)')==['dialB','14200800']
 page.evaluate('turn(1,4);signals.offline()');page.wait_for_timeout(50);assert page.evaluate('freqCommands().length')==4 and not page.locator('#hz1').get_attribute('data-pending')
 assert not errors,errors;browser.close()
print('PASS: real panel, instant preview, single-flight 23 steps in 2 requests, ACK+STATE order, VFO A/B, reject, TX gate and disconnect cancellation')
