# -*- coding: utf-8 -*-
"""Rotor über PstRotator (YO3DMU) steuern – UDP wie im PstRotator-Handbuch, Abschnitt „UDP Control“.

PstRotator hört auf dem UDP-Port (Vorgabe 12000) und antwortet an Port + 1:
  <PST><AZIMUTH>85</AZIMUTH></PST>   Rotor auf 85° drehen
  <PST><STOP>1</STOP></PST>          anhalten
  <PST><PARK>1</PARK></PST>          in die Parkstellung
  <PST>AZ?</PST>                     Antwort „AZ:123.4“ an Port + 1

In PstRotator muss „Setup → UDP Control“ eingeschaltet sein (Port unter „Communication → UDP Control Port“).
Welches Steuergerät am PC hängt (Yaesu GS-232, ERC, …), erledigt PstRotator."""
import re
import time

from PyQt5.QtCore import QObject, QTimer, pyqtSignal
from PyQt5.QtNetwork import QAbstractSocket, QHostAddress, QHostInfo, QUdpSocket

AZ_RE = re.compile(r"AZ\s*:\s*(-?\d+(?:[.,]\d+)?)")
STILL_ZEIT = 3.0          # so lange ohne Bewegung = Rotor steht


class PstRotator(QObject):
    """Verbindung zu PstRotator. Meldet die Rotor-Richtung (azimut) und den Zustand als Text."""
    azimut = pyqtSignal(float)
    zustand = pyqtSignal(str)

    def __init__(self, host="127.0.0.1", port=12000, parent=None):
        super().__init__(parent)
        self.host, self.port = host, int(port)
        self.sock = None
        self.ist = None                 # letzte gemeldete Richtung
        self.antwort_t = 0.0            # Zeit der letzten Antwort
        self.bewegt_t = 0.0             # Zeit der letzten Bewegung
        self.befehl_t = 0.0             # Zeit des letzten Drehbefehls
        self.fehler = ""
        self._adresse = None
        self._uhr = QTimer(self)
        self._uhr.setInterval(1000)
        self._uhr.timeout.connect(self._fragen)

    # ---------- an / aus ----------
    def starten(self):
        self.stoppen()
        self.sock = QUdpSocket(self)
        # Antworten kommen an Port + 1; andere Programme dürfen den Port mitbenutzen
        ok = self.sock.bind(QHostAddress(QHostAddress.AnyIPv4), self.port + 1,
                            QUdpSocket.ShareAddress | QUdpSocket.ReuseAddressHint)
        if not ok:
            self.fehler = "UDP-Port %d ist belegt" % (self.port + 1)
            self.zustand.emit("Rotor: " + self.fehler)
            self.sock = None
            return False
        self.fehler = ""
        self.sock.readyRead.connect(self._lesen)
        self._adresse = self._aufloesen(self.host)
        self.ist, self.antwort_t = None, 0.0
        self._uhr.start()
        self._fragen()
        self.zustand.emit("Rotor: warte auf PstRotator …")
        return True

    def stoppen(self):
        self._uhr.stop()
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock.deleteLater()
        self.sock = None
        self.ist = None

    def laeuft(self):
        return self.sock is not None

    def antwortet(self):
        return self.sock is not None and self.ist is not None and time.time() - self.antwort_t < 4.0

    def steht(self):
        """Rotor bewegt sich seit ein paar Sekunden nicht mehr."""
        return self.antwortet() and time.time() - self.bewegt_t >= STILL_ZEIT

    # ---------- Befehle ----------
    def drehen(self, az):
        self.befehl_t = time.time()
        self._senden("<PST><AZIMUTH>%d</AZIMUTH></PST>" % (int(round(az)) % 360))

    def anhalten(self):
        self._senden("<PST><STOP>1</STOP></PST>")

    def parken(self):
        self.befehl_t = time.time()
        self._senden("<PST><PARK>1</PARK></PST>")

    # ---------- intern ----------
    @staticmethod
    def _aufloesen(host):
        adr = QHostAddress(host)
        if adr.isNull():
            info = QHostInfo.fromName(host)
            adr = next((x for x in info.addresses() if x.protocol() == QAbstractSocket.IPv4Protocol), QHostAddress())
        return adr

    def _senden(self, text):
        if self.sock is None or self._adresse is None or self._adresse.isNull():
            return
        self.sock.writeDatagram(text.encode("ascii"), self._adresse, self.port)

    def _fragen(self):
        self._senden("<PST>AZ?</PST>")
        if self.sock is not None and self.ist is not None and time.time() - self.antwort_t > 4.0:
            self.ist = None
            self.zustand.emit("Rotor: keine Antwort von PstRotator")
        elif self.sock is not None and self.ist is None and time.time() - self.antwort_t > 4.0:
            self.zustand.emit("Rotor: keine Antwort von PstRotator")

    def _lesen(self):
        while self.sock is not None and self.sock.hasPendingDatagrams():
            daten, _adr, _port = self.sock.readDatagram(max(1, self.sock.pendingDatagramSize()))
            text = bytes(daten).decode("ascii", "replace")
            m = None
            for m in AZ_RE.finditer(text):
                pass
            if m is None:
                continue
            az = float(m.group(1).replace(",", ".")) % 360.0
            jetzt = time.time()
            if self.ist is None or abs(((az - self.ist) + 180) % 360 - 180) >= 0.5:
                self.bewegt_t = jetzt
            erst = self.ist is None
            self.ist, self.antwort_t = az, jetzt
            if erst:
                self.zustand.emit("Rotor: verbunden")
            self.azimut.emit(az)


