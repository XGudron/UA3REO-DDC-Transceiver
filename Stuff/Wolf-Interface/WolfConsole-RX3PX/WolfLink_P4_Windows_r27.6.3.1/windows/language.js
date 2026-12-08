'use strict';
const windowsClient=navigator.platform.startsWith('Win');
const tr=text=>{
  const value=typeof text==='string' && Object.hasOwn(window.wolfEnglish||{},text)?window.wolfEnglish[text]:text;
  return windowsClient&&typeof value==='string'?value.replaceAll('macOS','Windows').replaceAll('Mac',window.wolfEnglish?'PC':'ПК').replaceAll('CoreAudio','WASAPI/PortAudio'):value;
};
if (window.wolfEnglish||windowsClient) {
  if(window.wolfEnglish)document.documentElement.lang='en';
  document.title=tr(document.title);
  const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
  for(let n=walker.nextNode();n;n=walker.nextNode()){
    if(n.parentElement.closest('script,style')) continue;
    const clean=n.data.trim();
    if(clean && tr(clean)!==clean) n.data=n.data.replace(clean,tr(clean));
  }
  for(const el of document.querySelectorAll('[title],[aria-label],[placeholder]')){
    for(const key of ['title','aria-label','placeholder']){
      if(el.hasAttribute(key)) el.setAttribute(key,tr(el.getAttribute(key)));
    }
  }
}
