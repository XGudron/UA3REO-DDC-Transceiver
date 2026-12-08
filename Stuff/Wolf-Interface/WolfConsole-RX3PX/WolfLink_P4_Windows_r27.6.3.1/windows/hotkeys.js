'use strict';
let heldKey=null, latched=false, entryActive=false, leftControlDown=false;
function physical(e){
  const key=e.code.replace(/^Key([A-Z])$/,'$1').replace(/^Digit(\d)$/,'$1').replace(/^Numpad(\d)$/,'$1').replace(/^NumpadEnter$/,'Enter');
  const mods=[];
  if(e.ctrlKey)mods.push('Ctrl');if(e.altKey)mods.push('Alt');if(e.metaKey)mods.push('Meta');
  if(e.shiftKey&&!key.startsWith('Shift'))mods.push('Shift');
  return [...mods,key].join('+');
}
function keyReleased(){if(heldKey||latched)releaseHold();heldKey=null;latched=false}
window.addEventListener('blur',()=>{leftControlDown=false;keyReleased()});
window.addEventListener('pagehide',keyReleased);
document.addEventListener('visibilitychange',()=>{if(document.hidden)keyReleased()});
document.addEventListener('keyup',e=>{
  if(e.code==='ControlLeft')leftControlDown=false;
  if(heldKey===e.code){releaseHold();heldKey=null;e.preventDefault();e.stopImmediatePropagation()}
},true);
function moveChoice(nodes,current,sign){
  const items=Array.from(nodes).filter(el=>!el.hidden&&!el.disabled),at=items.findIndex(current);
  if(items.length)items[at<0?(sign>0?0:items.length-1):(at+sign+items.length)%items.length].click();
}
function keyboardAction(action,e){
  const hz=freq(active()),step=Number($('step').value),dir=action.endsWith('Down')?-1:1;
  if(action==='ptt')return; // Native macOS left Control owns keyboard PTT.
  if(action==='tune'){
    if(dial)return;
    if(!held&&!e.repeat&&!heldKey&&!latched){heldKey=e.code;press(action,e)}return;
  }
  if(action==='mox'){if(e.repeat)return;if(held||latched||state?.v?.[7]===1){keyReleased();$('rx').click()}else if(!dial&&!$('ptt').disabled){latched=true;press('ptt',e)}return}
  if(action==='escape'){
    if($('freqInput').value){$('freqInput').value='';entryActive=false;$('freqInput').blur();return}
    keyReleased();if(state?.v?.[7]===1||state?.v?.[8]===1)$('rx').click();
    bridge?.ftAction('stop','');bridge?.digitalAction('stop','');if(window.chosenDigital)bridge?.digitalAction('select','');return;
  }
  if(action.startsWith('digit')){const f=$('freqInput');if(!entryActive)f.value='';entryActive=true;f.value=(f.value+action.slice(5)).slice(0,11);return}
  if(action==='enter'){if(entryActive){$('freqForm').requestSubmit();entryActive=false;$('freqInput').blur()}return}
  if(action==='mute'){if(!e.repeat)bridge?.sound();return}
  if(!state?.online||!browserOnline||state?.v?.[7]!==0||held)return;
  if(action.startsWith('hz')){turn(active(),Number(action.slice(2))/step);return}
  if(['up','down','fastUp','fastDown'].includes(action)){turn(active(),({up:1,down:-1,fastUp:10,fastDown:-10}[action]));return}
  if(action.startsWith('band'))return moveChoice($('bands').children,b=>{const i=Number(b.id.slice(4));return hz>=bands[i][2]&&hz<=bands[i][3]},dir);
  if(action.startsWith('mode'))return moveChoice([...$('modes').children,...$('digitalModes').children],b=>window.chosenDigital?(b.id==='digital'+window.chosenDigital||(window.chosenDigital==='CW'&&b.id==='m3')):b.id==='m'+Object.keys(modes).find(k=>modes[k]===state.v[4+active()]),dir);
}
document.addEventListener('keydown',e=>{
  if(e.code==='ControlLeft'){leftControlDown=true;return;}
  if(e.code==='F12'||e.isComposing||e.defaultPrevented)return;
  if(leftControlDown&&e.code!=='Escape')return;
  const action=Object.keys(window.keyBindings||{}).find(k=>window.keyBindings[k]===physical(e));
  if(!action)return;
  if(e.target.matches('input:not([type=checkbox]),textarea,select,[contenteditable=true]')){
    if(e.target!==$('freqInput')||action!=='escape')return;
  }
  if(heldKey&&e.code!==heldKey&&action!=='escape')return;
  e.preventDefault();e.stopImmediatePropagation();keyboardAction(action,e);
},true);
