"""Streaming decoders and Martin SSTV encoder. PCM is mono, 16 kHz."""

import numpy as np

RATE = 16000
from sstv_codec import SSTVReceiver as Martin, encode_sstv


def samples(t):
    return round(RATE * t)


def frequencies(pcm):
    x = np.pad(pcm.astype(float), (128, 128), mode="reflect")
    spec = np.fft.fft(x)
    spec[1 : (len(x) + 1) // 2] *= 2
    spec[len(x) // 2 + 1 :] = 0
    z = np.fft.ifft(spec)
    hz = np.angle(z[1:] * np.conj(z[:-1])) * (RATE / (2 * np.pi))
    return np.convolve(hz, np.ones(3) / 3, mode="same")[127 : 127 + len(pcm)]


class Radiofax:
    def __init__(self, ioc, lpm, manual=False):
        self.width = round(np.pi * ioc)
        self.n = samples(60 / lpm)
        self.apt = 300 if ioc == 576 else 675
        self.phase = "image" if manual else "wait"
        self.buf = np.empty(0)
        self.lines = []
        self.offset = 0
        self.status = "WEFAX · APT"
        self.row = 0
        self.start = self.stop = 0
        self.locked = False

    @property
    def image(self):
        return np.array(self.lines) if self.lines else None

    def feed(self, hz):
        self.buf = np.concatenate((self.buf, hz))
        while len(self.buf) >= self.n:
            line = self.buf[: self.n]
            self.buf = self.buf[self.n :]
            bw = line > 1900
            rate = np.count_nonzero(bw[1:] != bw[:-1]) * RATE / (2 * self.n)
            self.start = self.start + 1 if abs(rate - self.apt) < self.apt * 0.12 else 0
            self.stop = self.stop + 1 if abs(rate - 450) < 36 else 0
            if self.phase == "wait" and self.start >= 3:
                self.phase = "phase"
                self.locked = False
                self.row = 0
                self.lines = []
            if self.phase == "wait":
                continue
            if self.stop >= 3:
                self.phase = "wait"
                self.status = "WEFAX · APT STOP"
                if self.row >= 2:
                    del self.lines[-2:]
                    self.row = len(self.lines)
                return True
            if self.phase == "phase":
                white = np.mean(bw)
                if 0.025 < min(white, 1 - white) < 0.09:
                    pulses = np.where(bw if white < 0.5 else ~bw)[0]
                    self.offset = round(
                        (np.angle(np.exp(2j * np.pi * pulses / self.n).mean()) % (2 * np.pi))
                        * self.n
                        / (2 * np.pi)
                    )
                    self.locked = True
                    continue
                if not self.locked:
                    continue
                self.phase = "image"
            grey = np.clip((np.roll(line, -self.offset) - 1500) * 255 / 800, 0, 255)
            self.lines.append(
                np.interp(
                    np.arange(self.width) * self.n / self.width, np.arange(self.n), grey
                ).astype(np.uint8)
            )
            self.row += 1
            self.status = f"WEFAX · {self.row}"
            if self.row >= 2400:
                self.phase = "wait"
                return True
        return False
