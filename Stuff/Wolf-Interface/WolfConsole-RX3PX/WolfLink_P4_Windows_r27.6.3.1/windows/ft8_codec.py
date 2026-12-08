"""FT8 type 1/2 encoder, using bundled ft8_lib LDPC matrix (MIT).
Standard callsigns and /P, /R; unsupported messages are rejected, never free text.
"""
from language import tr
import math
import re
import numpy as np

def pack_call(call):
    if call == 'CQ': return 2,0
    suffix=call.endswith(('/P','/R'));base=call[:-2] if suffix else call
    if base.startswith('3DA0'):base='3D0'+base[4:]
    elif re.match(r'3X[A-Z]',base):base='Q'+base[2:]
    if re.fullmatch(r'[A-Z0-9]{2}[0-9][A-Z]{1,3}',base):text=base.ljust(6)
    elif re.fullmatch(r'[A-Z][0-9][A-Z]{1,3}',base):text=(' '+base).ljust(6)
    else:raise ValueError(tr('FT8: нужен стандартный позывной (допустимы /P и /R): ')+call)
    alphabets=[' 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ','0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ','0123456789']+[' ABCDEFGHIJKLMNOPQRSTUVWXYZ']*3
    value=0
    for c,alphabet in zip(text,alphabets):value=value*len(alphabet)+alphabet.index(c)
    return 2063592+4194304+value,int(suffix)

def pack_message(message):
    a,b,extra=message.upper().split();ca,pa=pack_call(a);cb,pb=pack_call(b)
    if any(x.endswith('/P') for x in (a,b)) and any(x.endswith('/R') for x in (a,b)):raise ValueError(tr('Нельзя смешивать /P и /R в стандартном сообщении'))
    kind=2 if any(x.endswith('/P') for x in (a,b)) else 1
    if extra in ('RRR','RR73','73'):grid=32400+{'RRR':2,'RR73':3,'73':4}[extra]
    elif re.fullmatch('[A-R]{2}[0-9]{2}',extra):grid=((ord(extra[0])-65)*18+ord(extra[1])-65)*100+int(extra[2:])
    elif re.fullmatch(r'R?[+-][0-9]{2}',extra):
        report=int(extra.removeprefix('R'))
        if not -30<=report<=49:raise ValueError(tr('Рапорт вне диапазона FT8'))
        grid=32400+35+report+(0x8000 if extra.startswith('R') else 0)
    else:raise ValueError(tr('Не поддерживается сообщение FT8: ')+message)
    return (((((ca<<1|pa)<<29|cb<<1|pb)<<16|grid)<<3)|kind)