# ---------- Reiter „Rotor“ in den Einstellungen ----------
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,  # noqa: E402
                             QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget)


class EinstellReiter(QScrollArea):
    """Einstellungen für Rotor (PstRotator) und Antenne. Übernommen wird mit „OK“ (uebernehmen)."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        m = app.E.m
        self.setWidgetResizable(True)
        innen = QWidget()
        lay = QVBoxLayout(innen)

        g = QGroupBox("Verbindung zu PstRotator (UDP)")
        f = QFormLayout(g)
        self.an = QCheckBox("Mit PstRotator verbinden")
        self.an.setChecked(bool(m.get("RotorAn", False)))
        self.an.setToolTip("PstRotator jede Sekunde nach der Richtung fragen und den Rotor drehen.\n"
                           "Braucht ein Steuergerät am PC (z. B. Yaesu GS-232) und PstRotator mit „UDP Control“.")
        f.addRow("", self.an)
        self.host = QLineEdit(m.get("RotorHost") or "127.0.0.1")
        self.host.setToolTip("127.0.0.1, wenn PstRotator auf diesem PC läuft, sonst die Adresse des anderen PCs")
        f.addRow("Adresse:", self.host)
        z = QHBoxLayout()
        self.port = QSpinBox()
        self.port.setRange(1024, 65534)
        self.port.setValue(int(m.get("RotorPort") or 12000))
        self.port.setToolTip("Wie in PstRotator unter „Communication → UDP Control Port“ (Vorgabe 12000)")
        self.antwort = QLabel("")
        self.antwort.setStyleSheet("QLabel{color:#64748b}")
        self.port.valueChanged.connect(self._antwort_port)
        z.addWidget(self.port)
        z.addWidget(self.antwort, 1)
        f.addRow("UDP-Port:", z)
        z = QHBoxLayout()
        self.test = QPushButton("Verbindung testen")
        self.test.setToolTip("PstRotator nach der Richtung fragen (wartet bis zu 3 Sekunden)")
        self.test.clicked.connect(self._testen)
        self.ergebnis = QLabel("")
        z.addWidget(self.test)
        z.addWidget(self.ergebnis, 1)
        f.addRow("", z)
        lay.addWidget(g)

        g = QGroupBox("Bedienung")
        f = QFormLayout(g)
        self.folgt = QCheckBox("Beam-Richtung dreht den Rotor")
        self.folgt.setChecked(bool(m.get("RotorFolgt", True)))
        self.folgt.setToolTip("Klick auf die Karte, „Auf DX richten“ und „Langer Weg“ drehen den Rotor.\n"
                              "Aus: der Rotor wird nur angezeigt.")
        f.addRow("", self.folgt)
        self.auto_dx = QCheckBox("Bei neuer DX-Station automatisch auf DX richten (kurzer Weg)")
        self.auto_dx.setChecked(bool(m.get("RotorAutoDX", False)))
        self.auto_dx.setToolTip("Sobald im Feld „DX Call“ eine neue Station steht (Doppelklick, Wait & Pounce, Antwort auf CQ),\n"
                                "wird der Beam auf sie gerichtet – mit Rotor-Verbindung dreht der Rotor mit.")
        f.addRow("", self.auto_dx)
        lay.addWidget(g)

        g = QGroupBox("Antenne")
        f = QFormLayout(g)
        from dxm_beam import ANTENNEN
        self.elemente = QComboBox()
        for n, w in ANTENNEN:
            self.elemente.addItem("%d Elemente (Keule ≈ %d°)" % (n, w), n)
        self.elemente.setCurrentIndex(max(0, self.elemente.findData(int(m.get("BeamElemente", 4) or 4))))
        f.addRow("Yagi:", self.elemente)
        self.keule = QSpinBox()
        self.keule.setRange(0, 180)
        self.keule.setSuffix("°")
        self.keule.setSpecialValueText("Richtwert aus der Elementzahl")
        self.keule.setValue(int(m.get("BeamKeule", 0) or 0))
        self.keule.setToolTip("Öffnungswinkel (−3 dB, horizontal) aus dem Datenblatt deiner Antenne.\n"
                              "0 = Richtwert aus der Elementzahl.")
        f.addRow("Keule laut Datenblatt:", self.keule)
        lay.addWidget(g)

        g = QGroupBox("So richtest du PstRotator ein")
        v = QVBoxLayout(g)
        hilfe = QLabel("1. PstRotator starten und dein Steuergerät einrichten (z. B. Yaesu GS-232).\n"
                       "2. In PstRotator deinen Locator eintragen.\n"
                       "3. In PstRotator „Communication → UDP Control Port“: 12000 (Vorgabe).\n"
                       "4. In PstRotator „Setup → UDP Control“ einschalten.\n"
                       "5. Hier „Mit PstRotator verbinden“ einschalten und „Verbindung testen“.")
        hilfe.setWordWrap(True)
        v.addWidget(hilfe)
        lay.addWidget(g)
        lay.addStretch(1)
        self.setWidget(innen)
        self._antwort_port()

    def _antwort_port(self, *_):
        self.antwort.setText("Antworten kommen an Port %d" % (self.port.value() + 1))

    def _testen(self):
        """Mit den Werten im Fenster fragen; die laufende Verbindung ruht so lange."""
        import time as _t
        from PyQt5.QtWidgets import QApplication
        beam = getattr(self.app, "beam", None)
        haupt = getattr(beam, "rotor", None)
        lief = bool(haupt is not None and haupt.laeuft())
        if lief:
            haupt.stoppen()
        probe = PstRotator(self.host.text().strip() or "127.0.0.1", self.port.value(), self)
        self.ergebnis.setText("frage PstRotator …")
        self.ergebnis.setStyleSheet("")
        self.test.setEnabled(False)
        try:
            if probe.starten():
                ende = _t.time() + 3.0
                while _t.time() < ende and probe.ist is None:
                    QApplication.processEvents()
                    _t.sleep(0.03)
            if probe.ist is not None:
                self.ergebnis.setText("PstRotator antwortet: Rotor steht auf %d°" % (round(probe.ist) % 360))
                self.ergebnis.setStyleSheet("QLabel{color:#16a34a; font-weight:bold}")
            else:
                self.ergebnis.setText(probe.fehler or "Keine Antwort – läuft PstRotator mit „UDP Control“?")
                self.ergebnis.setStyleSheet("QLabel{color:#d97706; font-weight:bold}")
        finally:
            probe.stoppen()
            self.test.setEnabled(True)
            if lief:
                haupt.starten()

    def uebernehmen(self):
        m = self.app.E.m
        m["RotorAn"] = self.an.isChecked()
        m["RotorHost"] = self.host.text().strip() or "127.0.0.1"
        m["RotorPort"] = self.port.value()
        m["RotorFolgt"] = self.folgt.isChecked()
        m["RotorAutoDX"] = self.auto_dx.isChecked()
        m["BeamElemente"] = self.elemente.currentData()
        m["BeamKeule"] = self.keule.value()
        beam = getattr(self.app, "beam", None)
        if beam is not None and hasattr(beam, "einstellungen_neu"):
            beam.einstellungen_neu()
