"""16 kHz microphone processing, one 5 ms UDP period per call."""
import numpy as np


# Speech bands in Hz, including DC and the 16 kHz stream's Nyquist edge.
EQ_EDGES = (0, 125, 250, 500, 1000, 2000, 3000, 5000, 8000)

def mic_eq_values(prefs):
    return tuple(max(-12,min(12,int(prefs.value(f"mic_eq_{i}",0)))) for i in range(8))

class VoiceProcessor:
    hop = 80
    size = 320

    def __init__(self):
        # Four shifted Hann windows sum to 2. Analysis and synthesis each
        # supply one square root, giving unity gain without spectral changes.
        self.window = np.sqrt(np.hanning(self.size + 1)[:-1])
        hz = np.fft.rfftfreq(self.size, 1/16000)
        self.eq_curve = None
        self.hz = hz
        self.presence = np.interp(hz, [0, 900, 1800, 3000, 3900, 8000],
                                  [0, 0, 1, 1, 0, 0])
        self.cutoffs = {n: 1/np.sqrt(1+(hz/n)**8) for n in (2400,2700,3000,3400,4000)}
        self.noise = np.full(hz.size, 1.0)
        self.reset()

    def set_equalizer(self, gains):
        # Crossfade neighbouring gains through a short transition at each boundary.
        # Publish one immutable curve to the audio callback.
        if not any(gains):
            self.eq_curve = None
            return
        points = [0]
        levels = [gains[0]]
        for i,edge in enumerate(EQ_EDGES[1:-1],1):
            width = min(edge-EQ_EDGES[i-1], EQ_EDGES[i+1]-edge) / 4
            points.extend([edge-width, edge+width])
            levels.extend([gains[i-1], gains[i]])
        points.append(EQ_EDGES[-1])
        levels.append(gains[-1])
        self.eq_curve = 10 ** (np.interp(self.hz, points, levels) / 20)

    def reset(self):
        self.input = np.zeros(self.size)
        self.output = np.zeros(self.size)
        self.smooth = np.ones_like(self.noise)
        self.lowest = np.full_like(self.noise, np.inf)
        self.blocks = 0

    def process(self, block, reduction, presence, cutoff=0):
        self.input[:-self.hop] = self.input[self.hop:]
        self.input[-self.hop:] = np.frombuffer(block, '<i2')
        spectrum = np.fft.rfft(self.input * self.window)
        power = spectrum.real**2 + spectrum.imag**2
        # Use a running spectral minimum. A continuous vowel must not
        # immediately raise the noise estimate and erase quiet consonants.
        self.smooth = .82*self.smooth + .18*power
        self.blocks += 1
        if self.blocks > 8:
            np.minimum(self.lowest, self.smooth, out=self.lowest)
        if self.blocks >= 64:
            self.noise = np.maximum(1., .55*self.noise + .45*1.35*self.lowest)
            self.lowest.fill(np.inf)
            self.blocks = 0
        floor = 10**(-reduction/20)
        mask = np.sqrt(np.clip(1 - 1.65*self.noise / np.maximum(self.smooth, 1.), floor**2, 1.))
        mask = np.convolve(np.pad(mask, 1, mode='edge'), [.25, .5, .25], mode='valid')
        shaped = spectrum * mask * 10**(self.presence * presence/20)
        curve = self.eq_curve
        if curve is not None:
            shaped *= curve
        if cutoff in self.cutoffs:
            shaped *= self.cutoffs[cutoff]
        self.output += .5*self.window * np.fft.irfft(shaped, n=self.size)
        pcm = self.output[:self.hop].copy()
        self.output[:-self.hop] = self.output[self.hop:]
        self.output[-self.hop:] = 0
        return pcm
