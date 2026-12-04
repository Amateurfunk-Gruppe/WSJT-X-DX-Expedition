"""
WSJT-X DX Expedition – eigener Empfang (Schritt 1 der eigenständigen WSJT-X)

Liest den Ton direkt von der Soundkarte des Funkgeräts (Windows, nur Python-Bordmittel über
winmm/ctypes – keine Zusatzpakete), teilt ihn in die 15-Sekunden-Perioden von FT8 auf
und lässt jede Periode vom Decoder (decoder/dxm_ft8.exe, aus dem WSJT-X-Quelltext) auswerten.

Zum Testen ohne Soundkarte: Umgebungsvariable DXM_TESTAUDIO auf einen Ordner mit
15-Sekunden-WAV-Dateien (12 kHz, mono, 16 Bit) setzen. Sie werden im UTC-Takt abgespielt.
"""

import array
import base64
import ctypes
import glob
import math
import os
import subprocess
import tempfile
import threading
import time

import dxm_modi
import dxm_zeit
import wave

RATE = 12000            # FT8 rechnet mit 12 000 Abtastungen pro Sekunde
PERIODE = 15            # Sekunden
BLOCK = RATE // 10      # 0,1 s pro Soundkarten-Puffer
DECODE_NACH = 14.3      # so viele Sekunden nach Periodenbeginn wird decodiert (wie WSJT-X kurz vor Ende)

# Standard-FT8-Frequenzen aus WSJT-X (models/FrequencyList.cpp)
FT8_FREQ = {"160m": 1840000, "80m": 3573000, "60m": 5357000, "40m": 7074000, "30m": 10136000,
            "20m": 14074000, "17m": 18100000, "15m": 21074000, "12m": 24915000, "10m": 28074000,
            "6m": 50313000, "4m": 70154000, "2m": 144174000, "70cm": 432174000}


# ---------------------------------------------------------------------------
# Soundkarte (Windows winmm)
# ---------------------------------------------------------------------------
WAVE_FORMAT_PCM = 1
WHDR_DONE = 0x01
CALLBACK_NULL = 0


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort),
                ("nSamplesPerSec", ctypes.c_uint), ("nAvgBytesPerSec", ctypes.c_uint),
                ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort), ("cbSize", ctypes.c_ushort)]


class WAVEHDR(ctypes.Structure):
    pass


WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_uint), ("dwBytesRecorded", ctypes.c_uint),
                    ("dwUser", ctypes.c_size_t), ("dwFlags", ctypes.c_uint), ("dwLoops", ctypes.c_uint),
                    ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", ctypes.c_size_t)]


class WAVEINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort), ("vDriverVersion", ctypes.c_uint),
                ("szPname", ctypes.c_wchar * 32), ("dwFormats", ctypes.c_uint), ("wChannels", ctypes.c_ushort),
                ("wReserved1", ctypes.c_ushort)]


def _winmm():
    w = ctypes.WinDLL("winmm")
    w.waveInGetNumDevs.restype = ctypes.c_uint
    w.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(WAVEINCAPSW), ctypes.c_uint]
    w.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint, ctypes.POINTER(WAVEFORMATEX),
                             ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint]
    for f in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
        getattr(w, f).argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), ctypes.c_uint]
    for f in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
        getattr(w, f).argtypes = [ctypes.c_void_p]
    return w


def geraete():
    """Aufnahmegeräte als Liste von Namen (Reihenfolge = Gerätenummer)."""
    if os.environ.get("DXM_TESTAUDIO"):
        return ["Testquelle (WAV-Dateien)"]
    if os.name != "nt":
        return []
    w = _winmm()
    namen = []
    for i in range(w.waveInGetNumDevs()):
        caps = WAVEINCAPSW()
        if w.waveInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            namen.append(caps.szPname)
    return namen


class WAVEOUTCAPSW(ctypes.Structure):
    _fields_ = [("wMid", ctypes.c_ushort), ("wPid", ctypes.c_ushort), ("vDriverVersion", ctypes.c_uint),
                ("szPname", ctypes.c_wchar * 32), ("dwFormats", ctypes.c_uint), ("wChannels", ctypes.c_ushort),
                ("wReserved1", ctypes.c_ushort), ("dwSupport", ctypes.c_uint)]


