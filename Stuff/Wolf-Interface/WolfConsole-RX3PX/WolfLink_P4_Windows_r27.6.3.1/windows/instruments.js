'use strict';
// Cosmetic layouts only. Reuse the original controls, CAT handlers and TX hold/release.
window.wolfInstruments=(()=>{
 const by=id=>document.getElementById(id),root=document.documentElement,select=by('panelLayout');
 const layouts=['classic','compact','digital','hybrid'];
 const sizeSpecs={ui_pan_height:[154,140,500,['spectrum','liveIQ']],ui_ft_height:[154,90,500,['ftRows']],ui_af_height:[120,95,400,['audioFFT']]};
 let sizes=Object.fromEntries(Object.entries(sizeSpecs).map(([k,a])=>[k,a[0]])),drag=null;const grips=[];let current='',pending=null,linkState='',audioState=null,audioDetail='',lastLive=false,lastV=[];
 const quick=by('hybridButtons'),origins=new Map();
 const moved=['swPA','swGC','swNB','swNR','swNT','swFS','swLK','copy','split','antenna','tune','ptt','rx'];
 for(const id of moved){const n=id==='antenna'?by(id).closest('.antennaBox'):by(id);const marker=document.createComment('instrument origin '+id);n.before(marker);origins.set(id,[n,marker]);}
 const proxies={};
 for(const [id,label] of [['digitalFT8','FT8'],['digitalFT4','FT4'],['digitalFT2','FT2'],['autoCQ','AUTO CQ']]){
  const b=document.createElement('button');b.type='button';b.textContent=label;b.id='quick'+id;b.onclick=()=>{const src=by(id);if(!b.disabled&&src&&!src.disabled)src.click()};proxies[id]=b;quick.append(b);
 }
 const cells={};for(const id of ['linearSignal','linearSWRTrack']){cells[id]=Array.from({length:30},(_,i)=>{const a=document.createElement('span');if(i>=18)a.className='over';by(id).append(a);return a})}
 function scale(id,labels){const n=by(id),v=labels.join('|');if(n.dataset.labels===v)return;n.dataset.labels=v;n.replaceChildren(...labels.map(x=>{const s=document.createElement('span');s.textContent=x;return s}));}
 function level(id,n){const count=n===null?0:Math.round(Math.max(0,Math.min(1,n))*30);const c=cells[id];for(let i=0;i<c.length;i++)c[i].classList.toggle('lit',i<count);}
 function meter(value,base,tx,swr,cal){if(current!=='digital')return;by('linearSignal').dataset.tx=tx?'1':'0';scale('linearScale',tx?['0','20','40','60','80','100 W']:['S1','3','5','7','9','+20','+40','+60']);level('linearSignal',value===null?null:tx?value/100:(value<=base?9+(value-base)/6:9+(value-base)/10)/15);by('linearSWR').hidden=!tx;scale('linearSWRScale',cal?['SWR','1','1.5','2','3','5']:['SWR CAT','0','7.5','15','22.5','30']);level('linearSWRTrack',tx?swr:null);by('linearMeter').setAttribute('aria-label',`${by('meterTitle').textContent} ${value??'—'} ${by('meterUnit').textContent}${tx?' '+by('swrReadout').textContent:''}`)}
 function txSafe(){return !held && !(state?.online&&(state.v?.[7]!==0||state.v?.[8]!==0||state.held))}
 function guard(){return !document.hidden && txSafe()}
 function apply(value){value=layouts.includes(value)?value:'hybrid';if(current&&value!==current&&!txSafe()){pending=value;select.value=current;return}pending=null;select.value=value;if(value===current)return;current=value;root.dataset.panelLayout=value;
  const hybrid=value==='hybrid',digital=value==='digital';by('hybridQuick').hidden=!hybrid;by('digitalStatus').hidden=!digital;by('dial').toggleAttribute('hidden',digital);by('dial').setAttribute('preserveAspectRatio',value==='classic'?'xMidYMid meet':'none');by('linearMeter').hidden=!digital;
  if(hybrid){for(const [id,[n]] of origins){quick.append(n);if(id==='split')for(const b of Object.values(proxies))quick.append(b)}}
  else for(const [n,marker] of origins.values())marker.after(n);
  for(let i=0;i<2;i++)by('vfoMeta'+i).hidden=value==='classic';
  by(digital?'digitalStatus':'hybridQuick').append(by('instrumentStatus'));
  if(drag){drag=null;}applySizes();refresh();updateMeter();
 }
 select.onchange=()=>{const value=select.value;select.value=current||'hybrid';if(!guard()||!bridge)return;bridge.proPreference('panel_layout',value)};
 function actualSize(key){return current==='classic'?sizeSpecs[key][0]:sizes[key]}
 function applySizes(){for(const [key,[def,lo,hi,ids]] of Object.entries(sizeSpecs)){const n=actualSize(key);for(const id of ids){const el=by(id),h=n+'px';if(el.style.height!==h)el.style.height=h}for(const g of grips.filter(g=>g.key===key)){g.el.setAttribute('aria-valuenow',String(n));g.el.title=tr('Изменить высоту')+' · '+n+' px';g.el.hidden=current==='classic'||g.target.hidden}}}
 function setSize(key,n,commit){const [def,lo,hi]=sizeSpecs[key];sizes[key]=Math.max(lo,Math.min(hi,Math.round(n)));applySizes();if(commit){window.wolfPan?.redraw();bridge?.viewValue(key,sizes[key])}}
 function setPrefs(value,incoming){if(incoming&&typeof incoming==='object'){for(const [key,[def,lo,hi]] of Object.entries(sizeSpecs)){const n=incoming[key];if(Number.isInteger(n)&&n>=lo&&n<=hi)sizes[key]=n;}if(!drag)applySizes()}apply(value)}
 for(const [key,[def,lo,hi,ids]] of Object.entries(sizeSpecs))for(const id of ids){const target=by(id),after=id==='liveIQ'?by('iqWrap'):target,el=document.createElement('div');el.className='plot-resize-grip';el.tabIndex=0;el.setAttribute('role','slider');el.setAttribute('aria-orientation','vertical');el.setAttribute('aria-label',tr('Изменить высоту'));el.setAttribute('aria-valuemin',String(lo));el.setAttribute('aria-valuemax',String(hi));after.after(el);grips.push({el,target,key});
   el.onpointerdown=e=>{if(e.button!==0||!guard()||current==='classic')return;e.preventDefault();el.setPointerCapture(e.pointerId);drag={el,key,start:e.clientY,value:sizes[key],pointer:e.pointerId}};
   el.onpointermove=e=>{if(drag?.el!==el||!guard())return;setSize(key,drag.value+e.clientY-drag.start,false)};
   el.onpointerup=e=>{if(drag?.el!==el)return;const d=drag;drag=null;if(guard())setSize(key,sizes[key],true);else setSize(key,d.value,false)};
   el.onpointercancel=el.onlostpointercapture=()=>{if(drag?.el===el){const d=drag;drag=null;setSize(key,d.value,false)}};
   el.onkeydown=e=>{if(!guard()||current==='classic')return;const n={ArrowUp:-10,ArrowDown:10,PageUp:-50,PageDown:50}[e.key];if(n!==undefined){e.preventDefault();setSize(key,sizes[key]+n,true)}};
   new MutationObserver(()=>{el.hidden=current==='classic'||target.hidden}).observe(target,{attributes:true,attributeFilter:['hidden']});
 }
 function info(id,label,ok=null){text(id,label);const el=by(id);el.classList.toggle('good',ok===true);el.classList.toggle('bad',ok===false)}
 function utc(){text('instUTC','UTC '+new Date().toISOString().slice(11,19))}
 function status(){if(current!=='digital'&&current!=='hybrid')return;info('instP4',linkState==='up'?'P4 ONLINE':linkState==='pending'?'P4 …':'P4 —',linkState==='up'?true:null);info('instI2C',lastLive?'I²C OK':'I²C —',lastLive?true:null);info('instAudio',audioState===null?'AF —':audioState?'AF ON':'AF OFF',audioState===true?true:null);by('instAudio').title=audioDetail;const raw=known('AN'),ant=raw!==null&&/^[0-3]$/.test(raw)?Number(raw)+1:null;info('instAnt','ANT '+(ant??'—'));utc()}
 function refresh(){if(current==='classic'||!current)return;const v=lastV;for(let i=0;i<2;i++){const hz=v[2+i],b=bands.find(x=>Number.isFinite(hz)&&hz>=x[2]&&hz<=x[3]),isActive=v[1]===i,step=by('step').selectedOptions[0]?.textContent||'—',filter=isActive?known('FW'):null;let values=[b?.[0]||'—'];if(isActive)values.push('STEP '+step);if(filter!==null&&/^\d+$/.test(filter))values.push('BW '+filter+' Hz');if(isActive&&v[4+i]===2){const speed=known('KS');if(speed!==null&&/^\d+$/.test(speed))values.push('CW '+speed+' WPM')}text('vfoMeta'+i,values.join(' · '))}status();refreshQuick()}
 function refreshQuick(){if(current!=='hybrid')return;const m=lastV[4+lastV[1]],digital=[9,10,13].includes(m);for(const [id,b] of Object.entries(proxies)){const src=by(id),visible=id==='autoCQ'?!!src.getClientRects().length:digital;b.hidden=!visible;b.disabled=!lastLive||src.disabled||lastV[7]!==0||lastV[8]!==0;b.setAttribute('aria-pressed',String(src.getAttribute('aria-pressed')==='true'||src.classList.contains('on')));}}
 // Digital decoder visibility/state is updated asynchronously by analysis.js.
 const obs=new MutationObserver(refreshQuick);for(const id of ['ftControls','analysisPlot','autoCQ','digitalFT8','digitalFT4','digitalFT2'])obs.observe(by(id),{attributes:true,attributeFilter:['hidden','disabled','class','aria-pressed']});
 setInterval(()=>{if(current==='hybrid'||current==='digital')utc()},1000);
 apply('hybrid');
 return {prefs:setPrefs,meter,refresh,telemetry(live,v){lastLive=live;lastV=v;if(pending&&txSafe())apply(pending);refresh()},link(s){linkState=s;status()},audio(on,detail){audioState=on;audioDetail=detail;status()}};
})();
