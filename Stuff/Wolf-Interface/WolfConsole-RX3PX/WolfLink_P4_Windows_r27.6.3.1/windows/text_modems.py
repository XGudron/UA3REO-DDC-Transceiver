"""Audio-only asynchronous ITA2 and differential BPSK/Varicode receivers."""
from collections import deque
import numpy as np

RATE = 16000
LETTERS = "\0E\nA SIU\rDRJNFCKTZLWHYPQOBG\0MXV\0"
# ITA2 index 0 is NUL, followed by the digit 3.
FIGURES = chr(0) + "3\n- '87\r$4\a,!:(5\")2#6019?&" + chr(0) + "./;" + chr(0)
VARICODE = {bits: chr(i) for i,bits in enumerate("""
1010101011 1011011011 1011101101 1101110111 1011101011 1101011111 1011101111 1011111101
1011111111 11101111 11101 1101101111 1011011101 11111 1101110101 1110101011
1011110111 1011110101 1110101101 1110101111 1101011011 1101101011 1101101101 1101010111
1101111011 1101111101 1110110111 1101010101 1101011101 1110111011 1011111011 1101111111
1 111111111 101011111 111110101 111011011 1011010101 1010111011 101111111
11111011 11110111 101101111 111011111 1110101 110101 1010111 110101111
10110111 10111101 11101101 11111111 101110111 101011011 101101011 110101101
110101011 110110111 11110101 110111101 111101101 1010101 111010111 1010101111
1010111101 1111101 11101011 10101101 10110101 1110111 11011011 11111101
101010101 1111111 111111101 101111101 11010111 10111011 11011101 10101011
11010101 111011101 10101111 1101111 1101101 101010111 110110101 101011101
101110101 101111011 1010101101 111110111 111101111 111111011 1010111111 101101101
1011011111 1011 1011111 101111 101101 11 111101 1011011
101011 1101 111101011 10111111 11011 111011 1111 111
111111 110111111 10101 10111 101 110111 1111011 1101011
11011111 1011101 111010101 1010110111 110111011 1010110101 1011010111 1110110101
""".split())}

def encode_psk31(text, center=1500, level=.5):
    """BPSK31, 31.25 Bd, differential Varicode, 16 kHz signed PCM."""
    if not text.strip() or len(text)>240 or any(c not in "\r\n\t" and not 32<=ord(c)<=126 for c in text):
        raise ValueError("PSK31: 1–240 ASCII characters")
    if not 300<=center<=3200 or not 0<level<=1:raise ValueError("PSK31: tone / level")
    lookup={v:k for k,v in VARICODE.items()}
    bits='0'*40+''.join(lookup[c]+'00' for c in text)+'1'*16
    n=512; t=np.arange(n); ramp=np.cos(np.pi*t/n); sign=1; chunks=[]
    for bit in bits:
        chunks.append(sign*(ramp if bit=='0' else np.ones(n)))
        if bit=='0':sign=-sign
    env=np.concatenate(chunks); fade=np.sin(np.linspace(0,np.pi/2,n))**2
    env[:n]*=fade;env[-n:]*=fade[::-1]
    return np.asarray(32767*level*env*np.cos(2*np.pi*center*np.arange(len(env))/RATE),dtype='<i2').tobytes()