def ausgabe_geraete():
    """Wiedergabegeräte (für Senden, Schritt 2) als Liste von Namen."""
    if os.environ.get("DXM_TESTAUDIO"):
        return ["Testausgabe"]
    if os.name != "nt":
        return []
    w = _winmm()
    namen = []
    for i in range(w.waveOutGetNumDevs()):
        caps = WAVEOUTCAPSW()
        if w.waveOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            namen.append(caps.szPname)
    return namen


def com_ports():
    """Serielle Schnittstellen (COMx) aus der Windows-Registry."""
    if os.name != "nt":
        return []
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
    except OSError:
        return []
    ports, i = [], 0
    while True:
        try:
            ports.append(str(winreg.EnumValue(k, i)[1])); i += 1
        except OSError:
            break
    return sorted(set(ports), key=lambda x: (len(x), x))


def geraet_finden(name):
    """Nummer des Geräts zu einem Namen (Windows kürzt Namen auf 31 Zeichen)."""
    liste = geraete()
    if not liste:
        return None, liste
    if not name:
        return 0, liste
    for i, n in enumerate(liste):
        if n == name or name.startswith(n.rstrip()) or n.startswith(name[:31].rstrip()):
            return i, liste
    low = name.lower()
    for i, n in enumerate(liste):
        if "usb audio codec" in low and "usb audio codec" in n.lower():
            return i, liste
    return None, liste


