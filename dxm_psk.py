# -*- coding: utf-8 -*-
"""PSK Reporter für den WSJT-X DX Expedition.

Nachbau von WSJT-X (Network/PSKReporter.cpp, Network/PSKReporterIPFIX.cpp):
- IPFIX-Pakete an report.pskreporter.info, Port 4739 (UDP oder TCP wie in WSJT-X einstellbar)
- Sammeln und alle 121 Sekunden senden
- dasselbe Rufzeichen höchstens alle 5 Minuten (Eintrag wird nach 10 Minuten vergessen)
- Vorlagen (Templates): UDP beim Start dreimal und dann stündlich dreimal, TCP einmal je Verbindung
"""
import random
import re
import socket
import struct
import threading
import time
from collections import deque

HOST = "report.pskreporter.info"
PORT = 4739
MIN_SEND_INTERVAL = 120
CACHE_TIMEOUT = 300
MAX_PENDING_SPOTS = 2048
PEN = 30351
SENDER_TEMPLATE_ID = 0x50E3
RECEIVER_TEMPLATE_ID = 0x50E2
MAX_UDP_PAYLOAD = 1000 - 40 - 8
MAX_TCP_PAYLOAD = 0xFFFF

GRID = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$")
CALL = re.compile(r"^[A-Z0-9/]*[0-9][A-Z0-9/]*$")


def _pad(n):
    return (4 - n % 4) % 4


def _utf(s, limit):
    b = (s or "").encode("utf-8")
    if len(b) > limit:
        b = b[:limit]
        while b and (b[-1] & 0xC0) == 0x80:
            b = b[:-1]
    return bytes([len(b)]) + b


def _set_len(data):
    data = bytearray(data)
    data += b"\0" * _pad(len(data))
    struct.pack_into(">H", data, 2, len(data))
    return bytes(data)


def _descriptors():
    s = struct.pack(">HHHH", 2, 0, SENDER_TEMPLATE_ID, 7)
    s += struct.pack(">HHI", 0x8000 + 1, 0xFFFF, PEN)   # senderCallsign
    s += struct.pack(">HHI", 0x8000 + 5, 5, PEN)        # frequency (5 Bytes)
    s += struct.pack(">HHI", 0x8000 + 6, 1, PEN)        # sNR
    s += struct.pack(">HHI", 0x8000 + 10, 0xFFFF, PEN)  # mode
    s += struct.pack(">HHI", 0x8000 + 3, 0xFFFF, PEN)   # senderLocator
    s += struct.pack(">HHI", 0x8000 + 11, 1, PEN)       # informationSource
    s += struct.pack(">HH", 150, 4)                     # dateTimeSeconds
    a = _set_len(s)
    r = struct.pack(">HHHHH", 3, 0, RECEIVER_TEMPLATE_ID, 5, 1)
    r += struct.pack(">HHI", 0x8000 + 2, 0xFFFF, PEN)   # receiverCallsign (Scope)
    r += struct.pack(">HHI", 0x8000 + 4, 0xFFFF, PEN)   # receiverLocator
    r += struct.pack(">HHI", 0x8000 + 8, 0xFFFF, PEN)   # decodingSoftware
    r += struct.pack(">HHI", 0x8000 + 9, 0xFFFF, PEN)   # antennaInformation
    r += struct.pack(">HHI", 0x8000 + 13, 0xFFFF, PEN)  # rigInformation
    return a + _set_len(r)


def _receiver_set(rx):
    d = struct.pack(">HH", RECEIVER_TEMPLATE_ID, 0)
    d += _utf(rx["call"], 32) + _utf(rx["grid"], 16) + _utf(rx["programm"], 80) + _utf(rx["antenne"], 128) + _utf(rx["rig"], 128)
    return _set_len(d)


def _spot_record(sp):
    f = int(sp["freq"])
    d = _utf(sp["call"], 32)
    d += struct.pack(">BIb", (f >> 32) & 0xFF, f & 0xFFFFFFFF, max(-128, min(127, int(sp["snr"]))))
    d += _utf(sp["mode"], 16) + _utf(sp["grid"], 16)
    d += struct.pack(">BI", 1, int(sp["zeit"]) & 0xFFFFFFFF)
    return d


