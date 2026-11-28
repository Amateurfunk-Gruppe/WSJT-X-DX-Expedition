# -*- coding: utf-8 -*-
"""Senden wie WSJT-X:
- Signal: decoder/dxm_ft8tx.exe ruft die WSJT-X-Routinen genft8 + gen_ft8wave auf
  (79 Töne, 48000 Hz, BT 2,0) – genau wie mainwindow.cpp.
- Zeitablauf wie Modulator.cpp: Ton beginnt 0,5 s nach Periodenbeginn (FT8). Bei spätem Start
  wird der Anfang übersprungen, damit das Signal zeitlich richtig liegt.
- Pegel: Pwr-Regler = Dämpfung in dB (wie WSJT-X outAttenuation, 0,1 dB je Schritt).
- Ausgabe auf das in WS eingestellte Wiedergabegerät (Windows waveOut, 48 kHz, 16 Bit).
"""
import ctypes
import os
import subprocess
import tempfile
import threading
import time

import dxm_zeit

try:
    import numpy as np
except ImportError:
    np = None

from PyQt5.QtCore import QObject, pyqtSignal

import dxm_empfang as E

HIER = os.path.dirname(os.path.abspath(__file__))
RATE = 48000
PERIODE = 15.0
DELAY_MS = 500                 # Modulator.cpp: FT8 (nsps 1920) delay_ms = 500
WHDR_DONE = 0x00000001


def tx_exe():
    if os.environ.get("DXM_TXEXE"):
        return os.environ["DXM_TXEXE"]
    return os.path.join(HIER, "decoder", "dxm_ft8tx.exe" if os.name == "nt" else "dxm_ft8tx")


def erzeugen(nachricht, f0):
    """(gesendete Nachricht, float32-Abtastwerte) oder Fehler (Exception)."""
    datei = os.path.join(tempfile.gettempdir(), "dxe_tx_%d.f32" % os.getpid())
    r = subprocess.run([tx_exe(), nachricht[:37], "%.1f" % f0, datei], capture_output=True, text=True, timeout=10,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    gesendet = ""
    for z in r.stdout.splitlines():
        if z.startswith("SENT "):
            gesendet = z[5:].strip()
    if r.returncode != 0 or not os.path.isfile(datei):
        raise RuntimeError("FT8-Signal konnte nicht erzeugt werden: %s" % (r.stderr.strip() or r.returncode))
    welle = np.fromfile(datei, dtype=np.float32)
    try:
        os.remove(datei)
    except OSError:
        pass
    return gesendet, welle


def ton(f0, sekunden):
    """Dauerton für „Abstimmen“ (WSJT-X Tune: Ton auf der Tx-Frequenz)."""
    t = np.arange(int(RATE * sekunden)) / RATE
    return np.sin(2 * np.pi * f0 * t).astype(np.float32)


def ausgabe_finden(name):
    liste = E.ausgabe_geraete()
    if not liste:
        return None, liste
    if not name:
        return None, liste                        # WAVE_MAPPER = Standardgerät
    for i, n in enumerate(liste):
        if n == name or name.startswith(n.rstrip()) or n.startswith(name[:31].rstrip()):
            return i, liste
    low = name.lower()
    for i, n in enumerate(liste):
        if "usb audio codec" in low and "usb audio codec" in n.lower():
            return i, liste
    return None, liste


class WinMMAusgabe:
    """Spielt 16-Bit-Mono-Ton auf einem Windows-Wiedergabegerät."""

    def __init__(self, index):
        self.index = 0xFFFFFFFF if index is None else index      # WAVE_MAPPER
        self.w = ctypes.WinDLL("winmm")
        w = self.w
        w.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint, ctypes.POINTER(E.WAVEFORMATEX),
                                  ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint]
        for f in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite"):
            getattr(w, f).argtypes = [ctypes.c_void_p, ctypes.POINTER(E.WAVEHDR), ctypes.c_uint]
        for f in ("waveOutReset", "waveOutClose"):
            getattr(w, f).argtypes = [ctypes.c_void_p]
        self.h = None

    def spielen(self, welle, pegel, stop_event):
        """Spielt in Stücken von 0,1 s; jedes Stück bekommt den aktuellen Pwr-Wert (wie WSJT-X: sofort wirksam)."""
        fmt = E.WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
        h = ctypes.c_void_p()
        r = self.w.waveOutOpen(ctypes.byref(h), self.index, ctypes.byref(fmt), 0, 0, 0)
        if r != 0:
            raise RuntimeError("Wiedergabegerät lässt sich nicht öffnen (Fehler %d)" % r)
        self.h = h
        STUECK = RATE // 10
        n_puffer = 4
        hdrs = [E.WAVEHDR() for _ in range(n_puffer)]
        bufs = [ctypes.create_string_buffer(STUECK * 2) for _ in range(n_puffer)]
        belegt = [False] * n_puffer
        pos = 0
        try:
            while True:
                if stop_event.is_set():
                    break
                for k in range(n_puffer):
                    if belegt[k] and (hdrs[k].dwFlags & WHDR_DONE):
                        self.w.waveOutUnprepareHeader(h, ctypes.byref(hdrs[k]), ctypes.sizeof(hdrs[k]))
                        belegt[k] = False
                    if not belegt[k] and pos < len(welle):
                        teil = pegel(welle[pos:pos + STUECK])
                        pos += STUECK
                        ctypes.memmove(bufs[k], teil, len(teil))
                        hdrs[k] = E.WAVEHDR()
                        hdrs[k].lpData = ctypes.cast(bufs[k], ctypes.c_void_p)
                        hdrs[k].dwBufferLength = len(teil)
                        self.w.waveOutPrepareHeader(h, ctypes.byref(hdrs[k]), ctypes.sizeof(hdrs[k]))
                        self.w.waveOutWrite(h, ctypes.byref(hdrs[k]), ctypes.sizeof(hdrs[k]))
                        belegt[k] = True
                if pos >= len(welle) and not any(belegt):
                    break
                time.sleep(0.01)
        finally:
            self.w.waveOutReset(h)
            for k in range(n_puffer):
                if belegt[k]:
                    self.w.waveOutUnprepareHeader(h, ctypes.byref(hdrs[k]), ctypes.sizeof(hdrs[k]))
            self.w.waveOutClose(h)
            self.h = None