class PSK31RX:
    """Coherent baseband, 16x clock recovery and bounded differential AFC.
    Varicode only; no guesses about callsigns or protocol from RF frequency.
    """
    def __init__(self,center):
        self.center=center;self.baud=31.25;self.text='';self.pending=np.empty(0);self.count=0
        self.hop=32;self.kernel=np.exp(-2j*np.pi*center*np.arange(32)/RATE)
        self.raw=deque(maxlen=7);self.energy=np.zeros(16);self.phase=0;self.block=[]
        self.prev=None;self.prev_hop=None;self.afc=0.;self.rot=0.;self.bits='';self.synced=False
        self.level=0.;self.good=0;self.no_signal=0
    def feed(self,pcm):
        self.pending=np.concatenate((self.pending,pcm));n=len(self.pending)//32*32
        if not n:return
        blocks=self.pending[:n].reshape(-1,32);self.pending=self.pending[n:]
        k=np.arange(len(blocks))*32+self.count
        zs=(blocks@self.kernel)/16*np.exp(-2j*np.pi*self.center*(k%RATE)/RATE);self.count+=n
        for z in zs:
            # Estimate carrier error from squared consecutive phasors (BPSK sign cancels).
            amp=abs(z);self.level=max(amp,self.level*.998)
            if self.prev_hop is not None and min(amp,abs(self.prev_hop))>max(25,.28*self.level):
                d=z*self.prev_hop.conjugate();err=np.angle(d*d)/2
                if abs(err)<.28:self.afc=float(np.clip(.98*self.afc+.02*err,-.20,.20))
            self.prev_hop=z;self.rot=(self.rot+self.afc)%(2*np.pi)
            self.raw.append(z*np.exp(-1j*self.rot))
            if len(self.raw)<7:continue
            v=sum(self.raw)/7; a=abs(v);i=self.phase;self.phase=(i+1)%16
            self.energy[i]=.94*self.energy[i]+.06*a;self.block.append(v)
            if self.phase:continue
            if len(self.block)!=16:self.block=[];continue
            # Sample near the largest eye opening; phase is stable after the preamble.
            middle=int(np.argmax(self.energy));current=self.block[middle];self.block=[]
            if abs(current)<max(18,.045*self.level):
                self.no_signal+=1
                if self.no_signal>=3:self.prev=None;self.bits='';self.synced=False
                continue
            self.no_signal=0
            if self.prev is not None:
                d=current*self.prev.conjugate();bit='1' if d.real>=0 else '0'
                # Reject low-confidence transitions rather than inventing text.
                if abs(d.real)<.25*abs(d):self.bits='';self.synced=False
                else:
                    self.bits=(self.bits+bit)[-24:]
                    if self.bits.endswith('00'):
                        ch=VARICODE.get(self.bits[:-2].lstrip('0'))
                        if self.synced and ch:
                            if ch in ('\r','\n'):self.text=(self.text+'\n')[-3000:]
                            elif ch.isprintable():self.text=(self.text+ch)[-3000:]
                        self.synced=True;self.bits=''
            self.prev=current
    @property
    def tuned(self):return self.center+self.afc*RATE/(2*np.pi*32)


class TextReceiver:
    def __init__(self, mode, center):
        self.mode = mode
        self.center = center
        self.text = ''
        self.pending = np.empty(0)
        self.count = 0
        self.bits = ''
        self.figures = False
        self.baud = {'RTTY':45.45,'PSK31':31.25,'PSK63':62.5,'PSK125':125}[mode]
        self.symbol = RATE/self.baud
        self.hop = round(self.symbol/16)
        self.last = None
        self.origin = None
        self.levels = deque(maxlen=150)
        self.phase_energy = np.zeros(16)
        self.samples = deque(maxlen=16)
        self.previous = None
        self.index = 0

    def append(self, ch):
        if ch in ('\r','\n'):
            if not self.text.endswith('\n'):self.text+='\n'
        elif ch.isprintable():
            self.text=(self.text+ch)[-3000:]

    def rtty(self, mark, now):
        self.levels.append((now,mark))
        if self.origin is None and self.last is True and not mark:
            self.origin=now
        self.last=bool(mark)
        if self.origin is None or now-self.origin < 6.55*self.symbol:return
        def at(n):
            t=self.origin+n*self.symbol
            return min(self.levels,key=lambda x:abs(x[0]-t))[1]
        if not at(.5) and at(6.5):
            code=sum(int(at(1.5+i))<<i for i in range(5))
            if code in (27,31):self.figures=code==27
            else:self.append((FIGURES if self.figures else LETTERS)[code])
        self.origin=None

    def psk(self,z):
        phase=self.index%16
        self.index+=1
        self.samples.append(z)
        self.phase_energy[phase]=.93*self.phase_energy[phase]+.07*abs(z)
        if phase!=15 or len(self.samples)!=16:return
        # The middle of a phase-reversed symbol has maximum carrier amplitude.
        middle=int(np.argmax(self.phase_energy))
        carrier=list(self.samples)[middle]
        if self.previous is not None:
            same=(carrier*self.previous.conjugate()).real>=0
            self.bits=(self.bits+('1' if same else '0'))[-24:]
            if self.bits.endswith('00'):
                ch=VARICODE.get(self.bits[:-2].lstrip('0'))
                if ch:self.append(ch)
                self.bits=''
        self.previous=carrier

    def feed(self,pcm):
        self.pending=np.concatenate((self.pending,pcm))
        n=round(self.symbol*.65) if self.mode=='RTTY' else self.hop
        t=np.arange(n)
        offsets=[85,-85] if self.mode=='RTTY' else [0]
        kernels=np.exp(-2j*np.pi*(self.center+np.array(offsets)[:,None])*t/RATE)
        pos=0
        while len(self.pending)-pos>=n:
            tones=kernels@self.pending[pos:pos+n]
            if self.mode=='RTTY':
                self.rtty(bool(abs(tones[0])>abs(tones[1])),self.count)
            else:
                self.psk(tones[0]*np.exp(-2j*np.pi*self.center*(self.count%RATE)/RATE))
            self.count+=self.hop;pos+=self.hop
        self.pending=self.pending[pos:]

