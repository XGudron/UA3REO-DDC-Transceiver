'use strict';
for(const name of ['FT8','FT4','FT2','Olivia','SSTV','WEFAX','RTTY','PSK31','PSK63','PSK125'])
  newBtn('digitalModes','digital'+name,name,()=>{resetDial();bridge?.digitalAction('select',name)});
const digitalFormats={Olivia:['8/250','16/500','32/1000'],WEFAX:['576/120','576/60','576/90','576/240','288/120','288/60','288/90','288/240']};
for(const name of ['DWD 7880','DWD 3855','DWD 13882.5','Boston 4235','Boston 6340.5','Boston 9110','Boston 12750'])$('faxStation').add(new Option(name+' kHz',name));
$('sstvRxFormat').onchange=e=>bridge.digitalAction('sstv_rx',e.target.value);
$('digitalFormat').onchange=e=>bridge.digitalAction('param',e.target.value);
$('faxStation').onchange=e=>bridge.digitalAction('station',e.target.value);
$('sstvFile').onclick=()=>bridge.digitalAction('file','');
$('faxStart').onclick=()=>bridge.digitalAction('fax','');
$('digitalTX').onclick=()=>{resetDial();bridge.digitalAction('tx',JSON.stringify([$('oliviaText').value,$('digitalCall').value]))};
$('digitalStop').onclick=()=>bridge.digitalAction('stop','');
$('sstvSave').onclick=()=>bridge.digitalAction('log',$('digitalCall').value);
const qsoColors=['#45d6ed','#70e9a1','#f5cd70','#f58b94','#80aaff','#ebad76','#a4e7ed','#c0e67b'];
const qsoColorMap=new Map();let qsoSignature='',expandedQso=null;
function toggleQso(call){expandedQso=expandedQso===call?null:call;for(const card of $('ftContacts').children){const open=card.dataset.call===expandedQso;card.querySelector('.qso-actions').hidden=!open;card.querySelector('.qso-toggle').setAttribute('aria-expanded',String(open));}}
function showFTContacts(f){
  window.lastFTInfo=f;on('autoCQ',f.auto);text('ftStatus',f.notice||'');
  const rows=f.contacts||[], live=new Set(rows.map(q=>q.call)), box=$('ftContacts');
  for(const key of qsoColorMap.keys())if(!live.has(key))qsoColorMap.delete(key);
  if(!live.has(expandedQso))expandedQso=null;
  for(const q of rows)if(!qsoColorMap.has(q.call)){
    const taken=new Set(qsoColorMap.values());let color=qsoColors.find(c=>!taken.has(c));
    if(!color)color=`hsl(${(qsoColorMap.size*137.508)%360} 75% 65%)`;
    qsoColorMap.set(q.call,color);
  }
  const useCards=window.qsoCardsEnabled!==false;box.hidden=$('ftControls').hidden||!rows.length||!useCards;
  if(useCards&&f.tx&&rows.length)text('ftStatus',tr('Передача · активные QSO'));
  if(!useCards){text('ftStatus',(f.notice||'')+(rows.length?' · '+rows.map(q=>q.call+' '+q.stage+' '+q.hz+' Hz · '+q.retries+'/'+q.limit).join(' | '):''));}
  const signature=JSON.stringify([useCards,rows,f.auto,f.direct]);if(signature===qsoSignature)return;qsoSignature=signature;
  const stages={grid:'Вызов / GRID',report:'Рапорт',rreport:'Ответный рапорт',rr73:'RR73',73:'73',queued:'В очереди',checking:'Проверка журнала'};
  box.replaceChildren(...rows.map(q=>{
    const card=document.createElement('article');card.className='qso-card'+(q.tx?' tx':'');card.style.setProperty('--qso',qsoColorMap.get(q.call));card.dataset.call=q.call;
    const head=document.createElement('button');head.type='button';head.className='between qso-toggle';head.setAttribute('aria-expanded',String(expandedQso===q.call));head.title=tr('Действия с корреспондентом');const call=document.createElement('strong');call.textContent=q.call;head.onclick=()=>toggleQso(q.call);
    const flag=document.createElement('span');flag.className='qso-state';flag.textContent=q.stopping?tr('Стоп после TX'):q.tx?'TX':q.stage==='checking'?tr('Проверка'):q.stage==='queued'?tr('В очереди'):q.started?tr('Ожидание RX'):tr('Ожидание TX');head.append(call);
    if(q.sources?.length){const source=document.createElement('span');source.className='qso-source';source.textContent=q.sources[0]+(q.sources.length>1?' +'+(q.sources.length-1):'');source.title=q.sources.join(' · ');head.append(source);}
    if(q.additional){const extra=document.createElement('span');extra.className='qso-extra';extra.textContent='+RX';extra.title=tr('Дополнительный ответ на адресный вызов');head.append(extra);}
    head.append(flag);
    const meta=document.createElement('div');meta.className='qso-meta';meta.textContent=tr(stages[q.stage]||q.stage)+' · '+q.hz+' Hz · '+q.retries+'/'+q.limit;
    const reports=document.createElement('div');reports.textContent=[q.grid,q.sent?'RST TX '+q.sent:'',q.received?'RST RX '+q.received:''].filter(Boolean).join(' · ');
    card.append(head,meta,reports);if(q.message){const msg=document.createElement('div');msg.textContent=q.message;card.append(msg)}
    const actions=document.createElement('div');actions.className='qso-actions';actions.hidden=expandedQso!==q.call;
    function action(label,op,disabled=false){const b=document.createElement('button');b.type='button';b.textContent=tr(label);b.disabled=disabled;b.onclick=e=>{e.stopPropagation();bridge?.ftAction(op,q.call)};actions.append(b);return b;}
    const stop=action(q.stopping?'Остановка запрошена':'Остановить вызов','cancel_call',!!q.stopping);stop.className='qso-stop';
    action('Копировать позывной','copy_call');
    if(f.auto||f.direct)action('Без новых AUTO CQ','auto_drain');
    const hint=document.createElement('small');hint.textContent=tr('При TX — после текущего интервала; остальные QSO продолжаются.');actions.append(hint);
    card.append(actions);card.addEventListener('click',e=>{if(!e.target.closest('button,.qso-actions'))toggleQso(q.call)});return card;
  }));
}
$('sstvCaptures').onchange=e=>bridge.digitalAction('capture',e.target.value);
let lastDigitalName='';let lastCaptures='';
function showDigital(d,protocol,hints){
  const list=Array.isArray(hints)?hints:[];
  $('modeHints').hidden=!list.length;
  text('modeHintsTitle',tr('Возможные частоты')+(protocol?' · '+protocol:''));
  text('modeHintsText',list.join('  |  '));
  window.chosenDigital=protocol||'';
  for(const name of ['FT8','FT4','FT2','Olivia','SSTV','WEFAX','RTTY','PSK31','PSK63','PSK125'])on('digital'+name,protocol===name);
  $('ftStop').textContent=tr('СТОП FT8').replace('FT8',['FT2','FT4'].includes(protocol)?protocol:'FT8');
  $('digitalPanel').hidden=!d;
  if(!d){lastDigitalName='';return}
  const name=d.name; text('digitalName',name);text('digitalState',d.status||'');text('digitalText',d.text||'');
  if(name!==lastDigitalName){
    $('digitalImage').hidden=true;$('digitalImage').removeAttribute('src');$('digitalFormat').replaceChildren();
    if(name==='SSTV'){
      const rx=$('sstvRxFormat');
      rx.replaceChildren(new Option(tr('Авто'),'auto'));
      for(const [key,label] of window.sstvModes){
        rx.add(new Option(label,key));
        $('digitalFormat').add(new Option(label,key));
      }
    } else for(const v of digitalFormats[name]||[])$('digitalFormat').add(new Option(v,v));
    lastDigitalName=name;
  }
  const isText=['RTTY','PSK31','PSK63','PSK125','CW'].includes(name);
  $('textCenterBox').hidden=!isText;
  if(isText&&document.activeElement!==$('textCenter'))$('textCenter').value=d.param;
  $('sstvPause').hidden=name!=='SSTV';
  $('sstvPause').textContent=tr(d.sstvPaused?'Возобновить приём':'Стоп приёма');
  $('sstvRxLabel').hidden=$('sstvTxLabel').hidden=name!=='SSTV';
  if(name==='SSTV')$('sstvRxFormat').value=d.sstvRx;
  $('digitalFormat').hidden=name!=='SSTV'&&!digitalFormats[name];if(d.param)$('digitalFormat').value=d.param;
  $('faxStation').hidden=$('faxStart').hidden=name!=='WEFAX';$('faxStation').value=d.station;on('faxStart',d.manual);
  $('sstvFile').hidden=$('sstvSave').hidden=name!=='SSTV';$('sstvSave').disabled=!d.canLog;
  const txMode=['SSTV','Olivia','PSK31'].includes(name), images=name==='SSTV';
  $('oliviaText').hidden=!['Olivia','PSK31'].includes(name);$('oliviaText').setAttribute('aria-label',name+' TX');
  $('digitalTX').hidden=$('digitalStop').hidden=!txMode;$('digitalTX').disabled=!!d.busy;$('digitalCall').hidden=!txMode&&!images;
  $('sstvCaptures').hidden=!images||!(d.captures||[]).length;$('sstvSave').hidden=!images;$('sstvSave').disabled=!d.canLog;
  const captures=JSON.stringify(d.captures||[]);if(captures!==lastCaptures){lastCaptures=captures;$('sstvCaptures').replaceChildren(...(d.captures||[]).map(c=>new Option(c.label+(c.logged?' ✓':''),c.id)));}
  if(d.captureChoice)$('sstvCaptures').value=d.captureChoice;
  $('archiveNotice').hidden=!images||!d.archiveNotice;text('archiveNotice',d.archiveNotice||'');
  if(d.clearFrame){$('digitalImage').hidden=true;$('digitalImage').removeAttribute('src');}
  if(d.frame||d.archiveFrame){$('digitalImage').src='data:image/png;base64,'+(d.archiveFrame||d.frame);$('digitalImage').hidden=false}
}

