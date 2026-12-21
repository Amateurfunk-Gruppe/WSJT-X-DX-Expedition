# -*- coding: utf-8 -*-
"""Ham Radio Deluxe als Funkgerät – Ablauf wie WSJT-X (Transceiver/HRDTransceiver.cpp, HRDMessage.cpp).

HRD Rig Control behält den COM-Port zum Funkgerät. Unser Programm verbindet sich über TCP mit HRD
(Vorgabe 127.0.0.1:7809, Einstellungen → Funkgerät → „Netzwerkserver“) und schickt Textbefehle:
  get radios / get radio / get vfo-count / get buttons / get dropdowns / get dropdown-list {Mode}
  get frequency (bei zwei VFOs: get frequencies)   set frequency-hz 14074000
  set dropdown Mode USB 1   set button-select Data 1   set button-select TX 1
Befehle für das Funkgerät bekommen dessen Nummer vorangestellt („[1] get frequency“).
Protokoll ab HRD 5 (auch HRD 6): 16 Byte Kopf (Länge, 0x1234ABCD, 0xABCD1234, 0), danach der Text
in UTF-16LE mit abschließender Null. Ältere HRD (4): reiner Text mit CR.
"""
import re
import socket
import struct
import time

VORGABE_HOST = "127.0.0.1"
VORGABE_PORT = 7809
MAGIC_1 = 0x1234ABCD
MAGIC_2 = 0xABCD1234
KOPF = 16
MAX_GROESSE = 1024 * 1024

# Auswahl in der Mode-Liste wie WSJT-X map_modes (die letzte passende Zeile der Liste gilt)
MODE_DATEN = r"^(DIG|DIGU|DATA-U|PKT-U|DATA|AFSK|USER-U|USB)$"
MODE_USB = r"^(USB\(N\)|USB)$"


class HrdFehler(IOError):
    pass


def adresse(text):
    """„Rechner:Port“, „Rechner“, „[IPv6]:Port“ oder leer (= 127.0.0.1:7809)."""
    t = (text or "").strip()
    if not t:
        return VORGABE_HOST, VORGABE_PORT
    if t.startswith("["):
        m = re.match(r"^\[([^\]]+)\](?::(\d+))?$", t)
        if not m:
            raise HrdFehler("Netzwerkserver „%s“ ist ungültig" % t)
        return m.group(1), int(m.group(2) or VORGABE_PORT)
    if t.count(":") == 1:
        host, port = t.split(":")
        if not port.strip().isdigit():
            raise HrdFehler("Netzwerkserver „%s“ ist ungültig" % t)
        return host.strip() or VORGABE_HOST, int(port)
    return t, VORGABE_PORT


def nachricht(text):
    """Befehl im HRD-Format ab Version 5."""
    nutz = (text + "\0").encode("utf-16-le")
    return struct.pack("<IIII", KOPF + len(nutz), MAGIC_1, MAGIC_2, 0) + nutz


def zerlegen(daten):
    """Antwort im HRD-Format prüfen: (fertig, benötigte Länge, Text bis zur ersten Null)."""
    if len(daten) < KOPF:
        return False, KOPF, None
    groesse, m1, m2, _ = struct.unpack_from("<IIII", daten)
    if m1 != MAGIC_1 or m2 != MAGIC_2:
        raise HrdFehler("Ham Radio Deluxe hat ungültig geantwortet (falsche Kennung)")
    if groesse < KOPF or groesse > MAX_GROESSE:
        raise HrdFehler("Ham Radio Deluxe hat ungültig geantwortet (Länge %d)" % groesse)
    if len(daten) < groesse:
        return False, groesse, None
    nutz = daten[KOPF:groesse]
    if len(nutz) < 2 or len(nutz) % 2 or nutz[-2:] != b"\0\0":
        raise HrdFehler("Ham Radio Deluxe hat ungültig geantwortet (Textende fehlt)")
    text = nutz[:-2].decode("utf-16-le", "replace")
    return True, groesse, text.split("\0", 1)[0]


def _zahl(text):
    m = re.match(r"\s*(\d+)", text or "")
    return int(m.group(1)) if m else 0


