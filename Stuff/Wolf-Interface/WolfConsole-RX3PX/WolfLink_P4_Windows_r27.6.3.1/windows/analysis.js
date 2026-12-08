'use strict';
// WOLF USB 2x24/48 kHz -> CoreAudio float32 -> full, contiguous FFT window.
// Each packet is a snapshot, not a fragment to concatenate across GUI ticks.
let iqFFT=null, lastPlot='', lastKind='', averaged=null, identical=0, lastCenter=0, lastRows='', audioFFT=null;
function decodeIQ(data,swap){
 const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0));
 if(!bytes.length||bytes.length%8)throw Error(tr('Неполный блок USB I/Q'));
 const raw=new DataView(bytes.buffer),n=bytes.length/8,i=new Float32Array(n),q=new Float32Array(n);
 let diff=0,energy=0,peak=0;
 for(let k=0;k<n;k++){
   const left=raw.getFloat32(8*k,true),right=raw.getFloat32(8*k+4,true);
   if(!Number.isFinite(left)||!Number.isFinite(right))throw Error(tr('Некорректные отсчёты USB I/Q'));
   i[k]=swap?right:left;q[k]=swap?left:right;
   diff+=Math.abs(left-right);energy+=Math.abs(left)+Math.abs(right);
   peak=Math.max(peak,Math.abs(left),Math.abs(right));
 }
 return {i,q,diff,energy,peak};
}
// Visibility is a local view preference, not a side effect of receiving data.
// Keep an empty I2C map / AF panel available before the first WebChannel frame.
let plotFrame={kind:'none',hasFT:false,digital:false},plotPrefs=[true,false,true];
function refreshPlotVisibility(){
 const el=id=>document.getElementById(id),pan=el('panVisible').checked,usb=el('iqEnabled').checked,af=el('audioVisible').checked;
 if(pan!==plotPrefs[0]||usb!==plotPrefs[1]){plotFrame={...plotFrame,kind:plotFrame.hasFT?'ft':'none'};lastPlot='';lastKind='';}
 if(af!==plotPrefs[2]){audioFFT=null;showAudioSpectrum(null);}
 plotPrefs=[pan,usb,af];
 const iq=pan&&usb&&plotFrame.kind==='iq',ft=plotFrame.hasFT||plotFrame.kind==='ft';
 const bandMap=pan&&!iq,reveal=bandMap&&el('pan').hidden;
 el('pan').hidden=!bandMap;el('analysisPlot').hidden=!iq&&!ft;el('audioPlot').hidden=!af;
 for(const id of ['iqWrap','iqFall','swapLabel','liveIQ','iqAxis'])el(id).hidden=!iq;
 el('ftRows').hidden=!ft;el('ftInfo').hidden=!iq||!ft;
 if(ft&&!iq){const title=tr('Декодирование FT8').replace('FT8',['FT2','FT4'].includes(plotFrame.protocol)?plotFrame.protocol:'FT8');if(el('analysisTitle').textContent!==title)el('analysisTitle').textContent=title;if(el('analysisInfo').textContent!==plotFrame.ftInfo)el('analysisInfo').textContent=plotFrame.ftInfo||'';}
 document.querySelector('.overview').classList.toggle('no-pan',!iq&&!ft&&!plotFrame.digital&&!bandMap);
 if(reveal)window.wolfPan?.redraw();
}
window.refreshPlotVisibility=refreshPlotVisibility;
window.resetPlotFrames=()=>{plotFrame={kind:'none',hasFT:false,digital:false};lastKind='';lastPlot='';audioFFT=null;showAudioSpectrum(null);refreshPlotVisibility();};
function showAnalysis(p){
 const el=id=>document.getElementById(id),iq=p.kind==='iq'&&el('panVisible').checked&&el('iqEnabled').checked,hasFT=Array.isArray(p.rows),ft=p.kind==='ft'||(!iq&&hasFT);
 plotFrame={kind:iq?'iq':ft?'ft':'none',hasFT,digital:!!p.digitalMode,protocol:p.protocol,ftInfo:p.ft_info||p.info||''};
 refreshPlotVisibility();
 const health=el('iqIndicator'),restart=el('iqRestart');
 if(health&&restart&&p.iq_status){const state=p.iq_status.state,info=p.iq_status.info||'';if(health.dataset.state!==state){health.dataset.state=state;health.textContent='IQ '+state;restart.disabled=state==='OFF'}if(health.title!==info)health.title=info;}
 showAudioSpectrum(p.audio);showDigital(p.digitalMode,p.protocol,p.frequencyHints);showWebSkimmers(p);el('ftControls').hidden=!hasFT;el('ftContacts').hidden=!hasFT||!el('ftContacts').children.length||window.qsoCardsEnabled===false;
 showDX(p);
 const kind=iq?'iq':ft?'ft':'none';
 if(lastKind!==kind){lastPlot='';iqFFT=null;averaged=null;identical=0;lastKind=kind}
 if(!iq&&!ft)return;
 el('analysisTitle').textContent=iq?tr('Панорама USB I/Q'):tr('Декодирование FT8').replace('FT8',['FT2','FT4'].includes(p.protocol)?p.protocol:'FT8');
 el('iqFall').hidden=el('swapLabel').hidden=el('liveIQ').hidden=el('iqAxis').hidden=!iq;
 el('ftRows').hidden=!hasFT;el('ftInfo').hidden=!iq||!hasFT;
 if(hasFT){
   const rows=JSON.stringify(p.rows);
   if(lastRows!==rows){
     lastRows=rows;el('ftRows').replaceChildren(...p.rows.map(r=>{
       const b=document.createElement('button');b.type='button';b.style.cssText='display:block;width:100%;text-align:left;margin:3px 0;font:12px monospace';
       b.textContent=r.utc+' UTC  '+(r.snr==null?'?':r.snr)+' dB  '+r.hz+' Hz  '+r.message;
       b.title=tr('Ответить и провести стандартную FT8-связь');b.onclick=()=>bridge?.ftAction('reply',r.id);return b;
     }));el('ftRows').scrollTop=el('ftRows').scrollHeight;
   }
   el('ftInfo').textContent=p.ft_info||'';
 }
 const label=el('analysisInfo'),canvas=el('liveIQ'),fall=el('iqFall');
 if(ft){label.textContent=p.ft_info||p.info||'';return}
 const opts=p.options||{},n=opts.fft||4096;
 el('swapIQ').checked=!!opts.swap;
 if(window.plotsPaused||document.hidden)return;
 const w=Math.max(200,Math.round(canvas.clientWidth)),h=Math.max(140,Math.round(canvas.clientHeight)),fh=Math.max(50,Math.round(fall.clientHeight));
 const visibleSpan=Math.min(p.rate,opts.span||p.rate);
 drawFrequencyAxis(el('iqAxis'),el('iqGrid'),frequencyTicks(p.hz,visibleSpan,w),p.hz,visibleSpan);
 const key=JSON.stringify([p.rate,p.generation,opts]);
 const changed=canvas.width!==w||canvas.height!==h||lastPlot!==key;
 const g=canvas.getContext('2d'),wf=fall.getContext('2d');
 function clear(){
   g.fillStyle='#09131c';g.fillRect(0,0,canvas.width,canvas.height);
   wf.clearRect(0,0,fall.width,fall.height);averaged=null;
 }
 if(changed){
   canvas.width=fall.width=w;canvas.height=h;fall.height=fh;
   lastPlot=key;lastCenter=p.hz;iqFFT=new WolfDSP.Spectrum(n);identical=0;clear();
 }
 if(lastCenter!==p.hz){
   // Keep history aligned to RF while the USB capture keeps running.
   const span=Math.min(p.rate,opts.span||p.rate),shift=Math.round((lastCenter-p.hz)/span*w);
   if(Number.isFinite(shift)&&Math.abs(shift)<w){
     wf.drawImage(fall,shift,0);if(shift>0)wf.clearRect(0,0,shift,fh);else if(shift<0)wf.clearRect(w+shift,0,-shift,fh);
   }else wf.clearRect(0,0,w,fh);
   lastCenter=p.hz;averaged=null;
 }
 if(!p.fresh){label.textContent=p.info;return}
 // A fresh stream with no NEW snapshot leaves the waterfall stationary.
 if(!p.data)return;
 let samples;
 try{
   if(p.format!=='float32le')throw Error(tr('Неизвестный формат USB IQ'));
   samples=decodeIQ(p.data,!!opts.swap);
   if(samples.i.length!==n)throw Error(tr('Неполное окно FFT'));
 }catch(e){clear();label.textContent=e.message;return}
 if(samples.peak<1e-10){clear();label.textContent=tr('USB подключён, отсчёты нулевые. Проверьте источник IQ и приём WOLF.');return}
 identical=samples.diff<samples.energy*.00001?identical+1:0;
 if(identical>=3){clear();label.textContent=tr('Каналы совпадают. Выберите IQ WOLF; для AUDIO WOLF проверьте Dual USB IQ и 2×24 бита.');return}
 iqFFT.push(samples.i,samples.q);
 const db=iqFFT.read(opts.dc!==false);if(!db)return;
 const alpha=Math.max(0,Math.min(.95,(opts.average||0)/100));
 if(!averaged)averaged=new Float32Array(db);
 else for(let k=0;k<n;k++)averaged[k]=alpha*averaged[k]+(1-alpha)*db[k];
 const span=Math.min(p.rate,opts.span||p.rate),floor=opts.floor??-120,ceiling=Math.max(floor+10,opts.ceiling??-40);
 label.textContent=p.info+tr(' · окно ')+(span/1000)+tr(' кГц · dBFS')+
   (p.overflows?tr(' · разрывы USB: ')+p.overflows:'')+(samples.peak>=.9999?tr(' · перегрузка входа'):'');
 g.fillStyle='#09131c';g.fillRect(0,0,w,h);g.font='10px monospace';
 const level=v=>Math.max(0,Math.min(1,(v-floor)/(ceiling-floor)));
 for(let dbm=Math.ceil(floor/20)*20;dbm<=ceiling;dbm+=20){
   const y=4+(1-level(dbm))*(h-10);g.fillStyle='#203745';g.fillRect(0,y,w,1);
   g.fillStyle='#91aeb6';g.fillText(dbm,1,Math.max(10,y-1));
 }
 g.fillStyle='#40625f';g.fillRect(Math.floor(w/2),0,1,h);
 wf.drawImage(fall,0,0,w,fh-1,0,1,w,fh-1);const row=wf.createImageData(w,1);
 const start=(.5-span/(2*p.rate))*n,bins=span/p.rate*n;
 g.beginPath();
 for(let x=0;x<w;x++){
   const a=Math.max(0,Math.floor(start+x*bins/w));
   const b=Math.min(n,Math.max(a+1,Math.floor(start+(x+1)*bins/w)));
   let peak=-160,trace=-160;
   for(let k=a;k<b;k++){peak=Math.max(peak,db[k]);trace=Math.max(trace,averaged[k])}
   const t=Math.pow(level(peak),.6)*Math.max(.5,Math.min(3,(opts.brightness??150)/100));
   const stops=[[12,24,52],[35,105,190],[55,215,225],[245,225,80],[255,252,235]];
   const pos=Math.min(1,t)*4,k=Math.min(3,Math.floor(pos)),f=pos-k;
   row.data.set([...stops[k].map((a,j)=>Math.round(a+(stops[k+1][j]-a)*f)),255],4*x);
   const y=4+(1-level(trace))*(h-10);
   if(x)g.lineTo(x,y);else g.moveTo(x,y);
 }
 wf.putImageData(row,0,0);g.strokeStyle='#80e4da';g.stroke();
}