$('textCenter').onchange=e=>{if(e.target.reportValidity())bridge.digitalAction('text_center',e.target.value)};
$('sstvPause').onclick=()=>bridge.digitalAction('sstv_pause','');
$('meterCtrl').onclick=()=>{
  const b=$('meterCtrl'),p=$('meterPopup'),tx=b.dataset.tx==='1';
  p.dataset.tx=b.dataset.tx;p.hidden=false;
  const r=b.getBoundingClientRect();p.style.left=Math.max(2,Math.min(innerWidth-p.offsetWidth,r.left))+'px';
  p.style.top=Math.min(innerHeight-p.offsetHeight,r.bottom+3)+'px';
  text('meterSetting',tr(tx?'Возбуждение, %':'Аттенюатор, дБ'));
  $('meterAmount').max=tx?100:31;
  const current=known(tx?'PC':'RA');
  $('meterAmount').value=current===null?'':Number(current);
  $('meterAmount').focus();
};
$('meterClose').onclick=()=>$('meterPopup').hidden=true;
$('meterPopup').onsubmit=e=>{
  e.preventDefault();const p=$('meterPopup');p.hidden=true;
  if(!$('meterCtrl').disabled&&p.dataset.tx===$('meterCtrl').dataset.tx)send(p.dataset.tx==='1'?'power':'atten',$('meterAmount').value);
};
let midiHeld=null;
window.midiAction=(action,value)=>{
  if(action==='ptt'||action==='tune'){
    if(!value){if(midiHeld===held&&held)releaseHold();midiHeld=null;return}
    if(document.hidden||held||!document.hasFocus())return;
    press(action,{repeat:false,preventDefault(){}});
    midiHeld=held;return;
  }
  if(action==='volume'){setVolume(Math.round(value*10000/127));return}
  if(action==='mute'){bridge.sound();return}
  if(action==='rx'){if(!$('rx').disabled)$('rx').click();return}
  if(!state?.online||!browserOnline)return;
  if(action==='power'){send('power',String(Math.round(value*100/127)));return}
  if(state.v[7]!==0||state.v[8]!==0)return;
  if(action==='atten'){send('atten',String(Math.round(value*31/127)));return}
  if(action==='dialA'||action==='dialB'){
    const i=action==='dialB'?1:0;
    if(active()===i)turn(i,value);
    else if(freq(i)>0)send(i?'fb':'fa',String(freq(i)+value*Number($('step').value)));
  }else if(action==='va'||action==='vb')$(action).click();
  else keyboardAction(action,{repeat:false,preventDefault(){}});
};
