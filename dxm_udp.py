# -*- coding: utf-8 -*-
"""UDP-Schnittstelle wie WSJT-X (NetworkMessage.hpp) – für GridTracker, JTAlert, Log4OM, N1MM, HRD-Log …

Einstellungen wie in WSJT-X: Einstellungen → Berichte → „UDP-Server“ (Vorgabe 127.0.0.1, Port 2237),
„UDP-Anfragen annehmen“. Multicast-Adressen (224.x–239.x) gehen auch (TTL aus den Einstellungen).

Gesendet:   Heartbeat (alle 15 s), Status (bei Änderungen), Decode (jede Dekodierung), Clear (Löschen),
            QSO Logged und Logged ADIF (nach dem Loggen), Close (beim Beenden).
Empfangen (nur mit „UDP-Anfragen annehmen“): Reply (Doppelklick auf eine Zeile in GridTracker/JTAlert),
            Halt Tx, Free Text, Location, Highlight Callsign, Clear, Replay.
Das Programm meldet sich mit der Kennung „WSJT-X“, damit die bekannten Programme es ohne Umstellung erkennen.

Zweiter UDP-Server („Sekundärer UDP-Server“, wie WSJT-X): jedes geloggte QSO zusätzlich als ADIF-Satz an eine
eigene Adresse (Vorgabe 127.0.0.1, Port 2333) – so übernimmt z. B. das HRD-Logbuch die QSOs, während
GridTracker oder JTAlert weiter am UDP-Server (2237) hängen."""
import datetime
import struct

from PyQt5.QtCore import QObject, QTimer, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtNetwork import QHostAddress, QUdpSocket, QAbstractSocket

MAGIC = 0xADBCCBDA
SCHEMA = 2
KENNUNG = "WSJT-X"
HEARTBEAT, STATUS, DECODE, CLEAR, REPLY, QSO_LOGGED, CLOSE, REPLAY, HALT_TX, FREE_TEXT, WSPR_DECODE, LOCATION, \
    LOGGED_ADIF, HIGHLIGHT, SWITCH_CONFIG, CONFIGURE = range(16)


# ---------------------------------------------------------------------------
# QDataStream (big-endian, Qt 5.4) – schreiben und lesen
# ---------------------------------------------------------------------------
def _u32(v):
    return struct.pack(">I", int(v) & 0xFFFFFFFF)


def _i32(v):
    return struct.pack(">i", int(v))


def _u64(v):
    return struct.pack(">Q", int(v))


def _bool(v):
    return struct.pack(">?", bool(v))


def _u8(v):
    return struct.pack(">B", int(v) & 0xFF)


def _dbl(v):
    return struct.pack(">d", float(v))


def _utf8(t):
    if t is None:
        return struct.pack(">I", 0xFFFFFFFF)
    b = str(t).encode("utf-8")
    return struct.pack(">I", len(b)) + b


def _qtime(ms):
    return _u32(ms)


def _qdatetime(dt):
    """QDateTime in UTC: Julianischer Tag (qint64), ms seit Mitternacht (quint32), timespec 1 = UTC."""
    jd = dt.date().toordinal() + 1721425
    ms = ((dt.hour * 60 + dt.minute) * 60 + dt.second) * 1000 + dt.microsecond // 1000
    return struct.pack(">q", jd) + _u32(ms) + _u8(1)


def kopf(typ):
    return _u32(MAGIC) + _u32(SCHEMA) + _u32(typ) + _utf8(KENNUNG)


class Leser:
    def __init__(self, daten):
        self.d, self.i = daten, 0

    def _n(self, fmt):
        n = struct.calcsize(fmt)
        if self.i + n > len(self.d):
            raise ValueError("Nachricht zu kurz")
        v = struct.unpack_from(fmt, self.d, self.i)[0]
        self.i += n
        return v

    def u32(self):
        return self._n(">I")

    def i32(self):
        return self._n(">i")

    def u8(self):
        return self._n(">B")

    def b(self):
        return self._n(">?")

    def dbl(self):
        return self._n(">d")

    def utf8(self):
        n = self.u32()
        if n == 0xFFFFFFFF:
            return ""
        t = self.d[self.i:self.i + n].decode("utf-8", "replace")
        self.i += n
        return t

    def farbe(self):
        spec = self._n(">b")
        a, r, g, b_, _ = (self._n(">H") for _ in range(5))
        if spec == 0:
            return QColor()                       # ungültig = Hervorhebung entfernen
        return QColor(r >> 8, g >> 8, b_ >> 8, a >> 8)


