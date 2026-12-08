// In-place radix-2 FFT. Buffers are retained for the life of a stream.
(function(global){
'use strict';
function fft(re,im,inverse){
 const n=re.length;
 for(let i=1,j=0;i<n;i++){
  let bit=n>>1;while(j&bit){j^=bit;bit>>=1}j^=bit;
  if(i<j){let x=re[i];re[i]=re[j];re[j]=x;x=im[i];im[i]=im[j];im[j]=x}
 }
 for(let width=2;width<=n;width*=2){
  const angle=(inverse?2:-2)*Math.PI/width,cr=Math.cos(angle),ci=Math.sin(angle);
  for(let i=0;i<n;i+=width){
   let wr=1,wi=0;
   for(let j=i;j<i+width/2;j++){
    const k=j+width/2,ar=re[k]*wr-im[k]*wi,ai=re[k]*wi+im[k]*wr;
    re[k]=re[j]-ar;im[k]=im[j]-ai;re[j]+=ar;im[j]+=ai;
    const next=wr*cr-wi*ci;wi=wr*ci+wi*cr;wr=next;
   }
  }
 }
 if(inverse)for(let i=0;i<n;i++){re[i]/=n;im[i]/=n}
}
class Spectrum{
 constructor(n=2048){
  this.n=[1024,2048,4096,8192].includes(n)?n:2048;this.pos=0;this.count=0;
  for(const k of ['i','q','re','im','win','db'])this[k]=new Float32Array(this.n);
  for(let k=0;k<this.n;k++)this.win[k]=.5-.5*Math.cos(2*Math.PI*k/this.n);
 }
 push(i,q){
  for(let k=0;k<i.length;k++){this.i[this.pos]=i[k];this.q[this.pos]=q[k];this.pos=(this.pos+1)&(this.n-1)}
  this.count+=i.length;
 }
 read(removeDC=false){
  if(this.count<this.n)return null;
  let mi=0,mq=0;
  if(removeDC){for(let k=0;k<this.n;k++){mi+=this.i[k];mq+=this.q[k]}mi/=this.n;mq/=this.n}
  for(let k=0;k<this.n;k++){const at=(this.pos+k)&(this.n-1);this.re[k]=(this.i[at]-mi)*this.win[k];this.im[k]=(this.q[at]-mq)*this.win[k]}
  fft(this.re,this.im,false);
  for(let k=0;k<this.n;k++){
   const f=(k+this.n/2)%this.n;
   this.db[k]=20*Math.log10(Math.max(1e-7,Math.hypot(this.re[f],this.im[f])*2/this.n));
  }
  return this.db;
 }
}
global.WolfDSP={fft:fft,Spectrum:Spectrum};
})(this);
