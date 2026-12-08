'use strict';
// No timer, animation, network fetch or map allocation while disabled.
window.wolfStation=(()=>{
 const by=id=>document.getElementById(id), ns='http://www.w3.org/2000/svg';
 const flags=['map','tracker','rank'], labels={map:'Карта / Grayline',tracker:'DXCC Tracker',rank:'Intelligent DX'}, colors={new_dxcc:'#ffd177',new_band:'#7bc6ff',new_call:'#81efb6',worked:'#9ab0bd',worked_call:'#9ab0bd',unknown:'#b4bfc7'};
 let cfg={enabled:true},data={},sig={},selected=null;
 const elt=(tag,text,cls)=>{let n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};
 const svg=(tag,attrs)=>{let n=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);return n};
 const allowed=k=>cfg.enabled!==false&&cfg[k]===true;
 function canRender(){return !document.hidden&&!window.plotsPaused}
 function canTune(){return cfg.enabled!==false&&canRender()&&typeof window.tuneSpot==='function'}
 function clear(k){const n=by('station_'+k+'_body');n.replaceChildren();delete sig[k];if(k==='map')selected=null}
 function prefs(o){const previous=cfg;cfg=o||{enabled:true};for(const k of flags)if(previous[k]!==cfg[k]||previous.enabled!==cfg.enabled){delete data[k];delete sig[k];}by('station_enabled').checked=cfg.enabled!==false;for(const k of flags){const check=by('station_'+k+'_switch');check.checked=!!cfg[k];check.disabled=cfg.enabled===false;const panel=by('station_'+k);panel.hidden=!allowed(k);if(panel.hidden)clear(k)}render()}
 function request(k,v){const b=by(k==='enabled'?'station_enabled':'station_'+k+'_switch');b.checked=k==='enabled'?cfg.enabled!==false:!!cfg[k];if(typeof bridge==='undefined')return;bridge?.proPreference(k,v?'1':'0')}
 function line(p,q){ // Great-circle geometry, split at antimeridian.
  const rad=Math.PI/180,vec=([lat,lon])=>[Math.cos(lat*rad)*Math.cos(lon*rad),Math.cos(lat*rad)*Math.sin(lon*rad),Math.sin(lat*rad)];let a=vec(p),b=vec(q),d=Math.acos(Math.max(-1,Math.min(1,a.reduce((s,x,i)=>s+x*b[i],0)))),sin=Math.sin(d);if(Math.abs(sin)<1e-6)return '';
  let path='',prev=null;for(let i=0;i<=64;i++){let t=i/64,v=a.map((x,j)=>(Math.sin((1-t)*d)*x+Math.sin(t*d)*b[j])/sin),lon=Math.atan2(v[1],v[0])/rad,lat=Math.atan2(v[2],Math.hypot(v[0],v[1]))/rad,x=180+lon,y=90-lat;path+=(prev===null||Math.abs(x-prev)>180?'M':'L')+x.toFixed(2)+','+y.toFixed(2);prev=x}return path;
 }
 function map(m){const body=by('station_map_body');body.replaceChildren();if(!m){body.append(elt('p','Ожидание фонового расчёта…'));return}
  const frame=elt('div',null,'station-mapframe'),s=svg('svg',{viewBox:'0 0 360 180',role:'img','aria-label':'World map / civil twilight'});s.append(svg('image',{href:'station_world.svg',width:360,height:180}));
  for(let x=0;x<=360;x+=30)s.append(svg('path',{d:`M${x} 0V180`,stroke:'#c2d4d8','stroke-width':'.16',opacity:'.42'}));for(let y=0;y<=180;y+=30)s.append(svg('path',{d:`M0 ${y}H360`,stroke:'#c2d4d8','stroke-width':'.16',opacity:'.42'}));
  for(const [key,fill,opacity] of [['night','#07101f','.72'],['gray','#e8b671','.48']]){let d=(m[key]||[]).map(([x,y,w])=>`M${x} ${y}h${w}v2h-${w}Z`).join('');s.append(svg('path',{d,fill,opacity}))}
  let path=svg('path',{fill:'none',stroke:'#c9f5fc','stroke-width':'.7','stroke-dasharray':'1.4 1',d:''});s.append(path);
  if(m.sun)s.append(svg('circle',{cx:180+m.sun[1],cy:90-m.sun[0],r:2.4,fill:'#ffe5a0',stroke:'#704d21','stroke-width':'.4'}));
  const info=elt('div','Нажмите на маркер станции.','station-map-info'),tune=elt('button','Настроить VFO');tune.hidden=true;
  function choose(r){selected=r.call+'|'+r.hz+'|'+r.tune;info.textContent=[r.call,(r.hz/1000).toFixed(3)+' kHz',r.source,r.location,r.grid,r.km!=null?r.km+' км':null,r.bearing!=null?r.bearing+'°':null].filter(Boolean).join(' · ');path.setAttribute('d',m.home?line(m.home,[r.lat,r.lon]):'');tune.hidden=!r.tune;tune.onclick=()=>{if(canTune())window.tuneSpot(r.hz)}}
  for(const r of m.marks||[]){const c=svg('circle',{cx:180+r.lon,cy:90-r.lat,r:1.55,fill:colors[r.worked]||colors.unknown,stroke:'#122333','stroke-width':'.45',tabindex:'0',role:'button','aria-label':r.call});c.append(svg('title',{}));c.lastChild.textContent=r.call+' · '+r.location;c.onclick=()=>choose(r);c.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(r)}};s.append(c);if(selected===r.call+'|'+r.hz+'|'+r.tune)choose(r)}
  if(m.home){let h=svg('circle',{cx:180+m.home[1],cy:90-m.home[0],r:2.4,fill:'#fff',stroke:'#48b8dc','stroke-width':'1'});h.append(svg('title',{}));h.lastChild.textContent='Моя станция';s.append(h)}
  frame.append(s);body.append(frame,elt('small',new Date(m.utc*1000).toISOString().slice(0,16).replace('T',' ')+' UTC · день / гражданские сумерки 0…−6° / ночь · '+(m.marks||[]).length+' маркеров · '+(m.home?'Локатор станции задан':'Укажите локатор станции'),'pro-muted'),info,tune,elt('small','Natural Earth · координаты CTY приблизительные; PSK — зарегистрированный приём, не прогноз прохождения.','pro-muted'));
 }
 function tracker(d){const body=by('station_tracker_body');body.replaceChildren();if(!d||!d.available){body.append(elt('p',d?.status||'Ожидание ADIF…'));return}let grid=elt('div',null,'pro-kpis');for(const [k,v] of [['QSO',d.qsos],['DXCC · оценка',d.entities],['С отметкой QSL',d.confirmed],['Без DXCC',d.unresolved]]){let b=elt('div',null,'pro-kpi');b.append(elt('b',v),elt('small',k));grid.append(b)}body.append(grid);let table=elt('table',null,'station-table');let h=elt('tr');for(const k of ['BAND','WORKED','QSL'])h.append(elt('th',k));table.append(h);for(const r of d.bands||[]){let tr=elt('tr');for(const x of [r.band,r.worked,r.confirmed])tr.append(elt('td',x));table.append(tr)}body.append(table,elt('small',`ADIF · отметки QSL_RCVD / LOTW_QSL_RCVD / EQSL_QSL_RCVD = Y; не официальный зачёт DXCC. ${d.mixed?'Смешаны CTY и числовые DXCC: возможен двойной учёт. ':''}QSL без DXCC: ${d.confirmed_unresolved}.`,'pro-muted'))}
 function rank(rows){const b=by('station_rank_body');b.replaceChildren();if(!rows?.length){b.append(elt('p','Нет подходящих спотов или индекс ещё не готов.'));return}for(const r of rows){let a=elt('button',null,'station-rank-row');a.append(elt('strong',r.call),elt('span',(r.hz/1000).toFixed(3)+' kHz · '+r.mode),elt('small',[r.country,r.source,r.utc?new Date(r.utc*1000).toISOString().slice(11,16)+'Z':'время неизвестно'].filter(Boolean).join(' · ')),elt('b',({new_dxcc:'NEW DXCC · оценка',new_band:'NEW BAND',new_call:'NEW CALL',unknown:'LOG / DXCC ?'})[r.worked]||r.worked));a.lastChild.style.color=colors[r.worked]||colors.unknown;a.onclick=()=>{if(canTune())window.tuneSpot(r.hz)};b.append(a)}}
 function render(){if(!canRender())return;for(const k of flags){if(!allowed(k))continue;const d=data[k],s=JSON.stringify(d??null);if(sig[k]===s)continue;sig[k]=s;({map,tracker,rank})[k](d)}}
 function feed(d){data={...(d||{})};render()}
 by('station_enabled').onchange=e=>request('enabled',e.target.checked);for(const k of flags)by('station_'+k+'_switch').onchange=e=>request(k,e.target.checked);
 prefs({enabled:true});return {prefs,feed,resume:render};
})();