# ---------------------------------------------------------------------------
class UdpSchnittstelle(QObject):
    def __init__(self, app, log=print):
        super().__init__(app)
        self.app, self.log = app, log
        self.sock = QUdpSocket(self)
        self.sock.bind(QHostAddress(QHostAddress.AnyIPv4), 0)
        self.sock.readyRead.connect(self._lesen)
        self._status_alt = None
        self.ziel = None
        self.einstellen()
        self.uhr = QTimer(self)
        self.uhr.timeout.connect(self._takt)
        self.uhr.start(1000)
        self._sekunden = 0
        self.heartbeat()

    # ---------- Einstellungen ----------
    def einstellen(self):
        a = self.app
        server = str(a.cfg("UDPServer", "127.0.0.1") or "").strip()
        try:
            port = int(a.cfg("UDPServerPort", 2237) or 0)
        except (TypeError, ValueError):
            port = 2237
        if not server and not port:              # nie eingestellt (leer): Vorgabe wie WSJT-X
            server, port = "127.0.0.1", 2237
        if not server or not port:
            self.ziel = None
            return
        adr = self._aufloesen(server)
        if adr.isNull():
            self.log("UDP: Server „%s“ nicht gefunden" % server)
            self.ziel = None
            return
        if adr.isMulticast():
            try:
                ttl = int(a.cfg("UDPTTL", 1) or 1)
            except (TypeError, ValueError):
                ttl = 1
            self.sock.setSocketOption(QAbstractSocket.MulticastTtlOption, ttl)
        self.ziel = (adr, port)
        self._status_alt = None

    @staticmethod
    def _aufloesen(server):
        adr = QHostAddress(server)
        if adr.isNull():                        # Rechnername statt Adresse
            from PyQt5.QtNetwork import QHostInfo
            info = QHostInfo.fromName(server)
            adr = next((x for x in info.addresses() if x.protocol() == QAbstractSocket.IPv4Protocol), QHostAddress())
        return adr

    def annehmen(self):
        return self.app.cfg_bool("AcceptUDPRequests", False)

    def _senden(self, daten):
        if self.ziel:
            self.sock.writeDatagram(daten, self.ziel[0], self.ziel[1])

    # ---------- Ausgehend ----------
    def heartbeat(self):
        from version import VERSION
        self._senden(kopf(HEARTBEAT) + _u32(3) + _utf8(VERSION) + _utf8("DX-Expedition"))

    def status(self, zwingen=False):
        a = self.app
        try:
            mode = getattr(a, "mode", "FT8")
            werte = (int(a.dial), mode, a.dxCallEntry.text().strip().upper(), a.report(), mode,
                     a.autoButton.isChecked(), bool(a.sender.laeuft()), False,
                     int(a.RxFreqSpinBox.value()), int(a.TxFreqSpinBox.value()),
                     a.my_call or "", (a.my_grid or "")[:6], a.dxGridEntry.text().strip().upper(), False,
                     "", False, 0, 0xFFFFFFFF, int(getattr(a, "TRperiod", 15) or 15),
                     a.E.m.get("Konfiguration", "") or "Default", str(getattr(a, "_tx_msg", "") or ""))
        except Exception:
            return
        if not zwingen and werte == self._status_alt:
            return
        self._status_alt = werte
        (dial, mode, dx, rpt, txmode, txen, tx, dec, rx, txdf, de, degrid, dxgrid, wd, sub, fast, spec, ftol,
         tr, conf, txmsg) = werte
        self._senden(kopf(STATUS) + _u64(dial) + _utf8(mode) + _utf8(dx) + _utf8(rpt) + _utf8(txmode)
                     + _bool(txen) + _bool(tx) + _bool(dec) + _u32(rx) + _u32(txdf) + _utf8(de) + _utf8(degrid)
                     + _utf8(dxgrid) + _bool(wd) + _utf8(sub) + _bool(fast) + _u8(spec) + _u32(ftol) + _u32(tr)
                     + _utf8(conf) + _utf8(txmsg))

    def decode(self, d, neu=True):
        ts = d["ts"] / 1000.0
        t = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
        ms = ((t.hour * 60 + t.minute) * 60 + t.second) * 1000
        self._senden(kopf(DECODE) + _bool(neu) + _qtime(ms) + _i32(int(d.get("snr", 0))) + _dbl(float(d.get("dt") or 0.0))
                     + _u32(int(d.get("df", 0))) + _utf8((d.get("mode_zeichen") or "~")[:2]) + _utf8(d["msg"])
                     + _bool(bool(d.get("low_confidence"))) + _bool(False))

    def clear(self, fenster):
        self._senden(kopf(CLEAR) + _u8(fenster))

    def qso_geloggt(self, rec):
        def zeit(datum, uhr):
            try:
                return datetime.datetime.strptime((datum or "") + (uhr or "")[:6].ljust(6, "0"), "%Y%m%d%H%M%S")
            except ValueError:
                return datetime.datetime.utcnow()
        aus = zeit(rec.get("QSO_DATE_OFF") or rec.get("QSO_DATE"), rec.get("TIME_OFF") or rec.get("TIME_ON"))
        ein = zeit(rec.get("QSO_DATE"), rec.get("TIME_ON"))
        try:
            hz = int(round(float(rec.get("FREQ") or 0) * 1e6))
        except ValueError:
            hz = 0
        modus = rec.get("SUBMODE") or rec.get("MODE") or "FT8"
        import dxm_kontest
        x = dxm_kontest.austausch(rec, rec.get("MY_GRIDSQUARE", "")) or ("", "")      # Contest: Austausch
        self._senden(kopf(QSO_LOGGED) + _qdatetime(aus) + _utf8(rec.get("CALL", "")) + _utf8(rec.get("GRIDSQUARE", ""))
                     + _u64(hz) + _utf8(modus) + _utf8(rec.get("RST_SENT", "")) + _utf8(rec.get("RST_RCVD", ""))
                     + _utf8(rec.get("TX_PWR", "")) + _utf8(rec.get("COMMENT", "")) + _utf8(rec.get("NAME", ""))
                     + _qdatetime(ein) + _utf8(rec.get("OPERATOR", "")) + _utf8(rec.get("STATION_CALLSIGN", ""))
                     + _utf8(rec.get("MY_GRIDSQUARE", "")) + _utf8(x[0]) + _utf8(x[1]) + _utf8(""))
        felder = "".join("<%s:%d>%s" % (k.lower(), len(str(v)), v) for k, v in rec.items() if str(v) != "")
        adif = "\n<adif_ver:5>3.1.0\n<programid:6>WSJT-X\n<EOH>\n" + felder + " <EOR>"
        self._senden(kopf(LOGGED_ADIF) + _utf8(adif))
        self.adif_weitergeben(felder)

    def adif_weitergeben(self, felder):
        """Zweiter UDP-Server wie WSJT-X (Einstellungen → Berichte → „Sekundärer UDP-Server“, früher
        „N1MM Logger+ Broadcasts“): jedes geloggte QSO als ADIF-Satz – für das HRD-Logbuch
        (QSO Forwarding → UDP Receive, Port 2333), N1MM Logger+, Log4OM, Wavelog …"""
        a = self.app
        if not a.cfg_bool("BroadcastToN1MM", False):
            return False
        server = str(a.cfg("N1MMServer", "127.0.0.1") or "").strip()
        try:
            port = int(a.cfg("N1MMServerPort", 2333) or 0)
        except (TypeError, ValueError):
            port = 0
        if not server or not port:
            self.log("ADIF-Weitergabe: Server oder Port fehlt (Einstellungen → Berichte → Sekundärer UDP-Server)")
            return False
        adr = self._aufloesen(server)
        if adr.isNull():
            self.log("ADIF-Weitergabe: Server „%s“ nicht gefunden" % server)
            return False
        daten = (felder + " <eor>").encode("latin-1", "replace")
        if self.sock.writeDatagram(daten, adr, port) < 0:
            text = "ADIF-Weitergabe an %s:%d fehlgeschlagen: %s" % (server, port, self.sock.errorString())
            self.log(text)
            try:
                a.status(text)
            except Exception:
                pass
            return False
        self.log("ADIF-Weitergabe: QSO an %s:%d gesendet" % (server, port))
        return True

    def schliessen(self):
        self._senden(kopf(CLOSE))

    def _takt(self):
        self._sekunden += 1
        if self._sekunden % 15 == 0:
            self.heartbeat()
            self.status(zwingen=True)
        else:
            self.status()

    # ---------- Eingehend ----------
    def _lesen(self):
        for _ in range(500):                    # nie endlos, auch wenn der Socket weiter „etwas da“ meldet
            if not self.sock.hasPendingDatagrams():
                break
            daten, _, _ = self.sock.readDatagram(self.sock.pendingDatagramSize())
            if not daten:
                # Windows: Hört auf der eingestellten UDP-Adresse kein Programm zu (z. B. kein JTAlert/GridTracker),
                # meldet das System nach jedem gesendeten Paket „Port nicht erreichbar“ als leeres Paket. Das ist
                # kein Fehler und gehört nicht ins Protokoll.
                continue
            try:
                self._auswerten(bytes(daten))
            except Exception as e:
                self.log("UDP: Nachricht nicht lesbar (%s)" % e)

    def _auswerten(self, daten):
        r = Leser(daten)
        if r.u32() != MAGIC:
            return
        r.u32()                                  # Schema
        typ = r.u32()
        r.utf8()                                 # Kennung des Absenders
        if typ == HEARTBEAT:
            return
        if not self.annehmen():
            return
        a = self.app
        if typ == REPLY:
            ms, snr, dt, df = r.u32(), r.i32(), r.dbl(), r.u32()
            r.utf8()                             # Modus-Zeichen
            msg, _niedrig, mods = r.utf8(), r.b(), r.u8()
            hms = "%02d%02d%02d" % (ms // 3600000, ms // 60000 % 60, ms // 1000 % 60)
            q = Qt.NoModifier
            if mods & 0x02:
                q |= Qt.ShiftModifier
            if mods & 0x04:
                q |= Qt.ControlModifier
            if mods & 0x08:
                q |= Qt.AltModifier
            self.log("UDP: Antwort auf „%s“" % msg)
            a.zeile_uebernehmen("%s %3d %4.1f %4d ~  %s" % (hms, snr, dt, df, msg), q)
            if a.cfg_bool("udpWindowToFront", False):
                a.raise_()
                a.activateWindow()
        elif typ == HALT_TX:
            nur_auto = r.b()
            self.log("UDP: Halt Tx%s" % (" (nur Enable Tx)" if nur_auto else ""))
            if nur_auto:
                a.autoButton.setChecked(False)
            else:
                a.tx_anhalten()
        elif typ == FREE_TEXT:
            text, senden = r.utf8(), r.b()
            if text:
                a.tx5.setCurrentText(text[:37])
                a.txrb5.setChecked(True)
                a.ntx = 5
            if senden:
                a.autoButton.setChecked(True)
        elif typ == LOCATION:
            loc = r.utf8().strip().upper()
            if len(loc) in (4, 6, 8) and loc[:2].isalpha() and loc[2:4].isdigit():
                a.my_grid = loc[:6]
                a.genStdMsgs(schritt=False)
                self.log("UDP: Locator für diese Sitzung %s" % loc)
        elif typ == HIGHLIGHT:
            call, bg, fg, _letzte = r.utf8().upper(), r.farbe(), r.farbe(), r.b()
            for b in (a.decodedTextBrowser, a.decodedTextBrowser2):
                if bg.isValid() or fg.isValid():
                    b.highlighted_calls[call] = (bg, fg)
                else:
                    b.highlighted_calls.pop(call, None)
        elif typ == CLEAR:
            fenster = r.u8() if r.i < len(daten) else 2
            if fenster in (0, 2):
                a.decodedTextBrowser.erase()
            if fenster in (1, 2):
                a.decodedTextBrowser2.erase()
        elif typ == REPLAY:
            import time
            grenze = (time.time() - 15 * 60) * 1000
            for d in list(a.__dict__.get("_archiv", [])):
                if d.get("ts", 0) >= grenze:
                    self.decode(d, neu=False)