class Hrd:
    """Verbindung zu HRD Rig Control. Alle Aufrufe blockieren – nur aus dem CAT-Thread benutzen."""

    def __init__(self, server="", log=print, zeitlimit=5.0):
        self.host, self.port = adresse(server)
        self.log = log
        self.zeitlimit = zeitlimit
        self.sock = None
        self.protokoll = ""
        self.kennung = self.version = ""
        self.radios = []                # [(Nummer, Name)]
        self.radio = 0                  # Nummer des angesprochenen Funkgeräts
        self.radio_name = ""
        self.vfos = 0
        self.knoepfe = []               # Namen mit „~“ statt Leerzeichen (so erwartet HRD sie)
        self.listen_namen = []
        self.listen = {}
        self.b_tx = self.b_tx_alt = -1
        self.b_data = self.b_data_an = self.b_data_aus = -1
        self.l_mode = self.l_data = -1
        self.data_an, self.data_aus = [], []

    # ---------- Verbindung ----------
    def _socket(self):
        try:
            s = socket.create_connection((self.host, self.port), timeout=self.zeitlimit)
        except OSError as e:
            raise HrdFehler("Keine Verbindung zu Ham Radio Deluxe (%s:%d): %s – läuft HRD Rig Control?"
                            % (self.host, self.port, e))
        try:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        s.settimeout(self.zeitlimit)
        self.sock = s

    def oeffnen(self):
        self._socket()
        self.protokoll = "v5"                       # zuerst das Protokoll ab HRD 5 (gilt auch für HRD 6)
        alt = self.zeitlimit
        try:
            self.sock.settimeout(min(alt, 3.0))
            self._senden_lesen("get context")
            self.sock.settimeout(alt)
        except HrdFehler:
            self.schliessen()
            self.protokoll = "v4"                   # älteres HRD: Text mit CR
            self._socket()
            self._senden_lesen("get context")
        self.kennung = self._befehl("get id", False)
        self.version = self._befehl("get version", False)
        for eintrag in self._befehl("get radios", False).strip().split(","):
            teile = [t for t in eintrag.strip().split(":") if t]
            if len(teile) >= 2:
                self.radios.append((_zahl(teile[0]), teile[1]))
        if not self.radios:
            raise HrdFehler("Ham Radio Deluxe: kein Funkgerät gefunden – ist das Funkgerät in HRD Rig Control verbunden?")
        self.radio_name = self._befehl("get radio", False)
        if not self.radio_name:
            raise HrdFehler("Ham Radio Deluxe: kein Funkgerät gefunden – ist das Funkgerät in HRD Rig Control verbunden?")
        self.vfos = _zahl(self._befehl("get vfo-count"))
        self.knoepfe = [b.replace(" ", "~") for b in self._befehl("get buttons").strip().split(",") if b]
        self.listen_namen = [d for d in self._befehl("get dropdowns").strip().split(",") if d]
        for d in self.listen_namen:
            self.listen[d] = self._befehl("get dropdown-list {%s}" % d).strip().split(",")
        # Knöpfe und Listen wie WSJT-X
        self.b_tx = self._knopf(r"^(TX)$")
        self.b_tx_alt = self._knopf(r"^(TX~Alt|TX~Data)$")
        self.l_mode = self._liste(r"^(Main Mode|Mode|Mode A)$")
        if self.radio_name.startswith("IC"):        # Icom: Knopf „Data“ (bei Kenwood heißt der DSP-Knopf so)
            self.b_data = self._knopf(r"^(Data)$")
        self.b_data_an = self._knopf(r"^(DATA-ON\(mid\))$")
        self.b_data_aus = self._knopf(r"^(DATA-OFF)$")
        self.l_data = self._liste(r"^(Data)$")
        if self.l_data >= 0:
            self.data_an = self._auswahl(self.l_data, r"^(On|Data1|D1|D1-FIL1)$")
            self.data_aus = self._auswahl(self.l_data, r"^(Off)$")
        self.log("HRD: %s %s, Funkgeräte %s, aktiv „%s“, VFOs %d" % (self.kennung, self.version,
                 ", ".join("%d:%s" % r for r in self.radios), self.radio_name, self.vfos))
        self.log("HRD: Knöpfe {%s}" % ", ".join(self.knoepfe))
        for d in self.listen_namen:
            self.log("HRD: Liste %s {%s}" % (d, ", ".join(self.listen[d])))
        if self.b_tx < 0:
            self.log("HRD: kein Knopf „TX“ – PTT über HRD geht mit diesem Funkgerät nicht")

    def schliessen(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    # ---------- Befehle ----------
    def _senden_lesen(self, text):
        if self.sock is None:
            raise HrdFehler("Ham Radio Deluxe: nicht verbunden")
        try:
            if self.protokoll == "v4":
                self.sock.sendall((text + "\r").encode("latin-1", "replace"))
                return self._lesen_v4().strip()
            self.sock.sendall(nachricht(text))
            daten = b""
            while True:
                fertig, noetig, antwort = zerlegen(daten)
                if fertig:
                    return antwort
                while len(daten) < noetig:
                    stueck = self.sock.recv(max(4096, noetig - len(daten)))
                    if not stueck:
                        raise HrdFehler("Ham Radio Deluxe hat die Verbindung getrennt")
                    daten += stueck
        except HrdFehler:
            raise
        except socket.timeout:
            raise HrdFehler("Ham Radio Deluxe antwortet nicht auf „%s“" % text)
        except OSError as e:
            raise HrdFehler("Ham Radio Deluxe: %s" % e)

    def _lesen_v4(self):
        teile = [self.sock.recv(65536)]
        if not teile[0]:
            raise HrdFehler("Ham Radio Deluxe hat die Verbindung getrennt")
        self.sock.settimeout(0.1)                    # Antwort hat kein Endezeichen: lesen, bis nichts mehr kommt
        try:
            while True:
                s = self.sock.recv(65536)
                if not s:
                    break
                teile.append(s)
        except socket.timeout:
            pass
        finally:
            self.sock.settimeout(self.zeitlimit)
        return b"".join(teile).decode("latin-1").replace("\0", "")

    def _befehl(self, text, mit_radio=True):
        """Befehl ans aktive Funkgerät: vorher prüfen, ob in HRD noch dasselbe Funkgerät aktiv ist."""
        if not mit_radio:
            return self._senden_lesen(text)
        if self.vfos < 2:
            time.sleep(0.05)                         # manche Geräte (Icom) brauchen die Pause
        name = self._senden_lesen(("[%d] " % self.radio if self.radio else "") + "get radio")
        nr = next((n for n, t in self.radios if t == name), None)
        if nr is None:
            raise HrdFehler("Ham Radio Deluxe: Funkgerät ist weg oder wurde gewechselt („%s“)" % name)
        self.radio = nr
        if self.vfos < 2:
            time.sleep(0.05)
        return self._senden_lesen("[%d] %s" % (self.radio, text))

    def _einfach(self, text):
        antwort = self._befehl(text)
        if antwort != "OK":
            raise HrdFehler("Ham Radio Deluxe hat „%s“ nicht ausgeführt (%s)" % (text, antwort or "keine Antwort"))

    def _knopf(self, muster):
        return next((i for i, b in enumerate(self.knoepfe) if re.search(muster, b)), -1)

    def _liste(self, muster):
        return next((i for i, d in enumerate(self.listen_namen) if re.search(muster, d)), -1)

    def _auswahl(self, liste, muster):
        """Passende Einträge einer Liste, von hinten gesucht (speziellere Einträge stehen meist weiter hinten)."""
        werte = self.listen.get(self.listen_namen[liste], []) if liste >= 0 else []
        return [i for i in range(len(werte) - 1, -1, -1) if re.search(muster, werte[i])]

    def _knopf_setzen(self, i, an=True):
        self._einfach("set button-select %s %d" % (self.knoepfe[i], 1 if an else 0))

    def _liste_setzen(self, liste, wert):
        name = self.listen_namen[liste]
        text = self.listen[name][wert]
        self._einfach("set dropdown %s %s %d" % (name.replace(" ", "~"), text.replace(" ", "~"), wert))

    # ---------- für dxm_cat ----------
    def frequenz(self):
        """Empfangsfrequenz in Hz (0, wenn HRD nichts Lesbares liefert)."""
        if self.vfos > 1:
            teile = [t for t in self._befehl("get frequencies").strip().split("-") if t]
            return _zahl(teile[0]) if teile else 0
        return _zahl(self._befehl("get frequency"))

    def frequenz_setzen(self, hz):
        self._einfach("set frequency-hz %d" % int(hz))

    def ptt(self, an, hinten=False):
        """Senden ein/aus über den Knopf „TX“ (bzw. „TX Alt“/„TX Data“ bei Ton über die Rückseite)."""
        knopf = self.b_tx_alt if hinten and self.b_tx_alt >= 0 else self.b_tx
        if knopf >= 0:
            self._knopf_setzen(knopf, an)
        return knopf >= 0

    def betriebsart(self, daten):
        """USB mit Data-Modus (USB-D) oder ohne – wie WSJT-X do_mode mit DIG_U bzw. USB."""
        if self.l_mode < 0:
            self.log("HRD: keine Mode-Liste – Betriebsart bleibt, wie sie ist")
            return
        wahl = self._auswahl(self.l_mode, MODE_DATEN if daten else MODE_USB)
        if not wahl:
            self.log("HRD: USB steht nicht in der Mode-Liste – Betriebsart bleibt, wie sie ist")
            return
        self._liste_setzen(self.l_mode, wahl[0])
        if self.b_data >= 0:
            self._knopf_setzen(self.b_data, daten)
        elif self.b_data_an >= 0 and self.b_data_aus >= 0:
            self._knopf_setzen(self.b_data_an if daten else self.b_data_aus)
        elif self.l_data >= 0 and self.data_an and self.data_aus:
            self._liste_setzen(self.l_data, (self.data_an if daten else self.data_aus)[0])