// A Hann-windowed FFT resolves each simultaneous FT8 carrier. Track its
// instantaneous tone inside the eight-tone band, not the configured base.
function audioPeaks(db,rate,span,floor,tones){
 const step=rate/2048, end=Math.min(1022,Math.floor(span/step));
 const bins=[];
 if(tones?.length){
   for(const base of tones){
     const lo=Math.max(1,Math.floor(base/step)-1),hi=Math.min(end,Math.ceil((base+43.75)/step)+1);
     if(lo>hi)continue;
     let peak=lo;
     for(let k=lo+1;k<=hi;k++)if(db[1024+k]>db[1024+peak])peak=k;
     if(db[1024+peak]>=db[1023+peak]&&db[1024+peak]>=db[1025+peak])bins.push(peak);
   }
 }else{
   const strongest=Math.max(...db.subarray(1025,1025+end));
   for(let k=1;k<=end;k++){
     const n=1024+k;
     if(db[n]>=strongest-32 && db[n]>db[n-1] && db[n]>=db[n+1] &&
        db[n]-Math.max(db[Math.max(1024,n-5)],db[Math.min(2047,n+5)])>8)bins.push(k);
   }
 }
 return [...new Set(bins)].map(k=>{
   const n=1024+k,a=db[n-1],b=db[n],c=db[n+1];
   const offset=Math.max(-.5,Math.min(.5,(a-c)/(2*(a-2*b+c))||0));
   return {hz:(k+offset)*step,level:b-.25*(a-c)*offset+6.0206};
 }).filter(p=>p.level>Math.max(-110,floor)&&p.hz<=span).sort((a,b)=>a.hz-b.hz);
}
function labelAudioPeaks(g,peaks,w,h,span,y){
 const placed=[];
 for(const peak of peaks){
   const x=peak.hz/span*w,py=y(peak.level);
   const label=Math.round(peak.hz)+tr(' Гц')+' '+peak.level.toFixed(1)+' dBFS';
   const width=g.measureText(label).width+8,left=Math.max(0,Math.min(w-width,x-width/2));
   let top=Math.max(0,Math.min(h-15,py-22));
   for(let i=0;i<Math.floor(h/16)&&placed.some(r=>left<r.left+r.width&&r.left<left+width&&Math.abs(top-r.top)<15);i++)top=(top+16)%(h-14);
   g.strokeStyle='#88dbeb';g.beginPath();g.moveTo(x,py);g.lineTo(Math.max(left,Math.min(left+width,x)),top+7);g.stroke();
   g.fillStyle='#102b37';g.fillRect(left,top,width,14);g.fillStyle='#b8f1ff';g.fillText(label,left+4,top+11);
   g.fillRect(x-1,py-1,3,3);placed.push({left,top,width});
 }
}
function showAudioSpectrum(p){
 const el=id=>document.getElementById(id),plot=el('audioFFT');
 el('audioPlot').hidden=!el('audioVisible').checked;if(el('audioPlot').hidden)return;
 if(!p){if(plot.dataset.direction!=='waiting'){plot.getContext('2d').clearRect(0,0,plot.width,plot.height);plot.dataset.direction='waiting';el('afAxis').replaceChildren();}el('afInfo').textContent=tr('Ожидание звука Wi-Fi');return;}
 const direction=p.tx?'TX':'RX';
 el('afInfo').textContent=direction+' · '+(p.fresh?tr('PCM 16 кГц · dBFS'):p.tx?tr('Нет передаваемого звука WolfLink'):tr('Нет свежего звука Wi-Fi'));
 if(!p.fresh||plot.dataset.direction!==direction)plot.getContext('2d').clearRect(0,0,plot.width,plot.height);
 plot.dataset.direction=direction;
 if(!p.fresh||!p.data||window.plotsPaused||document.hidden)return;
 const bytes=Uint8Array.from(atob(p.data),c=>c.charCodeAt(0));if(bytes.length!==4096)return;
 const view=new DataView(bytes.buffer),i=new Float32Array(2048),q=new Float32Array(2048);
 for(let k=0;k<2048;k++)i[k]=view.getInt16(k*2,true)/32768;
 if(!audioFFT)audioFFT=new WolfDSP.Spectrum(2048);audioFFT.push(i,q);const db=audioFFT.read(true);if(!db)return;
 const canvas=el('audioFFT'),w=Math.max(200,Math.round(canvas.clientWidth)),h=Math.max(95,Math.round(canvas.clientHeight));canvas.width=w;canvas.height=h;
 const g=canvas.getContext('2d'),span=Math.max(1000,Math.min(p.rate/2,p.span||8000)),floor=p.floor??-100,ceiling=Math.max(floor+10,p.ceiling??0);
 const y=db=>8+(1-Math.max(0,Math.min(1,(db-floor)/(ceiling-floor))))*(h-16);
 g.fillStyle='#09131c';g.fillRect(0,0,w,h);g.font='10px monospace';
 for(let v=Math.ceil(floor/20)*20;v<=ceiling;v+=20){g.fillStyle='#203745';g.fillRect(0,y(v),w,1);g.fillStyle='#91aeb6';g.fillText(v,2,Math.max(10,y(v)-1))}
 g.beginPath();for(let x=0;x<w;x++){
   const a=1024+Math.floor(x/w*span/p.rate*2048),b=Math.min(2048,Math.max(a+1,1024+Math.floor((x+1)/w*span/p.rate*2048)));let peak=-160;
   for(let k=a;k<b;k++)peak=Math.max(peak,db[k]+6.0206);
   if(x)g.lineTo(x,y(peak));else g.moveTo(x,y(peak));
 }g.strokeStyle='#ffcb78';g.stroke();
 if(p.tx&&p.digital)labelAudioPeaks(g,audioPeaks(db,p.rate,span,floor,p.tones),w,h,span,y);
 const axis=el('afAxis'),axisKey=span+'|'+document.documentElement.lang;
 if(axis.dataset.key!==axisKey){axis.dataset.key=axisKey;axis.replaceChildren(...[0,.25,.5,.75,1].map(f=>{const a=document.createElement('span');a.textContent=(span*f/1000).toFixed(1)+tr(' кГц');return a}));}
}
function showWebSkimmers(p){
 const el=id=>document.getElementById(id),s=p.skimmers,box=el('webSkimmers');
 box.hidden=!s||!s.enabled;if(!s||!s.enabled)return;if(el('webStatus').textContent!==s.info)el('webStatus').textContent=s.info;
 const rows=s.spots||[],key=JSON.stringify(rows),table=el('webRows');
 if(table.dataset.rows!==key){table.dataset.rows=key;table.replaceChildren(...rows.slice(-30).reverse().map(r=>{
   const line=document.createElement('div');line.textContent=new Date(r.utc*1000).toISOString().slice(11,19)+' UTC  '+r.call+' → '+r.receiver+'  '+(r.hz/1000).toFixed(3)+tr(' кГц  ')+r.mode+'  '+(r.snr===-128?'?':r.snr)+' dB  '+(r.grid==='-'?'':r.grid);return line;
 }))}
}
function showDX(p){
 const el=id=>document.getElementById(id),d=p.dx||{},box=el('dxPanel');box.hidden=!d.enabled;
 if(d.enabled){
   if(el('dxStatus').textContent!==d.info)el('dxStatus').textContent=d.info;const rows=d.spots||[],key=JSON.stringify(rows),table=el('dxRows');
   if(table.dataset.rows!==key){table.dataset.rows=key;table.replaceChildren(...rows.slice(-40).reverse().map(r=>{
     const line=document.createElement('div');line.textContent=new Date(r.utc*1000).toISOString().slice(11,19)+' UTC  '+(r.hz/1000).toFixed(3)+tr(' кГц  ')+r.call+'  '+r.mode+'  '+r.comment;return line;
   }))}
 }
 const dx=d.enabled&&d.labels?(d.spots||[]):[],sk=p.skimmers;
 const skimmers=sk?.enabled&&sk.labels?sk.spots:[];
 const inputs=JSON.stringify([stationRevision,dx,skimmers]);
 if(inputs!==lastSpotInputs){
   lastSpotInputs=inputs;markerRevision++;
   window.dxVisibleSpots=mergeSpots(internetSpots,dx,skimmers);
   window.wolfPan?.redraw();
 }
 const rows=window.dxVisibleSpots;
 const layer=el('webMarkers'),span=Math.min(p.rate,p.options?.span||p.rate);
 const visible=!el('iqWrap').hidden&&!el('analysisPlot').hidden;
 const geometry=[p.kind,visible,p.hz,span,layer.clientWidth,markerRevision].join('|');
 if(geometry===lastMarkerLayout)return;
 lastMarkerLayout=geometry;layer.replaceChildren();
 if(p.kind!=='iq'||!visible||!span||!p.hz)return;
 const width=layer.clientWidth,ends=[-Infinity,-Infinity,-Infinity,-Infinity];
 for(const r of rows){
   if(Math.abs(r.hz-p.hz)>span/2)continue;
   const fraction=.5+(r.hz-p.hz)/span,x=fraction*width,tick=document.createElement('span');
   tick.className='spot-tick';tick.dataset.hz=r.hz;tick.style.cssText='position:absolute;top:0;height:68px;width:1px';
   tick.style.background=spotColor(r.source,r);tick.style.left=(fraction*100)+'%';layer.append(tick);
   const label=document.createElement('span');label.textContent=r.call;
   label.title=spotTitle(r);label.onmouseenter=e=>window.wolfPro?.hover(r,e);label.onmouseleave=()=>window.wolfPro?.leave();
   label.style.cssText='position:absolute;background:#182535e8;padding:1px 4px;border-radius:3px;border-left:2px solid currentColor;font:11px monospace;white-space:nowrap;pointer-events:auto';
   label.style.color=spotColor(r.source,r);label.style.cursor='pointer';label.setAttribute('role','button');label.tabIndex=0;
   label.setAttribute('aria-label',r.call+' · '+r.hz+tr(' Гц · Перестроить VFO'));
   label.onclick=e=>{e.stopPropagation();if(!layer.closest('[hidden]'))window.tuneSpot?.(Number(r.hz))};
   label.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();e.stopPropagation();if(!e.repeat&&!layer.closest('[hidden]'))window.tuneSpot?.(Number(r.hz))}};
   layer.append(label);
   const left=Math.max(0,Math.min(x,width-label.offsetWidth)),lane=ends.findIndex(end=>end+3<left);
   if(lane<0){label.remove();continue}
   ends[lane]=left+label.offsetWidth;label.style.left=left+'px';label.style.top=(lane*17)+'px';
 }
}

