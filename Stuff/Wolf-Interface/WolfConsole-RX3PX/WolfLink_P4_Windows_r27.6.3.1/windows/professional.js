'use strict';
// Cosmetics and read-only spot metadata; all tuning uses the existing safe tuneSpot path.
window.wolfPro=(()=>{
 const by=id=>document.getElementById(id),fixed=['overview','audioPlot','groups','stationPanel'],flex=['webSkimmers','dxPanel','proContest'],keys=[...fixed,...flex];
 const layouts=Object.fromEntries(['station','classic','dx','digital','contest'].map(name=>[name,{order:name==='contest'?[...fixed,'proContest','webSkimmers','dxPanel']:keys,half:[]}]));
 const names={webSkimmers:'Web Skimmers',dxPanel:'Telnet DX',proContest:'LOG / SESSION'};
 const themes=[['classic','WOLF Classic'],['aurora','Северное сияние'],['cyan','Неон · голубой'],['light','Светлый · Windows'],['titanium','Titanium Pro'],['aurora_pro','Aurora Pro'],['gold','Midnight Gold'],['military','Military Green'],['ice_white','Ice White'],['violet','Cyber Violet'],['carbon','Carbon Pro'],['champagne','Champagne Gold'],['arctic','Arctic Glass'],['ocean','Deep Ocean'],['copper','Copper Studio'],['mono','Monochrome']];
 const worked={worked:['WORKED · на диапазоне','#8da4ad'],worked_call:['WORKED CALL','#a9b5b9'],new_call:['NEW CALL','#6ade9e'],new_band:['NEW BAND','#75baff'],new_dxcc:['NEW DXCC · оценка','#f3c970'],unknown:['DXCC / LOG неизвестен','#9baab5']};
 let pendingRender=false, lastActivity='',lastContest='',lastLegend='',lastDetails='',prefsData={workspace:'classic',profiles:layouts,color:'source'},editing=false,profileSignature='',lastFeed='',data={},hoverTimer=0,hoverKey='',dragged='',currentSpot=null,hoverEvent=null;
 const el=(tag,cls,text)=>{const a=document.createElement(tag);if(cls)a.className=cls;if(text!=null)a.textContent=text;return a};
 function valid(p){return p&&Array.isArray(p.order)&&p.order.length===keys.length&&keys.every(k=>p.order.includes(k))&&Array.isArray(p.half)}
 function layout(){const p=prefsData.profiles?.[prefsData.workspace];const q=valid(p)?p:layouts[prefsData.workspace]||layouts.classic;return {order:[...fixed,...q.order.filter(k=>flex.includes(k))],half:q.half.filter(k=>flex.includes(k))}}
 function canEdit(){return !window.plotsPaused && !document.hidden && !(typeof state!=='undefined'&&state?.online&&(state.v?.[7]!==0||state.v?.[8]!==0)) && !(typeof held!=='undefined'&&held)}
 function save(key,value){profileSignature='';if(typeof bridge!=='undefined'&&bridge?.proPreference)bridge.proPreference(key,value)}
 function selectWorkspace(name){if(!canEdit()||!layouts[name])return;leave();prefsData={...prefsData,workspace:name};applyLayout();save('workspace',name)}
 function mutate(fn){if(!editing||!canEdit())return;const l=layout(),p={order:l.order.slice(),half:l.half.slice()};fn(p);prefsData.profiles={...prefsData.profiles,[prefsData.workspace]:p};applyLayout();save('layout',JSON.stringify({workspace:prefsData.workspace,profile:p}))}
 function move(k,dir){mutate(p=>{const i=p.order.indexOf(k),j=i+dir;if(j>=fixed.length&&j<p.order.length)[p.order[i],p.order[j]]=[p.order[j],p.order[i]]})}
 function resize(k){mutate(p=>{p.half=p.half.includes(k)?p.half.filter(x=>x!==k):[...p.half,k]})}
 function applyLayout(){
  const p=layout(),name=prefsData.workspace,root=by('proShell');root.classList.toggle('pro-grid',editing||name!=='classic'||p.half.length>0||p.order.join('|')!==keys.join('|'));root.dataset.workspace=name;by('stationTools').hidden=name!=='station'&&!['map','tracker','rank'].some(k=>prefsData.features?.[k]);
  by('proContest').hidden=(name!=='contest'||prefsData.features?.enabled===false)&&!editing;
  // The radio core is always full width and in the same order. Only optional
  // panels below DX NETWORK may be reordered or made half width.
  const positions={proToolbar:0,stationTools:1,bands:3,overview:4,audioPlot:5,groups:6,controlStrip:8,stationPanel:9,station_map:10,station_tracker:11,station_rank:12};
  for(const [i,n] of [...root.children].entries())n.style.order=n.classList.contains('rxgrid')?2:positions[n.id]??(flex.includes(n.id)?20+p.order.indexOf(n.id):100+i);
  for(const k of keys){const node=by(k);if(!node)continue;node.classList.toggle('pro-half',flex.includes(k)&&p.half.includes(k));const bar=node.querySelector(':scope > .pro-editbar');if(bar){bar.hidden=!editing;bar.querySelector('[data-size]').textContent=p.half.includes(k)?'½ ширины':'Вся ширина'}}
  for(const b of by('proWorkspace').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.workspace===name));
  by('proEdit').setAttribute('aria-pressed',String(editing));by('proEdit').textContent=editing?'Готово':'Компоновка ⚙';by('proReset').hidden=!editing;
  if(typeof renderStationTable==='function')renderStationTable();window.wolfPan?.redraw();renderData();
 }
 function init(){
  for(const [k,n] of themes)by('proTheme').add(new Option(n,k));
  by('proTheme').onchange=e=>{if(canEdit())save('theme',e.target.value)};
  for(const b of by('proWorkspace').querySelectorAll('button'))b.onclick=()=>selectWorkspace(b.dataset.workspace);
  by('proEdit').title='Основные панели зафиксированы; редактируются только дополнительные блоки ниже DX NETWORK';by('proEdit').onclick=()=>{if(canEdit()){editing=!editing;applyLayout()}};
  const reset=el('button','','Сброс профиля');reset.id='proReset';reset.hidden=true;by('proEdit').after(reset);reset.onclick=()=>mutate(p=>{p.order=layouts[prefsData.workspace].order.slice();p.half=layouts[prefsData.workspace].half.slice()});
  by('proColor').onchange=e=>{if(canEdit()){prefsData.color=e.target.value;refreshColors();save('color',e.target.value)}};
  by('proLog').onclick=()=>{if(typeof bridge!=='undefined')bridge?.logbook()};
  for(const k of flex){const node=by(k);const bar=el('div','pro-editbar');bar.hidden=true;bar.draggable=true;bar.append(el('strong','',names[k]));
   for(const [label,fn] of [['↑',()=>move(k,-1)],['↓',()=>move(k,1)],['Вся ширина',()=>resize(k)]]){const b=el('button','',label);b.type='button';b.onclick=e=>{e.preventDefault();e.stopPropagation();fn()};if(label==='Вся ширина')b.dataset.size='1';bar.append(b)}
   // Details summary stays first; overview/groups controls remain unchanged.
   if(node.tagName==='DETAILS')node.querySelector('summary').after(bar);else node.prepend(bar);
   bar.ondragstart=e=>{if(!editing||!canEdit()){e.preventDefault();return}dragged=k;e.dataTransfer.setData('text/plain',k);e.dataTransfer.effectAllowed='move'};bar.ondragend=()=>{dragged='';document.querySelectorAll('.pro-dragover').forEach(n=>n.classList.remove('pro-dragover'))};
   node.ondragover=e=>{if(editing&&dragged&&dragged!==k){e.preventDefault();node.classList.add('pro-dragover')}};node.ondragleave=()=>node.classList.remove('pro-dragover');node.ondrop=e=>{if(!editing||!flex.includes(dragged))return;e.preventDefault();node.classList.remove('pro-dragover');const from=dragged;dragged='';mutate(p=>{p.order.splice(p.order.indexOf(from),1);p.order.splice(p.order.indexOf(k),0,from)})};
  }
  applyLayout();
 }
 function details(r){return data.details?.[`${r.call}|${r.hz}`]||{worked:'unknown',grid:r.grid||'',dxcc:r.sender_dxcc||''}}
 function summary(r){if(prefsData.features?.enabled===false||!data.details)return '';const d=details(r);return [d.country,d.entity?`DXCC ${d.entity}`:d.dxcc?`DXCC ${d.dxcc}`:'',worked[d.worked]?.[0],d.grid,d.km!=null?`${d.km} km`:null,d.bearing!=null?`${d.bearing}°`:null].filter(Boolean).join(' · ')}
 function color(r){if(prefsData.features?.enabled===false)return null;if(prefsData.color!=='worked')return null;const k=details(r).worked;return worked[k]?.[1]||worked.unknown[1]}
 function refreshColors(){if(document.hidden||window.plotsPaused){pendingRender=true;return;}by('proColor').value=prefsData.color;const legend=by('proLegend');legend.hidden=prefsData.color!=='worked'||prefsData.features?.enabled===false;const sig=prefsData.color+'|'+document.documentElement.dataset.theme;if(sig!==lastLegend){lastLegend=sig;legend.replaceChildren(...Object.entries(worked).map(([k,[label,c]])=>{const s=el('span','',label),i=el('i');i.style.setProperty('--badge-color',color({call:'',hz:0})&&['light','ice_white','arctic'].includes(document.documentElement.dataset.theme)?({worked:'#526875',worked_call:'#526875',new_call:'#16784b',new_band:'#1b61a0',new_dxcc:'#946001',unknown:'#66727d'})[k]:c);s.prepend(i);return s}));}
  // Increment marker geometry generation and invalidate table without re-running FFT.
  if(typeof stationRevision!=='undefined')stationRevision++;by('stationRows').dataset.rows='';if(typeof renderStationTable==='function')renderStationTable();window.wolfPan?.redraw();
 }
 function renderData(){
  if(document.hidden||window.plotsPaused){pendingRender=true;return;}pendingRender=false;window.wolfStation?.feed(data.station);
  by('proDxStatus').textContent=[data.status,data.country_status,data.unresolved?`${data.unresolved} QSO без DXCC`:null].filter(Boolean).join(' · ');
  const available=prefsData.features?.enabled!==false&&Array.isArray(data.activity),rows=available?data.activity:[],max=Math.max(1,...rows.map(r=>r.count));
  const aSig=JSON.stringify([available,rows]);if(aSig!==lastActivity){lastActivity=aSig;
   by('bands').querySelectorAll('button[data-lo]').forEach(b=>{const name=b.querySelector('.band-name').textContent;const r=rows.find(x=>x.hz>=Number(b.dataset.lo)&&x.hz<=Number(b.dataset.hi));const count=r?Math.max(0,Number(r.count)||0):null;b.querySelector('.band-count').textContent=count===null?'—':String(count);b.querySelector('.bar i').style.width=(count===null?0:100*count/max)+'%';b.title=name+' · '+(count===null?'Нет данных активности':count+' уникальных позывных из полученных спотов (не измерение прохождения)');});
  }
  const cSig=JSON.stringify([data.available,data.today,data.hour,data.qsos,data.entities,data.recent,data.status]);if(!by('proContest').hidden&&cSig!==lastContest){lastContest=cSig;
  by('proKpis').replaceChildren(...[['QSO сегодня UTC',data.available?data.today:'—'],['QSO за 60 мин',data.available?data.hour:'—'],['Всего QSO',data.available?data.qsos:'—'],['DXCC · оценка',data.available?data.entities:'—']].map(([n,v])=>{const k=el('div','pro-kpi');k.append(el('b','',v),el('small','',n));return k}));
  by('proRecent').replaceChildren(...(data.recent||[]).map(([t,c,b,m])=>{const row=el('div','pro-recent');for(const v of [new Date(t*1000).toISOString().slice(11,16)+'Z',c,b,m])row.append(el('span','',v));return row}));by('proLogStatus').textContent=data.status||'ADIF · индексирование…';}
 }
 function showCard(r,e){const box=by('proCallCard'),d=details(r);box.replaceChildren();const head=el('div','pro-call-head'),label=el('div');label.append(el('strong','',r.call),el('small','',d.country||'Страна не определена'));head.append(label);
  if(d.bearing!=null){const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');svg.setAttribute('viewBox','0 0 60 60');svg.setAttribute('class','pro-compass');const circle=document.createElementNS(ns,'circle');circle.setAttribute('cx','30');circle.setAttribute('cy','30');circle.setAttribute('r','22');svg.append(circle);const arrow=document.createElementNS(ns,'path');arrow.setAttribute('d','M30 9 L24 36 L30 31 L36 36 Z');arrow.setAttribute('transform',`rotate(${d.bearing} 30 30)`);svg.append(arrow);const north=document.createElementNS(ns,'text');north.setAttribute('x','27');north.setAttribute('y','9');north.textContent='N';svg.append(north);head.append(svg)}
  const g=el('div','pro-call-data');const age=r.utc?Math.max(0,Math.floor(Date.now()/1000-r.utc)):null;
  for(const [k,v] of [['Частота',(r.hz/1000).toFixed(3)+' kHz'],['MODE',r.mode||'—'],['DXCC',d.dxcc||d.entity||'—'],['Локатор',d.grid||'—'],['Расстояние',d.km!=null?d.km+' км':'—'],['Азимут',d.bearing!=null?d.bearing+'°':'—'],['Рапорт',r.snr!=null?r.snr+' dB':'—'],['Возраст',age!=null?age+' с':'—'],['Журнал',worked[d.worked]?.[0]||'—'],['Источник',r.source||'—']]){const c=el('div');c.append(el('small','',k),el('b','',v));g.append(c)}
  box.append(head,g,el('div','pro-call-footer',[d.location,r.comment,'Щелчок — перестройка VFO'].filter(Boolean).join(' · ')));box.hidden=false;const w=box.offsetWidth,h=box.offsetHeight;box.style.left=Math.max(8,Math.min(innerWidth-w-8,e.clientX+16))+'px';box.style.top=Math.max(8,Math.min(innerHeight-h-8,e.clientY+18))+'px';
 }
 function hover(r,e){if(prefsData.features?.enabled===false||!r||!canEdit()||editing)return;const key=r.call+'|'+r.hz;if(key===hoverKey)return;leave();hoverKey=key;currentSpot=r;hoverEvent={clientX:e.clientX,clientY:e.clientY};hoverTimer=setTimeout(()=>{if(canEdit())showCard(r,hoverEvent)},350)}
 function leave(){clearTimeout(hoverTimer);hoverKey='';currentSpot=null;by('proCallCard').hidden=true}
 document.addEventListener('visibilitychange',()=>{leave();if(!document.hidden&&pendingRender){renderData();if(prefsData.color==='worked')refreshColors()}});window.addEventListener('blur',leave);window.addEventListener('scroll',leave,true);
 init();
 return {stationReady(enabled){/* DX NETWORK opens only on user summary click. Feed remains active. */},resume(){window.wolfStation?.resume();if(pendingRender){renderData();if(prefsData.color==='worked')refreshColors()}},prefs(p){by('proTheme').value=p.theme||'classic';const next=p.pro||prefsData,sig=JSON.stringify([next,p.theme]);if(sig!==profileSignature){profileSignature=sig;if(JSON.stringify(next.features)!==JSON.stringify(prefsData.features)){data={...data,station:{}};if(next.features?.enabled!==prefsData.features?.enabled)delete data.activity;lastFeed='';}prefsData=next;window.wolfStation?.prefs(next.features);applyLayout();refreshColors()}},feed(next){const sig=JSON.stringify(next);if(sig===lastFeed)return;lastFeed=sig;data=next||{};renderData();const dSig=JSON.stringify(data.details||{});if(dSig!==lastDetails){lastDetails=dSig;if(prefsData.color==='worked')refreshColors();}if(currentSpot&&hoverEvent&&!by('proCallCard').hidden&&canEdit())showCard(currentSpot,hoverEvent)},summary,color,hover,leave};
})();