def _sender_len(record_bytes):
    n = 4 + record_bytes
    return n + _pad(n)


def _msg_len(set_bytes):
    n = 16 + set_bytes
    return n + _pad(n)


def _message(sets, seq, obs, export):
    return _set_len(struct.pack(">HHIII", 10, 0, export, seq & 0xFFFFFFFF, obs) + sets)


def pakete_bauen(rx, spots, mit_vorlagen, seq, obs, export, max_bytes):
    """Wie PSKReporterIPFIX::buildPackets: Liste von (payload, anzahl_spots)."""
    erste = (_descriptors() if mit_vorlagen else b"") + _receiver_set(rx)
    if not spots:
        return [(_message(erste, seq, obs, export), 0)]
    pakete, recs, rbytes, basis = [], [], 0, erste
    for sp in spots:
        rec = _spot_record(sp)
        if recs and _msg_len(len(basis) + _sender_len(rbytes + len(rec))) > max_bytes:
            sender = _set_len(struct.pack(">HH", SENDER_TEMPLATE_ID, 0) + b"".join(recs))
            pakete.append((_message(basis + sender, seq, obs, export), len(recs)))
            seq += len(recs)
            recs, rbytes, basis = [], 0, _receiver_set(rx)
        recs.append(rec)
        rbytes += len(rec)
    sender = _set_len(struct.pack(">HH", SENDER_TEMPLATE_ID, 0) + b"".join(recs))
    pakete.append((_message(basis + sender, seq, obs, export), len(recs)))
    return pakete


def de_call_und_grid(msg):
    """Rufzeichen und Locator der sendenden Station (wie DecodedText::deCallAndGrid)."""
    w = [x.strip("<>") for x in msg.upper().split()]
    if not w:
        return "", ""
    if w[0] in ("CQ", "QRZ"):
        if len(w) >= 3 and CALL.match(w[2]) and not GRID.match(w[2]):
            return w[2], (w[3] if len(w) > 3 else "")      # CQ DX K1ABC FN42
        return (w[1] if len(w) > 1 else ""), (w[2] if len(w) > 2 else "")
    return (w[1] if len(w) > 1 else ""), (w[2] if len(w) > 2 else "")