def tones(message,protocol="FT8"):
    payload=pack_message(message)
    if protocol in ("FT4","FT2"):payload ^= int.from_bytes(bytes.fromhex("4a5e89b4b08a7955be28"),"big")>>3
    data=(payload<<3).to_bytes(10,'big')+b'\0\0';crc=0
    for bit in range(82):
        if bit%8==0:crc^=data[bit//8]<<6
        crc=(crc<<1)^(0x2757 if crc&0x2000 else 0)
    msg=(payload<<14)|(crc&0x3fff);word=msg
    for row in LDPC:word=(word<<1)|((msg&(row>>5)).bit_count()&1)
    bits=f'{word:0174b}'
    if protocol in ("FT4","FT2"):
        data=[(0,1,3,2)[int(bits[i:i+2],2)] for i in range(0,174,2)]
        return [0,0,1,3,2]+data[:29]+[1,0,2,3]+data[29:58]+[2,3,1,0]+data[58:]+[3,2,0,1,0]
    gray=(0,1,3,2,5,6,4,7)
    encoded=[gray[int(bits[i:i+3],2)] for i in range(0,174,3)];sync=[3,1,4,0,6,5,2]
    return sync+encoded[:29]+sync+encoded[29:]+sync

def waveform(message,hz,rate=16000,protocol="FT8"):
    """Continuous phase 8-GFSK, BT=2, 79 x 160 ms, 20 ms cosine ramps."""
    if not 200<=hz<=3500:raise ValueError(tr('Частота FT8 должна быть 200–3500 Гц'))
    duration={"FT2":.024,"FT4":.048,"FT8":.160}[protocol]
    symbols=tones(message,protocol);ns=round(duration*rate);total=len(symbols)*ns;t=np.arange(3*ns)/ns-1.5
    k=math.pi*math.sqrt(2/math.log(2))*(1 if protocol in ("FT4","FT2") else 2)
    pulse=np.array([.5*(math.erf(k*(x+.5))-math.erf(k*(x-.5))) for x in t]);freq=np.zeros(total+2*ns)
    for i,tone in enumerate(symbols):freq[i*ns:i*ns+3*ns]+=tone*pulse
    freq[:2*ns]+=symbols[0]*pulse[ns:];freq[total:]+=symbols[-1]*pulse[:2*ns]
    phase=np.cumsum((hz+freq[ns:ns+total]/duration)*(2*math.pi/rate));wave=np.sin(phase);ramp=round((.010 if protocol=="FT2" else .020)*rate)
    edge=.5*(1-np.cos(np.arange(ramp)*math.pi/ramp));wave[:ramp]*=edge;wave[-ramp:]*=edge[::-1]
    return wave

def mix(plan,amplitude=.70,protocol="FT8"):
    if not 1<=len(plan)<=6:raise ValueError(tr('Допустимы 1–6 потоков FT8/FT4'))
    frequencies=[float(p['hz']) for p in plan]
    spacing={'FT2':200,'FT4':100,'FT8':80}[protocol]
    if any(abs(a-b)<spacing for i,a in enumerate(frequencies) for b in frequencies[i+1:]):raise ValueError(tr('Недостаточное разнесение звуковых частот FT8/FT4'))
    wave=sum((waveform(p['message'],p['hz'],protocol=protocol) for p in plan))/len(plan)
    return np.rint(np.clip(wave*amplitude,-.95,.95)*32767).astype('<i2').tobytes()

def snr_powers(pcm,protocol="FT8"):
    """One exact power matrix per decoded PCM slot, shared by all stations."""
    n={"FT2":384,"FT4":768,"FT8":2560}[protocol];first=4000 if protocol=="FT2" else 8000
    nsym=105 if protocol in ("FT4","FT2") else 79
    x=np.frombuffer(pcm,dtype='<i2').astype(float)/32768
    if len(x)<first+nsym*n:return None
    frames=np.array([x[first+i*n:first+(i+1)*n] for i in range(nsym)])
    return abs(np.fft.rfft(frames*np.hanning(n),axis=1))**2,n

def snr_from_powers(matrix,hz):
    if matrix is None:return None
    powers,n=matrix;base=round(hz*n/16000)
    if n==384:
        lo=max(1,base-12);hi=min(powers.shape[1],base+17)
        side=np.concatenate((powers[:,lo:max(lo,base-3)],powers[:,base+7:hi]),axis=1)
        sig=powers[:,max(1,base-1):min(powers.shape[1],base+5)]
        if side.shape[1]<5 or sig.shape[1]<5:return None
        noise=max(1e-20,float(np.median(side))/math.log(2))
        # Average signal power in occupied bins, subtract the noise contribution.
        ratio=(float(sig.sum(axis=1).mean())/noise-sig.shape[1])*16000/n/2500
        return max(-30,min(49,round(10*math.log10(max(1e-5,ratio)))))
    else:
        if base<15 or base+30>=powers.shape[1]:return None
        noise=np.median(np.concatenate((powers[:,base-15:base-5],powers[:,base+12:base+22]),axis=1),axis=1)/math.log(2)
        signal=np.max(powers[:,base:base+8],axis=1)
    ratio=np.maximum(0,signal/np.maximum(noise,1e-20)-2.718)
    value=10*math.log10(max(1e-5,float(np.median(ratio)))*(24000/n)/2500)
    return max(-30,min(49,round(value)))

def estimate_snr(pcm,hz,protocol="FT8"):
    """Approximate SNR in 2500 Hz; median off-signal PSD, not decoder confidence."""
    return snr_from_powers(snr_powers(pcm,protocol),hz)

# 91-bit generator rows padded to 96 bits; bundled ft8_lib, MIT.
LDPC=(
0x8329ce11bf31eaf509f27fc0,
0x761c264e25c2593354931320,
0xdc265902fb277c6410a1bdc0,
0x1b3f417858cd2dd33ec7f620,
0x09fda4fee04195fd034783a0,
0x077cccc11b8873ed5c3d48a0,
0x29b62afe3ca036f4fe1a9da0,
0x6054faf5f35d96d3b0c8c3e0,
0xe20798e4310eed27884ae900,
0x775c9c08e80e26ddae563180,
0xb0b811028c2bf997213487c0,
0x18a0c9231fc60adf5c5ea320,
0x76471e8302a0721e01b12b80,
0xffbccb80ca8341fafb47b2e0,
0x66a72a158f9325a2bf671700,
0xc4243689fe85b1c51363a180,
0x0dff739414d1a1b34b1c2700,
0x15b48830636c8b99894972e0,
0x29a89c0d3de81d665489b0e0,
0x4f126f37fa51cbe61bd6b940,
0x99c47239d0d97d3c84e09400,
0x1919b75119765621bb4f1e80,
0x09db12d731faee0b86df6b80,
0x488fc33df43fbdeea4eafb40,
0x827423ee40b675f756eb5fe0,
0xabe197c484cb74757144a9a0,
0x2b500e4bc0ec5a6d2bdbdd00,
0xc474aa53d702187616693600,
0x8eba1a13db3390bd6718cec0,
0x753844673a27782cc42012e0,
0x06ff83a145c37035a5c12680,
0x3b37417858cc2dd33ec3f620,
0x9a4a5a28ee17ca9c324842c0,
0xbc29f465309c977e89610a40,
0x2663ae6ddf8b5ce2bb294880,
0x46f231efe457034c18144180,
0x3fb2ce85abe9b0c72e06fbe0,
0xde87481f282c153971a0a2e0,
0xfcd7ccf23c69fa99bba14120,
0xf0261447e9490ca8e474cec0,
0x4410115818196f95cdd70120,
0x088fc31df4bfbde2a4eafb40,
0xb8fef1b6307729fb0a078c00,
0x5afea7acccb77bbc9d99a900,
0x49a7016ac653f65ecdc90760,
0x1944d085be4e7da8d6cc7d00,
0x251f62adc4032f0ee7140020,
0x56471f8702a0721e00b12b80,
0x2b8e4923f2dd51e2d537fa00,
0x6b550a40a66f4755de95c260,
0xa18ad28d4e27fe92a4f6c840,
0x10c2e586388cb82a3d807580,
0xef34a41817ee02133db2eb00,
0x7e9c0c54325a9c15836e0000,
0x3693e572d1fde4cdf079e860,
0xbfb2cec5abe1b0c72e07fbe0,
0x7ee18230c583cccc57d4b080,
0xa066cb2fedafc9f526641260,
0xbb23725abc47cc5f4cc4cd20,
0xded9dba3bee40c59b5609b40,
0xd9a7016ac653e6decdc90360,
0x9ad46aed5f707f280ab5fc40,
0xe5921c77822587316d7d3c20,
0x4f14da8242a8b86dca733520,
0x8b8b507ad467d4441df770e0,
0x22831c9cf1169467ad04b680,
0x213b838fe2ae54c38ee71800,
0x5d926b6dd71f085181a4e120,
0x66ab79d4b29ee6e69509e560,
0x958148682d748a38dd68baa0,
0xb8ce020cf069c32a723ab140,
0xf4331d6d461607e957527460,
0x6da23ba424b9596133cf9c80,
0xa636bcbc7b30c5fbeae67fe0,
0x5cb0d86a07df654a9089a200,
0xf11f106848780fc9ecdd80a0,
0x1fbb5364fb8d2c9d730d5ba0,
0xfcb86bc70a50c9d02a5d0340,
0xa534433029eac15f322e34c0,
0xc989d9c7c3d3b8c55d751300,
0x7bb38b2f0186d46643ae9620,
0x2644ebadeb44b9467d1f42c0,
0x608cc857594bfbb55d696000,
)