class TestAusgabe:
    """Ohne Windows/Soundkarte (Tests): schreibt WAV und wartet die Spieldauer ab."""

    def spielen(self, welle, pegel, stop_event):
        import wave
        ziel = os.environ.get("DXM_TXWAV") or os.path.join(tempfile.gettempdir(), "dxe_gesendet.wav")
        STUECK = RATE // 10
        with wave.open(ziel, "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(RATE)
            for pos in range(0, len(welle), STUECK):
                if stop_event.is_set():
                    break
                f.writeframes(pegel(welle[pos:pos + STUECK]))
                time.sleep(0.1 / float(os.environ.get("DXM_TXSCHNELL", "1")))


class Sender(QObject):
    """Führt eine Aussendung aus: PTT an, Ton im richtigen Moment, PTT aus."""
    beginn = pyqtSignal(str)            # gesendete Nachricht
    ende = pyqtSignal(str, bool)        # Nachricht, abgebrochen?
    fehler = pyqtSignal(str)

    def __init__(self, c, cat, log=print):
        super().__init__()
        self.c, self.cat, self.log = c, cat, log
        self.stop = threading.Event()
        self.thread = None
        self.daempfung_db = 0.0         # Pwr-Regler

    def laeuft(self):
        return self.thread is not None and self.thread.is_alive()

    def _ausgabe(self):
        if os.name != "nt" or os.environ.get("DXM_TESTAUDIO"):
            return TestAusgabe()
        idx, _ = ausgabe_finden(self.c.get("SoundOutName", ""))
        return WinMMAusgabe(idx)

    def _pcm(self, welle):
        amp = 32767.0 * (10 ** (-self.daempfung_db / 20.0))
        return np.clip(welle * amp, -32768, 32767).astype("<i2").tobytes()

    def senden(self, nachricht, f0, periode_start):
        """Nachricht in der Periode ab periode_start (Unix-Sekunden) senden."""
        if self.laeuft():
            return
        self.stop.clear()
        self.thread = threading.Thread(target=self._lauf, args=(nachricht, f0, periode_start, False), daemon=True)
        self.thread.start()

    def abstimmen(self, f0, sekunden):
        if self.laeuft():
            return
        self.stop.clear()
        self.thread = threading.Thread(target=self._lauf, args=("Tune", f0, None, sekunden), daemon=True)
        self.thread.start()

    def anhalten(self):
        self.stop.set()

    def _lauf(self, nachricht, f0, periode_start, tune):
        gesendet = nachricht
        try:
            if tune:
                welle = ton(f0, tune)
                start_ab = 0
            else:
                gesendet, welle = erzeugen(nachricht, f0)
                # Modulator.cpp: mstr = ms in die Periode; Ton ab delay_ms, sonst Anfang überspringen
                mstr = (dxm_zeit.jetzt() - periode_start) * 1000.0
                start_ab = 0
                warten = (DELAY_MS - mstr) / 1000.0
                if warten < 0:
                    start_ab = int(-warten * RATE)
                    warten = 0
            self.cat.ptt(True)
            self.beginn.emit(gesendet)
            if not tune:
                # PTT mindestens TxDelay vor dem Ton (WS: TxDelay 0,2 s)
                vor = float(self.c.get("TxDelay", 0.2) or 0.2)
                ziel = time.time() + max(warten, vor)
                while time.time() < ziel and not self.stop.is_set():
                    time.sleep(0.005)
                # erst jetzt genau rechnen, wie weit wir schon in der Periode sind (Modulator.cpp: m_ic)
                mstr = (dxm_zeit.jetzt() - periode_start) * 1000.0
                start_ab = max(0, int((mstr - DELAY_MS) * RATE / 1000.0))
            else:
                time.sleep(float(self.c.get("TxDelay", 0.2) or 0.2))
            if not self.stop.is_set() and start_ab < len(welle):
                self._ausgabe().spielen(welle[start_ab:], self._pcm, self.stop)
        except Exception as e:
            self.log("Senden: %s" % e)
            try:
                self.fehler.emit(str(e))
            except RuntimeError:
                pass
        finally:
            self.cat.ptt(False)
            try:
                self.ende.emit(gesendet, self.stop.is_set())
            except RuntimeError:
                pass
