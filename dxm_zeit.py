# -*- coding: utf-8 -*-
"""Uhrzeit-Abgleich – für FT8 muss die Uhr auf etwa eine Sekunde stimmen.

Drei Wege:
1. Zeitserver (NTP, z. B. PTB Braunschweig) abfragen und die Abweichung zeigen.
2. Im Programm korrigieren: Empfang, Senden und Anzeige rechnen mit der richtigen Zeit,
   die Windows-Uhr bleibt unverändert – dafür braucht es KEINE Administratorrechte.
   Das geht auch automatisch in festen Abständen.
3. Ohne Internet (DX-Expedition!): aus den empfangenen Signalen. Liegen die starken Stationen
   im Mittel deutlich neben DT 0, geht die eigene Uhr falsch – das Programm gleicht schrittweise aus.
Zusätzlich kann die Windows-Uhr selbst gestellt werden (Windows fragt dann nach dem Administratorrecht)."""
import socket
import struct
import threading
import time

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

SERVER = ["ptbtime1.ptb.de", "ptbtime2.ptb.de", "de.pool.ntp.org", "time.windows.com"]
NTP_1970 = 2208988800

korrektur = 0.0              # Sekunden, die zur PC-Uhr addiert werden


def jetzt():
    """Die richtige Zeit (PC-Uhr + Korrektur). Überall statt time.time() benutzen, wo es auf den Takt ankommt."""
    return time.time() + korrektur


def ntp_abweichung(server, timeout=4.0, port=123):
    """Abweichung der PC-Uhr in Sekunden (positiv = PC-Uhr geht nach) und Laufzeit, per SNTP."""
    adr = socket.getaddrinfo(server, port, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        paket = bytearray(48)
        paket[0] = 0x23                                  # LI=0, Version 4, Modus 3 (Client)
        t1 = time.time()
        sek = int(t1) + NTP_1970
        paket[40:48] = struct.pack("!II", sek, int((t1 % 1) * 2 ** 32))
        s.sendto(bytes(paket), adr)
        daten, _ = s.recvfrom(512)
        t4 = time.time()
    finally:
        s.close()
    if len(daten) < 48:
        raise ValueError("kurze Antwort")

    def ts(o):
        a, b = struct.unpack("!II", daten[o:o + 8])
        return a - NTP_1970 + b / 2 ** 32
    t2, t3 = ts(32), ts(40)
    if t3 <= 0:
        raise ValueError("Server ohne Zeit")
    abw = ((t2 - t1) + (t3 - t4)) / 2.0                  # so viel geht die PC-Uhr NACH (positiv)
    laufzeit = (t4 - t1) - (t3 - t2)
    return abw, laufzeit


def windows_uhr_stellen(sekunden):
    """Windows-Uhr um sekunden verstellen (Windows fragt nach dem Administratorrecht)."""
    import ctypes
    befehl = "-NoProfile -WindowStyle Hidden -Command Set-Date -Adjust ([TimeSpan]::FromMilliseconds(%d))" % int(round(sekunden * 1000))
    r = ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", befehl, None, 0)
    return r > 32                                        # > 32 = gestartet; abgelehnt/abgebrochen sonst


def zahl(x):
    return ("%+.2f" % x).replace(".", ",")


class ZeitAbgleich(QObject):
    ergebnis = pyqtSignal(bool, float, str)              # ok, Abweichung, Text

    def __init__(self, app, log=print):
        super().__init__()
        self.app, self.log = app, log
        self.letzte_abw = None
        self.letzte_zeit = 0
        self.text = "noch nicht geprüft"
        self.laeuft = False
        self.t = QTimer(self)
        self.t.timeout.connect(lambda: self.pruefen(auto=True))
        self.ergebnis.connect(self._ergebnis)
        m = app.E.m
        if not m.get("ZeitAutoV1"):                      # einmalig: automatischer Abgleich ist jetzt Vorgabe
            m["ZeitAutoV1"] = True
            m["ZeitAuto"] = True
        self.einstellen()

    # ---------- Einstellungen ----------
    def einstellen(self):
        m = self.app.E.m
        if m.get("ZeitAuto", True):
            self.t.start(int(m.get("ZeitMinuten", 30)) * 60 * 1000)
            if time.time() - self.letzte_zeit > 60:
                QTimer.singleShot(4000, lambda: self.pruefen(auto=True))
        else:
            self.t.stop()

    # ---------- Zeitserver ----------
    def pruefen(self, auto=False, anwenden=False):
        """anwenden=True: Ergebnis sofort im Programm ausgleichen (Klick auf „Uhr prüfen“)."""
        if self.laeuft:
            return
        self.laeuft = True
        self._anwenden = anwenden
        server = self.app.E.m.get("ZeitServer") or SERVER[0]
        threading.Thread(target=self._abfragen, args=(server, auto), daemon=True).start()

    def _abfragen(self, server, auto):
        liste = [server] + [s for s in SERVER if s != server]
        fehler = ""
        for s in liste:
            try:
                abw, lauf = ntp_abweichung(s)
                self.ergebnis.emit(True, abw, "%s|%s|%d" % (s, "auto" if auto else "", int(lauf * 1000)))
                return
            except Exception as e:
                fehler = "%s: %s" % (s, e)
        self.ergebnis.emit(False, 0.0, fehler)

    def _ergebnis(self, ok, abw, text):
        global korrektur
        self.laeuft = False
        self.letzte_zeit = time.time()
        if not ok:
            self.text = "Zeitserver nicht erreichbar (%s)" % text
            self.app.status("Uhrzeit: " + self.text, 8000)
            return
        server, auto, lauf = text.split("|")
        self.letzte_abw = abw
        self.text = "PC-Uhr geht %s s %s (%s, Laufzeit %s ms, geprüft %s)" % (
            ("%.2f" % abs(abw)).replace(".", ","), "nach" if abw > 0 else "vor", server, lauf, time.strftime("%H:%M:%S"))
        m = self.app.E.m
        if (auto and m.get("ZeitAuto", True)) or getattr(self, "_anwenden", False):
            korrektur = abw                              # im Programm ausgleichen
            self.text += " – im Programm ausgeglichen"
        self._anwenden = False
        try:
            self.app.dt_nach_abgleich(abw)
        except Exception:
            pass
        self.log("Uhrzeit: " + self.text)
        self.app.status("Uhrzeit: " + self.text, 8000)
        self.app.zeit_anzeigen()

    def im_programm_ausgleichen(self):
        global korrektur
        if self.letzte_abw is not None:
            korrektur = self.letzte_abw
            self.app.zeit_anzeigen()

    def zuruecksetzen(self):
        global korrektur
        korrektur = 0.0
        self.app.zeit_anzeigen()

    # ---------- ohne Internet: aus den DT-Werten ----------
    def dt_auswerten(self, werte):
        """werte: DT-Werte starker Stationen der letzten 2 Minuten. Gibt True zurück, wenn nachgestellt wurde."""
        global korrektur
        if not self.app.E.m.get("ZeitDT", False) or len(werte) < 8:
            return False
        w = sorted(werte)
        median = w[len(w) // 2]
        if abs(median) < 0.2:
            return False
        schritt = max(-0.5, min(0.5, -median * 0.6))     # vorsichtig in Schritten, nicht auf einmal
        korrektur += schritt
        self.text = "aus den Signalen nachgestellt: %s s (Mittel-DT war %s s)" % (zahl(schritt), zahl(median))
        self.log("Uhrzeit: " + self.text)
        self.app.zeit_anzeigen()
        return True