# International Morse, receive only. No timing assumptions from the VFO.
MORSE = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789', '''.- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.'''.split()))
MORSE_RX={v:k for k,v in MORSE.items()}
MORSE_RX.update({'..--..':'?', '.-.-.-':'.', '--..--':',', '-..-.':'/', '-...-':'=', '.-.-.':'+'})

class CWReceiver:
    """Audio tone envelope, adaptive dot timing (approx. 8–45 WPM), Morse RX."""
    def __init__(self,center=700):
        self.center=int(center);self.text='';self.baud=20;self.pending=np.empty(0);self.hop=160
        self.dot=.06;self.marks=deque(maxlen=30);self.symbol='';self.on=False;self.run=0;self.char_done=False;self.word_done=False
        t=np.arange(self.hop);window=np.hanning(self.hop)
        self.kernel=window*np.exp(-2j*np.pi*self.center*t/RATE)
        self.window=window;self.level=0.;self.noise=0.
    def emit(self):
        if self.symbol:self.text=(self.text+MORSE_RX.get(self.symbol,'?'))[-3000:];self.symbol=''
    def edge(self,on):
        dt=self.run*self.hop/RATE
        if self.on and not on and dt>=.018:
            # Estimate dot from short marks and normalized dashes; do not jump on one pulse.
            self.marks.append(dt)
            if len(self.marks)>=3:
                short=float(np.quantile(self.marks,.25))
                if short>self.dot*1.9 and len(self.marks)<6:short/=3
                self.dot=float(np.clip(.7*self.dot+.3*short,.025,.15))
            self.symbol+=( '-' if dt>self.dot*1.95 else '.')
            if len(self.symbol)>8:self.symbol='';self.text=(self.text+'?')[-3000:]
            self.baud=1.2/self.dot
        if not self.on and on:
            if dt>=2.4*self.dot and not self.char_done:self.emit()
            if dt>=6*self.dot and not self.word_done and self.text and not self.text.endswith(' '):self.text+=' '
        self.on=on;self.run=0;self.char_done=self.word_done=False
    def feed(self,pcm):
        self.pending=np.concatenate((self.pending,pcm));pos=0
        while len(self.pending)-pos>=self.hop:
            x=self.pending[pos:pos+self.hop];pos+=self.hop
            amp=2*abs(self.kernel@x)/self.window.sum();rms=float(np.sqrt(np.mean(x*x)))
            self.level=max(amp,self.level*.985)
            self.noise=.995*self.noise+.005*min(amp,self.level*.2)
            on=bool(amp>max(50,self.noise*3,self.level*(.13 if self.on else .2)) and amp>rms*.95)
            if on!=self.on:self.edge(on)
            self.run+=1
            if not self.on:
                dt=self.run*self.hop/RATE
                if not self.char_done and dt>=2.5*self.dot:self.emit();self.char_done=True
                if not self.word_done and dt>=6*self.dot and self.text and not self.text.endswith(' '):self.text+=' ';self.word_done=True
        self.pending=self.pending[pos:]