class WinMMQuelle:
    """Liest 16-Bit-Mono-Ton von einem Windows-Aufnahmegerät."""

    def __init__(self, index):
        self.index = index
        self.w = _winmm()
        self.h = ctypes.c_void_p()
        self.faktor = 1
        self.puffer, self.koepfe, self.naechster = [], [], 0

    def _oeffnen(self, rate):
        fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, rate, rate * 2, 2, 16, 0)
        return self.w.waveInOpen(ctypes.byref(self.h), self.index, ctypes.byref(fmt), 0, 0, CALLBACK_NULL)

    def start(self):
        err = self._oeffnen(RATE)
        if err != 0:                     # manche Treiber können keine 12 kHz: dann 48 kHz und selbst herunterteilen
            err = self._oeffnen(48000)
            self.faktor = 4
        if err != 0:
            raise OSError(f"Soundkarte lässt sich nicht öffnen (Fehler {err})")
        groesse = BLOCK * self.faktor * 2
        for _ in range(16):
            buf = ctypes.create_string_buffer(groesse)
            hdr = WAVEHDR()
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = groesse
            self.w.waveInPrepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.w.waveInAddBuffer(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.puffer.append(buf)
            self.koepfe.append(hdr)
        self.w.waveInStart(self.h)

    def lesen(self):
        """Alle fertigen Puffer der Reihe nach abholen und gleich wieder einreihen."""
        out = array.array("h")
        for _ in range(len(self.koepfe)):
            hdr = self.koepfe[self.naechster]
            if not hdr.dwFlags & WHDR_DONE:
                break
            daten = self.puffer[self.naechster].raw[:hdr.dwBytesRecorded]
            hdr.dwBytesRecorded = 0
            hdr.dwFlags &= ~WHDR_DONE
            self.w.waveInAddBuffer(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.naechster = (self.naechster + 1) % len(self.koepfe)
            a = array.array("h")
            a.frombytes(daten[:len(daten) // 2 * 2])
            if self.faktor > 1:          # 48 kHz -> 12 kHz (Mittelwert über 4 Werte)
                f = self.faktor
                a = array.array("h", (sum(a[i:i + f]) // f for i in range(0, len(a) - f + 1, f)))
            out.extend(a)
        return out

    def stop(self):
        try:
            self.w.waveInReset(self.h)
            for hdr in self.koepfe:
                self.w.waveInUnprepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.w.waveInClose(self.h)
        except Exception:
            pass


class TestQuelle:
    """Spielt WAV-Dateien im UTC-Takt ab (für Tests ohne Soundkarte)."""

    def __init__(self, ordner):
        self.dateien = sorted(glob.glob(os.path.join(ordner, "*.wav")))
        self.daten = []
        for d in self.dateien:
            with wave.open(d, "rb") as wf:
                a = array.array("h"); a.frombytes(wf.readframes(wf.getnframes()))
                a.extend([0] * max(0, RATE * PERIODE - len(a)))
                self.daten.append(a[:RATE * PERIODE])
        self.pos = None

    def start(self):
        if not self.daten:
            raise OSError("Testquelle: keine WAV-Dateien")
        self.pos = int(time.time() * RATE)

    def lesen(self):
        jetzt = int(time.time() * RATE)
        out = array.array("h")
        while self.pos < jetzt:
            p = self.pos // (RATE * PERIODE)
            off = self.pos - p * RATE * PERIODE
            n = min(jetzt - self.pos, RATE * PERIODE - off)
            out.extend(self.daten[p % len(self.daten)][off:off + n])
            self.pos += n
        return out

    def stop(self):
        pass


# ---------------------------------------------------------------------------
# Empfänger: Takt, Puffer, Decoder
# ---------------------------------------------------------------------------
class Empfaenger:
    def __init__(self, decoder_exe, melden, log):
        self.decoder_exe = decoder_exe      # Funktion -> Pfad zur exe
        self.melden = melden                # melden(ereignis, daten)
        self.log = log
        self.lock = threading.Lock()
        self.einst = {"aktiv": False, "geraet": "", "tiefe": 3, "dial": 28074000, "rx_df": 1500, "tx_df": 1500,
                      "call": "", "grid": "", "fmin": 200, "fmax": 4000,
                      "mode": "FT8", "periode": 15.0, "sub": 0, "dx_call": "", "dx_grid": ""}
        self.quelle = None
        self.thread = None
        self.laeuft = False
        self.fehler = ""
        self.geraet_name = ""
        self.pegel = -99.0
        self.ton = array.array("h")       # die letzten 40 s
        self.t_ende = 0.0                 # Systemzeit der letzten Abtastung
        self.t_start = None
        self.anzahl = 0
        self.letzte_periode = None
        self.decodes_letzte = 0
        self.audio_aus = array.array("h")  # für den Wasserfall
        self.verstaerkung = 1.0            # NF-Regler (Software, ohne Windows-Einstellungen)
        self.uebersteuert = 0              # Anzahl begrenzter Abtastwerte im letzten Block

    def nf_setzen(self, db):
        self.verstaerkung = 10 ** (float(db) / 20.0)

    def _nf(self, neu):
        g = self.verstaerkung
        if abs(g - 1.0) < 1e-3 or not neu:
            self.uebersteuert = 0
            return neu
        try:
            import numpy as np
            a = np.frombuffer(neu, dtype=np.int16).astype(np.float32) * g
            self.uebersteuert = int(np.count_nonzero(np.abs(a) > 32767))
            out = array.array("h")
            out.frombytes(np.clip(a, -32768, 32767).astype(np.int16).tobytes())
            return out
        except ImportError:
            werte = [int(x * g) for x in neu]
            self.uebersteuert = sum(1 for x in werte if x > 32767 or x < -32768)
            return array.array("h", (max(-32768, min(32767, x)) for x in werte))

    # ----- Einstellungen -----
    def setzen(self, neu):
        with self.lock:
            alt = dict(self.einst)
            for k in ("geraet", "call", "grid", "mode", "dx_call", "dx_grid"):
                if k in neu:
                    self.einst[k] = str(neu[k] or "")[:80]
            for k in ("periode",):
                if k in neu:
                    try:
                        self.einst[k] = float(neu[k])
                    except (TypeError, ValueError):
                        pass
            for k in ("tiefe", "dial", "rx_df", "tx_df", "fmin", "fmax", "sub", "ap", "fortschritt", "ftol", "mtd"):
                if k in neu:
                    try:
                        self.einst[k] = int(neu[k])
                    except (TypeError, ValueError):
                        pass
            if isinstance(neu.get("mtd_param"), dict):
                self.einst["mtd_param"] = dict(neu["mtd_param"])
            if self.einst.get("mtd") and not alt.get("mtd"):     # neu eingeschaltet: gleich wieder versuchen
                self._mtd_pause_bis = 0
                self._mtd_fehlt_gemeldet = False
            if "aktiv" in neu:
                self.einst["aktiv"] = bool(neu["aktiv"])
        e = self.einst
        if e["aktiv"] and (not self.laeuft or e["geraet"] != alt["geraet"]):
            self.stoppen()
            self.starten()
        elif not e["aktiv"] and self.laeuft:
            self.stoppen()
        self.status_melden()

    def zustand(self):
        e = self.einst
        return {"aktiv": e["aktiv"], "laeuft": self.laeuft, "geraet": self.geraet_name or e["geraet"],
                "fehler": self.fehler, "pegel": round(self.pegel, 1), "dial": e["dial"], "tiefe": e["tiefe"],
                "rx_df": e["rx_df"], "tx_df": e["tx_df"], "decodes": self.decodes_letzte,
                "geraete": geraete()}

    def status_melden(self):
        self.melden("empfang", self.zustand())

    # ----- Start/Stopp -----
    def starten(self):
        self.fehler = ""
        try:
            if os.environ.get("DXM_TESTAUDIO"):
                self.quelle = TestQuelle(os.environ["DXM_TESTAUDIO"])
                self.geraet_name = "Testquelle (WAV-Dateien)"
            else:
                if os.name != "nt":
                    raise OSError("Eigener Empfang geht nur unter Windows")
                idx, liste = geraet_finden(self.einst["geraet"])
                if idx is None:
                    raise OSError("Aufnahmegerät nicht gefunden: " + (self.einst["geraet"] or "–") +
                                  (" · vorhanden: " + ", ".join(liste) if liste else ""))
                self.quelle = WinMMQuelle(idx)
                self.geraet_name = liste[idx]
            self.quelle.start()
        except Exception as ex:
            self.fehler = str(ex)
            self.log(f"Eigener Empfang: {self.fehler}")
            self.quelle = None
            self.laeuft = False
            return
        self.ton = array.array("h")
        self.t_start = None
        self.anzahl = 0
        self.laeuft = True
        self.thread = threading.Thread(target=self.schleife, daemon=True)
        self.thread.start()
        self.log(f"Eigener Empfang läuft: {self.geraet_name}")

    def stoppen(self):
        if self.laeuft:
            self.laeuft = False
            if self.thread:
                self.thread.join(timeout=2)
            if self.quelle:
                self.quelle.stop()
            self.quelle = None
            self.log("Eigener Empfang gestoppt.")

    # ----- Hauptschleife -----
    def schleife(self):
        naechstes_audio = 0
        while self.laeuft:
            time.sleep(0.03)
            try:
                neu = self.quelle.lesen()
            except Exception as ex:
                self.fehler = f"Soundkarte: {ex}"
                self.log(self.fehler)
                self.laeuft = False
                self.status_melden()
                return
            jetzt = dxm_zeit.jetzt()            # mit Uhrzeit-Korrektur (Einstellungen → Uhrzeit)
            if neu:
                neu = self._nf(neu)
                # Zeit der Abtastungen aus der Anzahl führen, bei mehr als 0,25 s Abweichung nachstellen
                if self.t_start is None:
                    self.t_start = jetzt - len(neu) / RATE
                self.anzahl += len(neu)
                soll = self.t_start + self.anzahl / RATE
                if abs(jetzt - soll) > 0.25:
                    self.t_start += jetzt - soll
                    soll = jetzt
                self.t_ende = soll
                self.ton.extend(neu)
                halten = int(RATE * max(40, self.einst.get("periode", 15) + 15))
                if len(self.ton) > halten:
                    del self.ton[:len(self.ton) - halten]
                self.audio_aus.extend(neu)
                quadrat = sum(x * x for x in neu[::8]) / max(1, len(neu[::8]))
                self.pegel = 10 * math.log10(quadrat / 32768.0 ** 2 + 1e-12)
            # Ton für den Wasserfall etwa 5-mal pro Sekunde
            if jetzt >= naechstes_audio and len(self.audio_aus):
                naechstes_audio = jetzt + 0.2
                daten = self.audio_aus.tobytes()
                self.audio_aus = array.array("h")
                try:
                    self.melden("audio", {"t": int(self.t_ende * 1000), "rate": RATE,
                                          "pcm": base64.b64encode(daten).decode("ascii"), "pegel": round(self.pegel, 1),
                                          "clip": self.uebersteuert})
                except RuntimeError:          # Programm wird gerade beendet
                    return
            # Periode decodieren (Länge und Zeitpunkt je Betriebsart, siehe dxm_modi)
            mode, plen = self.einst.get("mode", "FT8"), float(self.einst.get("periode", 15) or 15)
            periode = int(jetzt // plen)
            schluessel = (mode, plen, periode)
            if (jetzt - periode * plen >= dxm_modi.decode_nach(mode, plen) and self.letzte_periode != schluessel
                    and self.t_start is not None):
                self.letzte_periode = schluessel
                stueck = self.periode_holen(periode * plen, plen)
                if stueck is not None:
                    threading.Thread(target=self.decodieren, args=(periode * plen, stueck, mode, plen),
                                     daemon=True).start()

    def periode_holen(self, t0, plen=PERIODE):
        """Die Abtastungen ab Periodenbeginn t0 (fehlende Stellen bleiben 0)."""
        n = int(RATE * plen)
        out = array.array("h", bytes(2 * n))
        anfang = self.t_ende - len(self.ton) / RATE        # Zeit der ältesten Abtastung im Puffer
        von = int(round((t0 - anfang) * RATE))
        if von + n <= 0:
            return None
        q0 = max(0, von)
        q1 = min(len(self.ton), von + n)
        if q1 - q0 < RATE * min(5, plen * 0.5):     # zu wenig Ton: nicht decodieren
            return None
        out[q0 - von:q1 - von] = self.ton[q0:q1]
        return out

    def decodieren(self, t0, stueck, mode="FT8", plen=PERIODE):
        if mode != "FT8":
            return self.decodieren_jt9(t0, stueck, mode, plen)
        if self.einst.get("mtd") and self.decodieren_mtd(t0, stueck):
            return
        exe = self.decoder_exe()
        if not os.path.isfile(exe):
            self.fehler = "Decoder fehlt (Ordner „decoder“)"
            self.status_melden()
            return
        e = dict(self.einst)
        ordner = os.path.join(tempfile.gettempdir(), "dxm_empfang")
        os.makedirs(ordner, exist_ok=True)
        name = time.strftime("%y%m%d_%H%M%S", time.gmtime(t0)) + ".wav"
        pfad = os.path.join(ordner, name)
        with wave.open(pfad, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
            wf.writeframes(stueck.tobytes())
        grund = [pfad, str(e["rx_df"]), e["call"] or "-", str(e["tiefe"]), str(e["fmin"]), str(e["fmax"])]
        # AP wie WSJT-X (Decode → Enable AP): mit DX-Rufzeichen, QSO-Stand und Tx-Frequenz
        zusatz = [str(int(e.get("ap", 1))), ((e.get("dx_call") or "-").split() or ["-"])[0][:12],
                  str(int(e.get("fortschritt", 0))), str(int(e.get("tx_df", e["rx_df"])))]
        # a8 (Locator der Gegenstation) und a7 (Decodes der vorigen Perioden) wie im Dauerbetrieb von WSJT-X:
        # der Decoder startet je Periode neu und merkt sich die vorigen Perioden in a7.dat.
        # Nach Bandwechsel oder längerer Pause (über 40 s) gilt die Datei nicht mehr.
        a7 = os.path.join(ordner, "a7.dat")
        if getattr(self, "_a7_dial", None) != e["dial"] or (os.path.isfile(a7) and time.time() - os.path.getmtime(a7) > 40):
            try:
                os.remove(a7)
            except OSError:
                pass
        self._a7_dial = e["dial"]
        dxg = (e.get("dx_grid") or "").strip().upper()
        zusatz += [dxg[:6] if len(dxg) >= 4 else "-", a7]
        vorher = os.path.join(os.path.dirname(exe), "dxm_ft8_vorher" + (".exe" if os.name == "nt" else ""))
        r = None
        for prog, args in ((exe, grund + zusatz), (vorher, grund)):
            if r is not None or not os.path.isfile(prog):
                continue
            try:
                r = subprocess.run([prog] + args, capture_output=True, text=True, timeout=25,
                                   creationflags=0x08000000 if os.name == "nt" else 0)
            except (OSError, subprocess.TimeoutExpired) as ex:
                self.log(f"Decoder-Fehler ({os.path.basename(prog)}): {ex}")
                r = None
                continue
            if "ENDE" not in r.stdout:
                # neuer Decoder läuft nicht richtig: einmal mit dem vorigen (dxm_ft8_vorher) versuchen
                self.log("Decoder %s ohne Ergebnis (Code %s): %s" % (os.path.basename(prog), r.returncode,
                                                                    (r.stderr or r.stdout)[-200:].strip()))
                r = None
        try:
            os.remove(pfad)
        except OSError:
            pass
        if r is None:
            return
        t_ms = int((t0 % 86400) * 1000)
        n = 0
        for zeile in r.stdout.splitlines():
            teile = zeile.split("|", 7)
            if len(teile) != 8 or not teile[0].isdigit():
                continue
            art, snr, dt, df, nsync, ap, q, msg = teile
            try:
                snr_roh = float(snr)
                d = {"ts": int(t0 * 1000), "snr": max(-25, int(round(snr_roh))), "snr_roh": snr_roh,
                     "dt": round(float(dt), 2), "dt_roh": float(dt), "df": int(df), "mode": "FT8", "mode_zeichen": "~",
                     "msg": msg.strip(), "new": True, "dial": e["dial"], "id": "DXE", "t_ms": t_ms,
                     "ap": int(ap), "q": float(q), "nsync": int(nsync), "art": int(art),
                     "low_confidence": int(ap) > 0 and float(q) < 0.17}
            except ValueError:
                continue
            if not d["msg"]:
                continue
            if d["art"] == 0:
                n += 1
                self.melden("eigen_decode", d)
            else:
                self.melden("eigen_falsch", d)
        self.decodes_letzte = n
        self.melden("fertig", {"t0": t0})      # alle Dekodierungen dieser Periode sind gemeldet
        self.status_melden()

    def decodieren_mtd(self, t0, stueck):
        """FT8 mit dem Mehrkern-Decoder aus WS/WSJT-X (jt9 -8 -M, Menü Decode → Use multithreaded FT8 decoder).

        Liefert False, wenn er fehlt oder nicht läuft – dann dekodiert der eigene Decoder diese Periode."""
        if time.time() < getattr(self, "_mtd_pause_bis", 0):
            return False                  # lief eben nicht: einige Minuten den eigenen Decoder nehmen
        prog = dxm_modi.jt9_mtd()
        if not prog:
            if not getattr(self, "_mtd_fehlt_gemeldet", False):
                self._mtd_fehlt_gemeldet = True
                self.log("Mehrkern-Decoder: kein jt9 mit Mehrkern-Decoder gefunden (WS oder WSJT-X ab 3.0) – "
                         "es dekodiert der eigene Decoder.")
            return False
        e = dict(self.einst)
        ordner = os.path.join(tempfile.gettempdir(), "dxm_mtd")
        os.makedirs(ordner, exist_ok=True)
        # Rufzeichenliste gegen Fehldecodes: je nach Version sucht jt9 sie im Daten- oder Programmordner
        quelle = dxm_modi.allcall7(prog)
        ziel = os.path.join(ordner, "ALLCALL7.TXT")
        try:
            if quelle and (not os.path.isfile(ziel) or os.path.getsize(ziel) != os.path.getsize(quelle)):
                import shutil
                shutil.copyfile(quelle, ziel)
        except OSError:
            pass
        name = time.strftime("%y%m%d_%H%M%S", time.gmtime(t0)) + ".wav"
        pfad = os.path.join(ordner, name)
        with wave.open(pfad, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
            wf.writeframes(stueck.tobytes())
        args = dxm_modi.ft8_mtd_aufruf(prog, e, pfad, ordner, e.get("mtd_param"))
        t_start = time.time()
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=25, cwd=ordner,
                               creationflags=0x08000000 if os.name == "nt" else 0)
        except (OSError, subprocess.TimeoutExpired) as ex:
            self._mtd_pause_bis = time.time() + 300
            self.log("Mehrkern-Decoder: %s – für 5 Minuten dekodiert der eigene Decoder." % ex)
            return False
        finally:
            try:
                os.remove(pfad)
            except OSError:
                pass
        if "<DecodeFinished>" not in r.stdout:
            self._mtd_pause_bis = time.time() + 300
            self.log("Mehrkern-Decoder ohne Ergebnis (Code %s): %s – für 5 Minuten dekodiert der eigene Decoder."
                     % (r.returncode, (r.stderr or r.stdout)[-200:].strip()))
            return False
        self.mtd_dauer = time.time() - t_start
        t_ms = int((t0 % 86400) * 1000)
        n = 0
        gesehen = set()
        for snr, dt, df, msg, ap, unsicher in dxm_modi.ft8_mtd_zeilen(r.stdout):
            if (msg, df // 10) in gesehen:          # mehrere Durchgänge: dieselbe Nachricht nur einmal
                continue
            gesehen.add((msg, df // 10))
            d = {"ts": int(t0 * 1000), "snr": max(-25, int(snr)), "snr_roh": float(snr), "dt": round(dt, 2),
                 "dt_roh": dt, "df": int(df), "mode": "FT8", "mode_zeichen": "~", "msg": msg, "new": True,
                 "dial": e["dial"], "id": "DXE", "t_ms": t_ms, "ap": int(ap), "q": 0.1 if unsicher else 1.0,
                 "nsync": 0, "art": 0, "low_confidence": bool(unsicher), "decoder": "MTD"}
            n += 1
            self.melden("eigen_decode", d)
        self.decodes_letzte = n
        self.melden("fertig", {"t0": t0})      # alle Dekodierungen dieser Periode sind gemeldet
        self.status_melden()
        return True

    def decodieren_jt9(self, t0, stueck, mode, plen):
        """Alle anderen Betriebsarten: Original-Decoder jt9 (bzw. wsprd) der WS/WSJT-X-Installation."""
        e = dict(self.einst)
        prog = dxm_modi.programm("wsprd" if mode == "WSPR" else "jt9")
        if not prog:
            self.fehler = "Decoder für %s fehlt: jt9 aus WS oder WSJT-X nicht gefunden" % mode
            self.status_melden()
            return
        ordner = os.path.join(tempfile.gettempdir(), "dxm_jt9_%s" % mode)
        os.makedirs(ordner, exist_ok=True)
        try:
            import dxm_dateien
            dxm_dateien.call3_fuer_jt9(ordner)      # CALL3.TXT (Einstellungen → Dateien) für die Deep Search
        except Exception:
            pass
        lo = time.gmtime(t0)
        name = time.strftime("%y%m%d_%H%M%S", lo) + ".wav"
        if mode == "WSPR":
            name = time.strftime("%y%m%d_%H%M", lo) + ".wav"
        pfad = os.path.join(ordner, name)
        with wave.open(pfad, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
            wf.writeframes(stueck.tobytes())
        if mode == "WSPR":
            args = [prog, "-f", "%.6f" % (e["dial"] / 1e6), "-d", pfad]
        else:
            args = dxm_modi.jt9_aufruf(mode, plen, e.get("sub", 0), e, pfad, ordner)
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=max(30, plen), cwd=ordner,
                               creationflags=0x08000000 if os.name == "nt" else 0)
        except (OSError, subprocess.TimeoutExpired) as ex:
            self.log("Decoder-Fehler (%s): %s" % (mode, ex))
            return
        finally:
            try:
                os.remove(pfad)
            except OSError:
                pass
        zeilen = dxm_modi.wsprd_zeilen(r.stdout, e["dial"]) if mode == "WSPR" else dxm_modi.jt9_zeilen(r.stdout)
        t_ms = int((t0 % 86400) * 1000)
        zeichen = dxm_modi.info(mode)["zeichen"]
        n = 0
        for snr, dt, df, msg, zusatz in zeilen:
            d = {"ts": int(t0 * 1000), "snr": int(snr), "snr_roh": float(snr), "dt": round(dt, 2), "dt_roh": dt,
                 "df": int(df), "mode": mode, "mode_zeichen": zeichen, "msg": msg, "new": True, "dial": e["dial"],
                 "id": "DXE", "t_ms": t_ms, "ap": 0, "q": 1.0, "nsync": 0, "art": 0, "zusatz": zusatz,
                 "low_confidence": "?" in zusatz or zusatz.endswith("*")}
            n += 1
            self.melden("eigen_decode", d)
        if r.returncode not in (0, None) and not zeilen:
            self.log("jt9 (%s) meldet %s: %s" % (mode, r.returncode, (r.stderr or r.stdout)[-300:].strip()))
        self.decodes_letzte = n
        self.melden("fertig", {"t0": t0})      # alle Dekodierungen dieser Periode sind gemeldet
        self.status_melden()