let internetSpots=[], lastMarkerLayout='', lastSpotInputs='', stationRevision=0, markerRevision=0;
const dxColors={'WOLF':'#a5eb94','DX Summit':'#ffcd79','DXSpider':'#75c6ff','HamQTH':'#b9a8ff','RBN':'#f49c94','PSKReporter':'#67e2dc','Short-Wave':'#e4d58c','DX':'#ffcd79'};
let lastStationTable='',lastStationCards='',stationMerge=true,reportRows=[];
function spotColor(source,row){const c=row&&window.wolfPro?.color(row);if(c)return c;return dxColors[String(source||'').split(' / ')[0]]||'#75dceb'}
function spotTitle(r){return [window.wolfPro?.summary(r),r.call,(r.hz/1000).toFixed(3)+tr(' кГц'),r.mode&&r.mode!=='-'?r.mode:'',r.source,r.wolf_model||r.detail,r.receiver?'RX '+r.receiver:'',r.snr!=null?r.snr+' dB':'',r.utc?new Date(r.utc*1000).toISOString().slice(11,19)+' UTC':'',r.routes?.join(' / '),r.comment].filter(Boolean).join(' · ')}
function renderStationRows(rows,root,reports=false){
 const table=document.createElement('table');table.className='dx-grid';const head=table.createTHead().insertRow();
 for(const name of (reports?['UTC','TX → RX','кГц','MODE','dB / km','GRID']:['UTC','CALL','кГц','MODE','SOURCE','INFO'])){const th=document.createElement('th');th.textContent=name;head.append(th)}
 const body=table.createTBody();
 for(const r of rows.slice(0,60)){
  const trr=body.insertRow(),utc=r.utc?new Date(r.utc*1000).toISOString().slice(11,16):'—';
  const values=reports?[utc,r.call+' → '+(r.receiver||'—'),(r.hz/1000).toFixed(3),r.mode||'—',[r.snr!=null?r.snr+' dB':'',r.distance!=null?r.distance+' km':''].filter(Boolean).join(' · '),[r.grid,r.receiver_grid].filter(Boolean).join(' → ')+([r.sender_dxcc,r.receiver_dxcc].some(Boolean)?' · DXCC '+[r.sender_dxcc,r.receiver_dxcc].join(' → '):'')]:[utc,r.call,(r.hz/1000).toFixed(3),r.mode||'—',(r.sources||[r.source]).join(' / '),r.wolf_model||r.detail||r.comment||''];
  for(let i=0;i<values.length;i++){const td=trr.insertCell();td.textContent=values[i];if(i===1){const btn=document.createElement('button');btn.className='dx-call';btn.textContent=values[i];btn.title=spotTitle(r);btn.onmouseenter=e=>window.wolfPro?.hover(r,e);btn.onmouseleave=()=>window.wolfPro?.leave();btn.style.setProperty('--spot',spotColor(r.source,r));btn.onclick=()=>window.tuneSpot?.(Number(r.hz));td.replaceChildren(btn)}}
 }
 root.replaceChildren(table);
}
function setStations(feed){
 if(feed.pro)window.wolfPro?.feed(feed.pro);
 const next=feed.spots||[],key=JSON.stringify([next,feed.merge]);
 if(key!==lastStationTable){lastStationTable=key;internetSpots=next;stationMerge=feed.merge!==false;stationRevision++;}
 reportRows=feed.reports||[];
 const panel=document.getElementById('stationPanel');panel.hidden=!feed.enabled;window.wolfPro?.stationReady(feed.enabled);
 document.getElementById('stationStatus').textContent=feed.info||'';
 document.getElementById('dxCount').textContent=(feed.band||'—')+' · '+next.length+' SPOTS';
 const cards=feed.sources||[],cardKey=JSON.stringify(cards);
 if(cardKey!==lastStationCards){lastStationCards=cardKey;document.getElementById('dxSources').replaceChildren(...cards.map(r=>{
  const card=document.createElement('div');card.className='dx-source';card.dataset.state=r.state;const source=r.name.startsWith('DX Summit')?'DX Summit':r.name.startsWith('RBN')?'RBN':r.name.startsWith('PSK')?'PSKReporter':r.name.split(' · ')[0];card.style.setProperty('--spot',spotColor(source));const top=document.createElement('div');top.className='dx-source-head';const name=document.createElement('strong');name.textContent=r.name;const state=document.createElement('span');state.textContent=r.state==='ok'?'ONLINE':r.state==='error'?'RETRY':'WAIT';top.append(name,state);const status=document.createElement('small');status.textContent=r.status;const count=document.createElement('b');count.textContent=r.count+' SPOTS';card.title=r.status;card.append(top,count,status);return card;
 }))}
 renderStationTable();
}
function renderStationTable(){
 const panel=document.getElementById('stationPanel');if(!panel.open||panel.hidden||document.hidden)return;
 const report=document.getElementById('dxReportView').checked;
 const filter=document.getElementById('dxSearch').value.trim().toUpperCase();
 const rows=(report?reportRows:internetSpots).filter(r=>!filter||[r.call,r.receiver,r.source,r.mode].some(s=>String(s||'').toUpperCase().includes(filter)));
 const key=JSON.stringify([report,rows.slice(0,60)]);const root=document.getElementById('stationRows');if(root.dataset.rows===key)return;root.dataset.rows=key;renderStationRows(rows,root,report);
}
function mergeSpots(...groups){
 const rows=[];for(const group of groups)for(const r of group||[]){if(!(r.hz>0)||!r.call)continue;rows.push({...r,source:r.source||'Web Skimmers',sources:r.sources||[r.source||'Web Skimmers']})}
 rows.sort((a,b)=>a.hz-b.hz||a.call.localeCompare(b.call));const out=[],last=new Map();
 for(const r of rows){const key=r.call.toUpperCase(),p=last.get(key),mode=r.mode||'-';
  if(stationMerge&&p&&r.hz===p.hz&&(mode==='-'||!p.mode||p.mode==='-'||p.mode===mode)){
   const src=[...new Set([...p.sources,...r.sources])];if((r.utc||0)>(p.utc||0))Object.assign(p,r);p.sources=src;p.source=src.join(' / ');continue;
  }
  const row={...r,low:r.hz,source:r.sources.join(' / ')};out.push(row);last.set(key,row);
 }
 return out.sort((a,b)=>a.hz-b.hz||a.call.localeCompare(b.call));
}
function frequencyTicks(center,span,width){
 if(!(center>0&&span>0&&width>0))return [];
 const ideal=span/Math.max(2,Math.floor(width/85)),power=10**Math.floor(Math.log10(ideal));
 const step=power*([1,2,5,10].find(n=>n*power>=ideal)||10),low=center-span/2,high=center+span/2;
 const ticks=[];
 for(let hz=Math.ceil(low/step)*step;hz<=high;hz+=step)ticks.push(hz);
 return ticks;
}
function drawFrequencyAxis(axis,grid,ticks,center,span){
 const key=center+'|'+span+'|'+ticks.join(',');
 if(axis.dataset.key===key)return;
 axis.dataset.key=key;axis.replaceChildren();if(grid)grid.replaceChildren();
 axis.setAttribute('aria-label',tr('Частота в кГц'));
 for(const hz of ticks){
   const f=.5+(hz-center)/span,at=f*100+'%';
   const label=document.createElement('span');label.dataset.hz=hz;
   label.style.left=at;label.textContent=(hz/1000).toLocaleString(document.documentElement.lang,{useGrouping:false,maximumFractionDigits:3})+tr(' кГц');
   if(f<0.07)label.style.transform='none';else if(f>.93)label.style.transform='translateX(-100%)';
   label.title=hz+tr(' Гц');axis.append(label);
   if(grid){const line=document.createElement('i');line.style.left=at;line.dataset.hz=hz;grid.append(line)}
 }
}

for(const id of ['dxSearch','dxReportView'])document.getElementById(id)?.addEventListener('input',renderStationTable);
document.getElementById('stationPanel')?.addEventListener('toggle',renderStationTable);
document.getElementById('dxOpenSettings')?.addEventListener('click',()=>bridge?.dxSettings());