class PskReporter:
    def __init__(self, log):
        self.log = log
        self.lock = threading.Lock()
        self.aktiv = False
        self.tcp = False
        self.rx = {"call": "", "grid": "", "programm": "WSJT-X DX Expedition", "antenne": "", "rig": ""}
        self.spots = deque()
        self.cache = {}
        self.seq = 0
        self.obs = random.getrandbits(32)
        self.vorlagen = 0
        self.sock = None
        self.sock_tcp = None
        self.gesendet = 0
        self.fehler = ""
        self.letzte_sendung = 0
        self.stopp = threading.Event()
        threading.Thread(target=self._takt, daemon=True, name="pskreporter").start()

    # ---- Einstellungen ----
    def setzen(self, aktiv, tcp, call, grid, antenne="", programm=None, rig=""):
        with self.lock:
            war = self.aktiv
            if self.tcp != bool(tcp):
                self._schliessen()
            self.aktiv, self.tcp = bool(aktiv) and bool(call) and bool(grid), bool(tcp)
            self.rx.update(call=(call or "").upper(), grid=grid or "", antenne=antenne or "", rig=rig or "")
            if programm:
                self.rx["programm"] = programm
            if self.aktiv and not war:
                self.vorlagen = 1 if self.tcp else 3
                self.log("PSK Reporter: Spotting eingeschaltet (%s)." % ("TCP" if self.tcp else "UDP"))
            elif war and not self.aktiv:
                self.spots.clear()
                self._schliessen()
                self.log("PSK Reporter: Spotting ausgeschaltet.")

    def zustand(self):
        return {"aktiv": self.aktiv, "tcp": self.tcp, "wartend": len(self.spots), "gesendet": self.gesendet,
                "fehler": self.fehler, "letzte": int(self.letzte_sendung * 1000)}

    # ---- Spots ----
    def decode(self, msg, snr, dial_hz, df, zeit_s, mode="FT8", unsicher=False):
        """Wie MainWindow::pskPost: nur sichere Decodes mit Locator oder CQ, nie die eigene Station."""
        if not self.aktiv or unsicher:
            return False
        my = self.rx["call"]
        if my and my in msg.upper().split() and self.rx["grid"][:4] and self.rx["grid"][:4].upper() in msg.upper():
            return False
        call, grid = de_call_und_grid(msg)
        if not call or not CALL.match(call) or call == my:
            return False
        grid_ok = bool(GRID.match(grid)) and grid != "RR73"
        if not grid_ok and " CQ " not in " " + msg.upper() + " ":
            return False
        return self.spot(call, grid if grid_ok else "", int(dial_hz) + int(df), mode, snr, zeit_s)

    def spot(self, call, grid, freq, mode, snr, zeit_s):
        jetzt = time.time()
        with self.lock:
            letzte = self.cache.get(call)
            if letzte is None or freq > 49_000_000 or jetzt - letzte > CACHE_TIMEOUT:
                self.spots.append({"call": call, "grid": grid, "freq": freq, "mode": mode, "snr": snr, "zeit": zeit_s})
                self.cache[call] = jetzt
            while len(self.spots) > MAX_PENDING_SPOTS:
                self.spots.popleft()
            for k in [k for k, t in self.cache.items() if jetzt - t > 600]:
                del self.cache[k]
        return True

    # ---- Senden ----
    def _schliessen(self):
        for s in (self.sock, self.sock_tcp):
            try:
                if s:
                    s.close()
            except OSError:
                pass
        self.sock = self.sock_tcp = None

    def _verbinden(self):
        if self.tcp:
            if self.sock_tcp is None:
                s = socket.create_connection((HOST, PORT), timeout=15)
                s.settimeout(15)
                self.sock_tcp = s
                self.vorlagen = 1
            return self.sock_tcp
        if self.sock is None:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((HOST, PORT))
            self.sock = s
            self.vorlagen = max(self.vorlagen, 3)
        return self.sock

    def senden(self, rest=False):
        with self.lock:
            if not self.aktiv or (not self.spots and not self.vorlagen and not rest):
                return 0
            spots = list(self.spots)
            self.spots.clear()
            try:
                s = self._verbinden()
                mit = self.vorlagen > 0
                if mit:
                    self.vorlagen -= 1
                pakete = pakete_bauen(self.rx, spots, mit, self.seq, self.obs, int(time.time()),
                                      MAX_TCP_PAYLOAD if self.tcp else MAX_UDP_PAYLOAD)
                for payload, n in pakete:
                    if self.tcp:
                        s.sendall(payload)
                    else:
                        s.send(payload)
                    self.seq = (self.seq + n) & 0xFFFFFFFF
                self.gesendet += len(spots)
                self.letzte_sendung = time.time()
                if self.fehler:
                    self.log("PSK Reporter: Verbindung wieder in Ordnung.")
                self.fehler = ""
                return len(spots)
            except OSError as e:
                self._schliessen()
                if not self.fehler:
                    self.log("PSK Reporter: Senden fehlgeschlagen (%s) – neuer Versuch in 2 Minuten." % e)
                self.fehler = str(e)
                for sp in reversed(spots):        # nicht verlieren
                    self.spots.appendleft(sp)
                return 0

    def _takt(self):
        naechste = time.time() + MIN_SEND_INTERVAL + 1
        vorlage_zeit = time.time() + 3600
        while not self.stopp.wait(1):
            jetzt = time.time()
            if jetzt >= vorlage_zeit:
                vorlage_zeit = jetzt + 3600
                if not self.tcp:
                    self.vorlagen = 3
            if jetzt >= naechste:
                naechste = jetzt + MIN_SEND_INTERVAL + 1
                try:
                    self.senden()
                except Exception as e:      # der Empfang darf nie daran hängen
                    self.log("PSK Reporter: %s" % e)

    def beenden(self):
        try:
            self.senden(rest=True)
        finally:
            self.stopp.set()
            self._schliessen()
