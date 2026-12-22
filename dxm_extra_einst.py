# -*- coding: utf-8 -*-
"""Reiter „DX Expedition“ im Einstellungsfenster: die Einstellungen der ersten Version
(Filter, gesuchte Rufzeichen/Länder, Ansagen, False Decodes, Karte, Darstellung).
Gespeichert wird nur in den eigenen Einstellungen – WS.ini bleibt unberührt."""
import os
import threading
import time

from PyQt5.QtCore import Qt, QTimer

from PyQt5.QtWidgets import (QCheckBox, QSlider, QGridLayout, QTableWidget, QTableWidgetItem, QHeaderView,
                             QFileDialog, QAbstractItemView, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QScrollArea, QSpinBox, QVBoxLayout, QWidget)

HIER = os.path.dirname(os.path.abspath(__file__))
TOENE = {"TonMich": ("Ich werde gerufen", "Ich-werde-gerufen.mp3"),
         "TonLand": ("Gesuchtes Land gefunden", "Gesuchtes-Land-gefunden_1.mp3"),
         "TonCall": ("Gesuchtes Rufzeichen gefunden", "Gesuchtes-Rufzeichen-gefunden_1.mp3")}
TOENE_ALLE = dict(TOENE, TonDXE=("DX-Expedition gehört", "DX-Expedition.wav"), TonCQ=("Jemand ruft CQ", "CQ.wav"))
CQ_FILTER = [("alle", "jede Station"), ("neu_call", "nur Rufzeichen, die auf dem Band noch fehlen"),
             ("neu_land", "nur Länder, die auf dem Band noch fehlen")]
KONTINENTE = [("", "Alle"), ("EU", "Europa"), ("AF", "Afrika"), ("AS", "Asien"), ("NA", "Nordamerika"),
              ("SA", "Südamerika"), ("OC", "Ozeanien"), ("AN", "Antarktis")]


def ton_abspielen(datei, danach=None):
    """MP3/WAV über Windows (MCI) abspielen, ohne die Oberfläche aufzuhalten.
    danach: wird nach dem Ton aufgerufen (z. B. die Sprachausgabe), damit sich nichts überlagert."""
    pfad = datei if os.path.isabs(datei) else os.path.join(HIER, "sounds", datei)
    if os.name != "nt" or not os.path.isfile(pfad):
        if danach:
            danach()
        return

    def lauf():
        import ctypes
        mci = ctypes.windll.winmm.mciSendStringW
        alias = "dxe%d" % threading.get_ident()
        mci('open "%s" type mpegvideo alias %s' % (pfad, alias), None, 0, None)
        mci("play %s wait" % alias, None, 0, None)
        mci("close %s" % alias, None, 0, None)
        if danach:
            danach()

    threading.Thread(target=lauf, daemon=True).start()


def dxe_ton_erzeugen(pfad, folge="-.. -..-   -.. -..-", ton=750.0):
    """Eigenen Hinweiston erzeugen: zweimal „DX“ in Morse (-.. -..-), 750 Hz, etwa 22 WpM.
    Für CQ: „CQ“ in Morse (-.-. --.-) mit 650 Hz – klingt anders als der DX-Ton."""
    import math
    import struct
    import wave
    rate, dit = 22050, 0.055
    proben = []

    def stueck(dauer, an):
        n = int(rate * dauer)
        rampe = int(rate * 0.005)
        for i in range(n):
            h = min(1.0, i / rampe, (n - 1 - i) / rampe) if an else 0.0
            proben.append(int(26000 * h * math.sin(2 * math.pi * ton * i / rate)) if an else 0)

    for z in folge:
        if z == ".":
            stueck(dit, True)
        elif z == "-":
            stueck(3 * dit, True)
        else:
            stueck(2 * dit, False)
            continue
        stueck(dit, False)
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with wave.open(pfad, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<%dh" % len(proben), *proben))


def dxe_mp3():
    """sounds/dx_expedition.mp3 (Groß-/Kleinschreibung egal), falls vorhanden – hat Vorrang vor dem Morse-Ton."""
    ordner = os.path.join(HIER, "sounds")
    try:
        for n in os.listdir(ordner):
            if n.lower().replace("-", "_") == "dx_expedition.mp3":
                return os.path.join(ordner, n)
    except OSError:
        pass
    return ""


def ton_datei(art, m):
    """Datei für eine Ansage. Bei der DX-Expedition: eigene Datei des Benutzers oder unser Morse-„DX“,
    bei CQ: Morse-„CQ“ (wird beim ersten Mal erzeugt)."""
    if art == "TonCQ":
        pfad = os.path.join(HIER, "sounds", "CQ.wav")
        if not os.path.isfile(pfad):
            try:
                dxe_ton_erzeugen(pfad, "-.-. --.-", 650.0)
            except Exception:
                pfad = os.path.join(os.environ.get("LOCALAPPDATA", HIER), "WSJT-X DX Expedition", "CQ.wav")
                if not os.path.isfile(pfad):
                    dxe_ton_erzeugen(pfad, "-.-. --.-", 650.0)
        return pfad
    if art != "TonDXE":
        return TOENE_ALLE[art][1]
    eigen = m.get("TonDXEDatei", "")
    if eigen and os.path.isfile(eigen):
        return eigen
    mp3 = dxe_mp3()
    if mp3:
        return mp3
    pfad = os.path.join(HIER, "sounds", "DX-Expedition.wav")
    if not os.path.isfile(pfad):
        try:
            dxe_ton_erzeugen(pfad)
        except Exception:
            pfad = os.path.join(os.environ.get("LOCALAPPDATA", HIER), "WSJT-X DX Expedition", "DX-Expedition.wav")
            if not os.path.isfile(pfad):
                dxe_ton_erzeugen(pfad)
    return pfad


def liste(text):
    return [t.strip().upper() for t in text.replace(";", ",").replace("\n", ",").split(",") if t.strip()]


class Reiter(QScrollArea):
    def __init__(self, app):
        super().__init__()
        self.app = app
        m = app.E.m
        self.setWidgetResizable(True)
        innen = QWidget()
        lay = QVBoxLayout(innen)

        # --- Stationen / Filter ---
        g = QGroupBox("Stationen-Tabelle und Karte: Filter")
        f = QFormLayout(g)
        self.snr = QComboBox()
        import dxm_stationen as S
        for key, name, _, _, tip in S.SNR_STUFEN:
            self.snr.addItem("%s (%s)" % (name, tip), key)
        self.snr.setCurrentIndex(max(0, self.snr.findData(m.get("StationenSNR", "all"))))
        f.addRow("SNR-Stufe:", self.snr)
        z = QHBoxLayout()
        self.dmin, self.dmax = QSpinBox(), QSpinBox()
        for sp, k, d in ((self.dmin, "DistMin", 0), (self.dmax, "DistMax", 0)):
            sp.setRange(0, 20000)
            sp.setSingleStep(500)
            sp.setSuffix(" km")
            sp.setValue(int(m.get(k, d) or 0))
            sp.setSpecialValueText("—")
        z.addWidget(QLabel("von"))
        z.addWidget(self.dmin)
        z.addWidget(QLabel("bis"))
        z.addWidget(self.dmax)
        z.addStretch(1)
        f.addRow("Entfernung:", z)
        self.kont = QComboBox()
        for k, n in KONTINENTE:
            self.kont.addItem(n, k)
        self.kont.setCurrentIndex(max(0, self.kont.findData(m.get("Kontinent", ""))))
        f.addRow("Kontinent:", self.kont)
        self.cq = QCheckBox("nur Stationen, die CQ rufen")
        self.cq.setChecked(bool(m.get("StationenCQ", False)))
        self.band = QCheckBox("nur das aktuelle Band")
        self.band.setChecked(bool(m.get("StationenBand", True)))
        f.addRow("", self.cq)
        f.addRow("", self.band)
        self.gearb_aus = QCheckBox("auf diesem Band gearbeitete Stationen ausblenden (auch in der Bandaktivität)")
        self.gearb_aus.setToolTip("Dasselbe wie im Menü Filter. Wer dich ruft und deine Gegenstation im laufenden QSO bleiben sichtbar.")
        self.gearb_aus.setChecked(bool(m.get("GearbeiteteAus", True)))
        f.addRow("", self.gearb_aus)
        self.ign = QLineEdit(", ".join(m.get("Ignorieren", [])))
        self.ign.setPlaceholderText("Rufzeichen mit Komma getrennt (auch über den Knopf „Ignorieren“)")
        f.addRow("Ignorieren:", self.ign)
        lay.addWidget(g)

        # --- DX-Expeditionen ---
        g = QGroupBox("DX-Expeditionen: Ton, Ansage, Farbe")
        v = QVBoxLayout(g)
        v.addWidget(QLabel("Die Rufzeichen der DX-Expeditionen trägst du im Reiter „Gesucht & Alarm“ neben der Karte ein "
                           "(oder mit der rechten Maustaste in der Bandaktivität). Hier stellst du Ton, Ansage und Farbe ein."))
        f = QFormLayout()
        zz = QHBoxLayout()
        self.dxe_ton = QCheckBox("Ton abspielen")
        self.dxe_ton.setChecked(bool(m.get("TonDXE", True)))
        self.dxe_datei = QComboBox()
        self.dxe_datei.addItem("dx_expedition.mp3 (Ordner sounds)" if dxe_mp3() else "„DX“ in Morse (eingebaut)", "")
        eigen = m.get("TonDXEDatei", "")
        if eigen:
            self.dxe_datei.addItem(os.path.basename(eigen), eigen)
            self.dxe_datei.setCurrentIndex(1)
        waehlen = QPushButton("Eigene Datei …")
        waehlen.clicked.connect(self._dxe_datei_waehlen)
        hoeren = QPushButton("Anhören")
        hoeren.clicked.connect(lambda: ton_abspielen(ton_datei("TonDXE", {"TonDXEDatei": self.dxe_datei.currentData()})))
        for w in (self.dxe_ton, self.dxe_datei, waehlen, hoeren):
            zz.addWidget(w)
        zz.addStretch(1)
        f.addRow("Ton:", zz)
        self.dxe_spr = QCheckBox("Sprachausgabe: „DX-Expedition. Victor Kilo Neun …, Weihnachtsinsel“")
        self.dxe_spr.setChecked(bool(m.get("Spr_TonDXE", True)))
        f.addRow("Ansage:", self.dxe_spr)
        self.dxe_farbe = QCheckBox("Hervorheben: Bandaktivität dunkelrot und fett, Karte mit goldenem Stern und Leiste")
        self.dxe_farbe.setChecked(bool(m.get("DXEFarbe", True)))
        f.addRow("Farbe:", self.dxe_farbe)
        self.dxe_puls = QCheckBox("Auf der Karte: pulsierender goldener Ring um den Stern")
        self.dxe_puls.setChecked(bool(m.get("DXEPuls", True)))
        self.dxe_farbe.toggled.connect(self.dxe_puls.setEnabled)
        self.dxe_puls.setEnabled(self.dxe_farbe.isChecked())
        f.addRow("", self.dxe_puls)
        v.addLayout(f)
        lay.addWidget(g)

        # --- Gesucht + Ansagen ---
        g = QGroupBox("Ansagen (Töne)")
        f = QFormLayout(g)
        f.addRow(QLabel("Gesuchte Rufzeichen und Länder: Reiter „Gesucht & Alarm“ neben der Karte."))
        self.toene = {}
        for k, (text, datei) in TOENE.items():
            zz = QHBoxLayout()
            cb = QCheckBox(text)
            cb.setChecked(bool(m.get(k, True)))
            test = QPushButton("Anhören")
            test.clicked.connect(lambda _=False, d=datei: ton_abspielen(d))
            zz.addWidget(cb)
            zz.addWidget(test)
            zz.addStretch(1)
            self.toene[k] = cb
            f.addRow("Ansage:" if k == "TonMich" else "", zz)
        self.nur_cq = QCheckBox("Alarm nur, wenn die Station CQ ruft")
        self.nur_cq.setChecked(bool(m.get("TonNurCQ", False)))
        f.addRow("", self.nur_cq)
        lay.addWidget(g)

        # --- Sprachausgabe ---
        g = QGroupBox("Sprachausgabe: Rufzeichen und Länder vorlesen (Piper-Stimme oder Windows-Stimme)")
        f = QFormLayout(g)
        self.spr_an = QCheckBox("Sprachausgabe einschalten")
        self.spr_an.setChecked(bool(m.get("SprAn", False)))
        f.addRow(self.spr_an)
        raster = QGridLayout()
        self.spr_was = {}
        for i, (k, text, std) in enumerate((("TonMich", "Ich werde gerufen", True),
                                            ("TonCall", "Gesuchtes Rufzeichen", True),
                                            ("TonLand", "Gesuchtes Land", True),
                                            ("NeuLand", "Neues Land (zum ersten Mal seit Programmstart)", False),
                                            ("AlleCQ", "Jede Station, die CQ ruft (kann viel werden)", False))):
            cb = QCheckBox(text)
            cb.setChecked(bool(m.get("Spr_" + k, std)))
            self.spr_was[k] = cb
            raster.addWidget(cb, i // 2, i % 2)
        f.addRow("Ansagen bei:", raster)
        zz = QHBoxLayout()
        self.spr_land = QCheckBox("Land")
        self.spr_land.setChecked(bool(m.get("SprLand", True)))
        self.spr_snr = QCheckBox("Signal (SNR)")
        self.spr_snr.setChecked(bool(m.get("SprSNR", False)))
        self.spr_km = QCheckBox("Entfernung")
        self.spr_km.setChecked(bool(m.get("SprKm", False)))
        zz.addWidget(QLabel("Rufzeichen, dazu:"))
        for w in (self.spr_land, self.spr_snr, self.spr_km):
            zz.addWidget(w)
        zz.addStretch(1)
        f.addRow("Inhalt:", zz)
        self.spr_art = QComboBox()
        self.spr_art.addItem("Buchstabe für Buchstabe (De, Enn, Neun, Err, E, Ha)", "buchstaben")
        self.spr_art.addItem("Buchstabiertafel (Delta November Neun Romeo Echo Hotel)", "icao")
        self.spr_art.setCurrentIndex(max(0, self.spr_art.findData(m.get("SprBuchstabieren", "buchstaben"))))
        f.addRow("Rufzeichen sprechen:", self.spr_art)
        self.spr_stimme = QComboBox()
        sp = getattr(app, "sprecher", None)
        import dxm_sprache
        self.spr_stimme.addItem("Automatisch (Piper Thorsten, sonst deutsche Windows-Stimme)", "")
        for name, pfad in dxm_sprache.piper_stimmen():
            self.spr_stimme.addItem(name, "piper:" + pfad)
        for name, kultur in (sp.stimmen if sp else []):
            self.spr_stimme.addItem("Windows: %s (%s)" % (name, kultur), name)
        self.spr_stimme.setCurrentIndex(max(0, self.spr_stimme.findData(m.get("SprStimme", ""))))
        zst = QHBoxLayout()
        zst.addWidget(self.spr_stimme, 1)
        pip = QPushButton("Piper-Ordner …")
        pip.setToolTip("Ordner mit piper.exe und den Stimmen (*.onnx) wählen.\n"
                       "Gefunden wird von selbst: Ordner „piper“ neben dem Programm und im Amateurfunk-Trainer.\n"
                       "Jetzt: " + (dxm_sprache.piper_ordner() or "keiner gefunden"))
        pip.clicked.connect(self._piper_ordner)
        zst.addWidget(pip)
        f.addRow("Stimme:", zst)
        zz = QHBoxLayout()
        self.spr_tempo = QSlider(Qt.Horizontal)
        self.spr_tempo.setRange(-5, 5)
        self.spr_tempo.setValue(int(m.get("SprTempo", 0)))
        self.spr_laut = QSlider(Qt.Horizontal)
        self.spr_laut.setRange(10, 100)
        self.spr_laut.setValue(int(m.get("SprLaut", 100)))
        zz.addWidget(QLabel("Tempo"))
        zz.addWidget(self.spr_tempo, 1)
        zz.addSpacing(16)
        zz.addWidget(QLabel("Lautstärke"))
        zz.addWidget(self.spr_laut, 1)
        probe = QPushButton("Probe")
        probe.clicked.connect(self._probe)
        zz.addSpacing(16)
        zz.addWidget(probe)
        abc = QPushButton("Alphabet")
        abc.setToolTip("Das ganze Buchstabieralphabet anhören (Alfa, Bravo, Charlie …)")
        abc.clicked.connect(self._alphabet)
        zz.addWidget(abc)
        f.addRow("Klang:", zz)
        if sp is not None and sp.fehler:
            f.addRow("", QLabel(sp.fehler))
        lay.addWidget(g)

        # --- Beta ---
        g = QGroupBox("Beta (zum Ausprobieren, jederzeit abschaltbar)")
        f = QFormLayout(g)
        self.falsch = QCheckBox("False Decodes zeigen (lila, kursiv) – was WSJT-X als wahrscheinlich falsch verwirft")
        self.falsch.setChecked(bool(m.get("FalseDecodes", False)))
        f.addRow(self.falsch)
        self.landneben = QCheckBox("Land neben dem Rufzeichen, z. B. DN9REH [Germany]")
        self.landneben.setChecked(bool(m.get("LandNebenCall", True)))
        f.addRow(self.landneben)
        self.fahnespalte = QCheckBox("Fahnen in einer Reihe untereinander (vor der Nachricht statt vor dem Rufzeichen)")
        self.fahnespalte.setChecked(bool(m.get("FahneSpalte", True)))
        f.addRow(self.fahnespalte)
        self.spaltenlinien = QCheckBox("Senkrechte Linien zwischen den Spalten (UTC, dB, DT, Freq, Nachricht, Entfernung) "
                                       "und die Spaltennamen darüber")
        self.spaltenlinien.setChecked(bool(m.get("SpaltenLinien", True)))
        f.addRow(self.spaltenlinien)
        lay.addWidget(g)

        # --- Uhrzeit ---
        import dxm_zeit
        g = QGroupBox("Uhrzeit-Abgleich (für FT8 muss die Uhr auf etwa 1 Sekunde stimmen)")
        f = QFormLayout(g)
        self.zeit_text = QLabel()
        self.zeit_text.setWordWrap(True)
        f.addRow("Stand:", self.zeit_text)
        self.zeit_server = QComboBox()
        self.zeit_server.setEditable(True)
        for sv, name in zip(dxm_zeit.SERVER, ("PTB Braunschweig 1", "PTB Braunschweig 2", "NTP-Pool Deutschland", "Microsoft")):
            self.zeit_server.addItem(sv)
            self.zeit_server.setItemData(self.zeit_server.count() - 1, name, Qt.ToolTipRole)
        self.zeit_server.setCurrentText(m.get("ZeitServer") or dxm_zeit.SERVER[0])
        f.addRow("Zeitserver:", self.zeit_server)
        zz = QHBoxLayout()
        pr = QPushButton("Jetzt prüfen")
        pr.clicked.connect(self._zeit_pruefen)
        aus = QPushButton("Im Programm ausgleichen")
        aus.setToolTip("Empfang, Senden und Uhr im Programm rechnen mit der richtigen Zeit.\n"
                       "Die Windows-Uhr bleibt unverändert, keine Administratorrechte nötig.")
        aus.clicked.connect(lambda: (self.app.zeit.im_programm_ausgleichen(), self.zeit_neu()))
        win = QPushButton("Windows-Uhr stellen …")
        win.setToolTip("Stellt die Uhr von Windows selbst. Windows fragt dabei nach dem Administratorrecht.")
        win.clicked.connect(self._windows_stellen)
        nul = QPushButton("Korrektur zurücksetzen")
        nul.clicked.connect(lambda: (self.app.zeit.zuruecksetzen(), self.zeit_neu()))
        for b in (pr, aus, win, nul):
            zz.addWidget(b)
        zz.addStretch(1)
        f.addRow("", zz)
        zz = QHBoxLayout()
        self.zeit_auto = QCheckBox("Automatisch abgleichen alle")
        self.zeit_auto.setChecked(bool(m.get("ZeitAuto", True)))
        self.zeit_min = QComboBox()
        for mi in (15, 30, 60, 120):
            self.zeit_min.addItem("%d Minuten" % mi, mi)
        self.zeit_min.setCurrentIndex(max(0, self.zeit_min.findData(int(m.get("ZeitMinuten", 30)))))
        zz.addWidget(self.zeit_auto)
        zz.addWidget(self.zeit_min)
        zz.addWidget(QLabel("(Zeitserver, im Programm ausgleichen – auch beim Start)"))
        zz.addStretch(1)
        f.addRow("", zz)
        self.zeit_dt = QCheckBox("Ohne Internet: aus den empfangenen Signalen (DT) abgleichen")
        self.zeit_dt.setToolTip("Liegen die starken Stationen im Mittel deutlich neben DT 0, geht die eigene Uhr falsch.\n"
                                "Das Programm stellt dann in kleinen Schritten nach – ideal für DX-Expeditionen ohne Internet.")
        self.zeit_dt.setChecked(bool(m.get("ZeitDT", False)))
        f.addRow("", self.zeit_dt)
        lay.addWidget(g)
        self.zeit_neu()

        # --- Karte ---
        g = QGroupBox("Karte")
        f = QFormLayout(g)
        self.stil = QComboBox()
        import dxm_kacheln as K
        for key, name, _, _ in K.STILE[:3]:
            self.stil.addItem(name, key)
        self.stil.addItem("Beam (Richtung und Keule)", "beam")
        self.stil.addItem(K.STILE[3][1], "builtin")
        i = self.stil.findData({"azimutal": "beam"}.get(m.get("KarteStil"), m.get("KarteStil", "builtin")))
        self.stil.setCurrentIndex(i if i >= 0 else self.stil.findData("builtin"))
        f.addRow("Kartenart:", self.stil)
        self.grau = QCheckBox("Graulinie (Tag/Nacht)")
        self.grau.setChecked(bool(m.get("KarteGrau", True)))
        self.zeiten = QCheckBox("Zeiten an den Schildern („jetzt“, „3 Min.“)")
        self.zeiten.setChecked(bool(m.get("KarteZeiten", True)))
        self.namen = QCheckBox("Rufzeichen und Fahnen auf der Karte")
        self.namen.setChecked(bool(m.get("KarteNamen", True)))
        self.alter = QComboBox()
        from dxm_karte import ALTER_MINUTEN, alter_name
        for mi in ALTER_MINUTEN:
            self.alter.addItem(alter_name(mi, True), mi)
        self.alter.setCurrentIndex(max(0, self.alter.findData(int(m.get("KarteAlter", 15)))))
        for w in (self.grau, self.zeiten, self.namen):
            f.addRow(w)
        f.addRow("Stationen zeigen, gehört in den letzten:", self.alter)
        lay.addWidget(g)

        # --- PSK Reporter: eigene Station ---
        g = QGroupBox("PSK Reporter: Angaben zu deiner Station (stehen bei deinen Spots auf pskreporter.info)")
        f = QFormLayout(g)
        self.psk_ant = QLineEdit(m.get("Antenne", ""))
        self.psk_ant.setPlaceholderText("z. B. Dipol 10 m Höhe, Vertikal, Endfed 20 m")
        self.psk_ant.setMaxLength(100)
        f.addRow("Antenne:", self.psk_ant)
        rig_cat = self.app.cfg("Rig") or ""
        self.psk_rig = QLineEdit(m.get("PSKRig", ""))
        self.psk_rig.setPlaceholderText(("leer = " + rig_cat) if rig_cat and rig_cat != "None" else "z. B. IC-7300 100 W")
        self.psk_rig.setMaxLength(100)
        f.addRow("Funkgerät:", self.psk_rig)
        f.addRow("", QLabel("Gilt, wenn in den Einstellungen → Reporting „PSK Reporter Spotting“ eingeschaltet ist."))
        lay.addWidget(g)

        # --- Darstellung ---
        g = QGroupBox("Darstellung")
        f = QFormLayout(g)
        import dxm_farben
        self.schema = QComboBox()
        for key, name in dxm_farben.SCHEMATA:
            self.schema.addItem(name, key)
        self.schema.setCurrentIndex(max(0, self.schema.findData("icom" if m.get("Dunkel") else "hell")))
        self.schema.setToolTip("Hell wie WSJT-X oder dunkel in den Farben der ICOM-Software RS-BA1.\n"
                               "Schnell umschalten: Menü Ansicht → Farbschema oder der Tag/Nacht-Schalter oben rechts.")
        f.addRow("Farbschema:", self.schema)
        import dxm_anzeige
        self.anzeige = QComboBox()
        for key, name in dxm_anzeige.STILE:
            self.anzeige.addItem(name, key)
        self.anzeige.setCurrentIndex(max(0, self.anzeige.findData(dxm_anzeige.gueltig(m.get("AnzeigeStil", dxm_anzeige.VORGABE)))))
        self.anzeige.setToolTip("Aussehen der großen Frequenzanzeige und der Uhr im Hauptfenster.\n"
                                "Schnell umschalten: rechte Maustaste auf der Anzeige.")
        za = QHBoxLayout()
        za.addWidget(QLabel("Frequenzanzeige und Uhr:"))
        za.addWidget(self.anzeige)
        za.addStretch(1)
        f.addRow(za)
        self.archiv = QCheckBox("Empfangenes nach einem Neustart wiederherstellen (Karte, Stationen, Bandaktivität – bis 24 Std.)")
        self.archiv.setChecked(bool(m.get("ArchivAn", True)))
        f.addRow(self.archiv)
        self.zeileninfo = QCheckBox("Bandaktivität / Rx-Frequenz: Klick auf eine Zeile öffnet das Info-Fenster – beim Darüberfahren:")
        self.zeileninfo.setChecked(bool(m.get("ZeilenInfo", True)))
        self.zeileninfo_ms = QComboBox()
        for ms, t in ((-1, "nichts (nur Klick)"), (0, "sofort"), (400, "nach 0,4 Sekunden"), (1000, "nach 1 Sekunde"),
                      (2000, "nach 2 Sekunden")):
            self.zeileninfo_ms.addItem(t, ms)
        self.zeileninfo_ms.setCurrentIndex(max(0, self.zeileninfo_ms.findData(int(m.get("ZeilenHoverMs", -1)))))
        zz = QHBoxLayout()
        zz.addWidget(self.zeileninfo)
        zz.addWidget(self.zeileninfo_ms)
        zz.addStretch(1)
        f.addRow(zz)
        self.doppel = QCheckBox("Doppelklick auf eine Zeile übernimmt die Station (wie WSJT-X) – sonst Knopf „Übernehmen“ im Info-Fenster")
        self.doppel.setChecked(bool(m.get("DoppelklickUebernehmen", False)))
        f.addRow(self.doppel)
        self.cq_zusatz = QComboBox()
        self.cq_zusatz.setEditable(True)
        for t in ("", "QRP", "DX", "POTA", "SOTA", "EU", "NA", "TEST"):
            self.cq_zusatz.addItem(t)
        self.cq_zusatz.setCurrentText(str(m.get("CQZusatz", "")))
        self.cq_zusatz.setToolTip("Wird in den CQ eingefügt, z. B. „CQ QRP DN9REH JN59“.\n"
                                  "Erlaubt sind 1–4 Buchstaben (QRP, DX, POTA …) oder 3 Ziffern.\n"
                                  "Leer = normaler CQ.")
        self.cq_zusatz.setMaximumWidth(110)
        zc = QHBoxLayout()
        zc.addWidget(QLabel("CQ-Zusatz:"))
        zc.addWidget(self.cq_zusatz)
        zc.addWidget(QLabel("z. B. QRP → „CQ QRP DN9REH JN59“"))
        zc.addStretch(1)
        f.addRow(zc)
        self.bandweg = QCheckBox("Beim Wechsel auf ein anderes Band alles Gehörte aus der Anzeige nehmen")
        self.bandweg.setChecked(bool(m.get("BandWechselLoeschen", True)))
        f.addRow(self.bandweg)
        self.rxnurmich = QCheckBox("Rx-Frequenz (rechts): nur Stationen, die mich rufen (aus = wie WSJT-X, "
                                   "zusätzlich alles auf der Rx-Frequenz ±10 Hz und die Gegenstation)")
        self.rxnurmich.setChecked(bool(m.get("RxNurMich", True)))
        f.addRow(self.rxnurmich)
        self.sofort = QCheckBox("Anruf auf mein CQ sofort beantworten: läuft mein nächstes CQ schon, wird es in den "
                                "ersten Sekunden abgebrochen und gleich geantwortet (keine 15 s Lücke)")
        self.sofort.setChecked(bool(m.get("SofortAntworten", True)))
        f.addRow(self.sofort)
        self.anrufer_min = QSpinBox()
        self.anrufer_min.setRange(0, 240)
        self.anrufer_min.setSingleStep(15)
        self.anrufer_min.setSuffix(" Min.")
        self.anrufer_min.setSpecialValueText("aus")
        self.anrufer_min.setValue(int(m.get("AnruferMinuten", 60) or 0))
        self.anrufer_min.setToolTip("Wer dich gerufen hat, bleibt so lange auf der Karte – auch wenn dort\n"
                                    "„Alter“ kürzer eingestellt ist. 0 = aus (wie alle anderen Stationen).")
        f.addRow("Anrufer auf der Karte halten:", self.anrufer_min)
        self.psk_min = QComboBox()
        self.psk_min.addItem("wie „Alter“ der Karte", 0)
        for mi in (15, 30, 60, 120, 360, 1440):
            self.psk_min.addItem(("%d Minuten" % mi) if mi < 60 else ("1 Stunde" if mi == 60 else "%d Stunden" % (mi // 60)), mi)
        self.psk_min.setCurrentIndex(max(0, self.psk_min.findData(int(m.get("PSKMinuten", 0) or 0) if m.get("PSKMinutenV2") else 0)))
        self.psk_min.setToolTip("So lange bleiben die Stationen, die dich laut PSK Reporter gehört haben, auf der Karte,\n"
                                "gezählt ab jetzt. „wie Alter“: dieselbe Zeit wie „Alter“ auf der Karte.\n"
                                "PSK Reporter liefert 5-10 Minuten verzögert – bei kurzem „Alter“ bleiben daher nur wenige\n"
                                "Stationen übrig. Wer mehr sehen will, stellt hier z. B. 15 oder 30 Minuten ein.")
        f.addRow("PSK Reporter auf der Karte:", self.psk_min)
        self.psk_hoerer = QCheckBox("PSK Reporter: auch Hörer/SDRs ohne Rufzeichen zeigen (z. B. „WESSEX“, „SWL-HOWA“)")
        self.psk_hoerer.setChecked(bool(m.get("PSKHoerer", False)))
        f.addRow(self.psk_hoerer)
        self.loc_pruefen = QCheckBox("Locator prüfen: passt er nicht zum Land des Rufzeichens (z. B. Japaner mit "
                                     "Locator im Atlantik), Station in der Landesmitte zeigen")
        self.loc_pruefen.setChecked(bool(m.get("LocatorPruefen", True)))
        f.addRow(self.loc_pruefen)
        self.log73 = QCheckBox("Automatisch ins Logbuch, sobald ich oder die Gegenstation 73 / RR73 sendet (ohne Rückfrage)")
        self.log73.setChecked(bool(m.get("Log73", True)))
        f.addRow(self.log73)
        self.rpt_versuche = QComboBox()
        self.rpt_versuche.addItem("nie (wie WSJT-X, bis der Tx-Wächter stoppt)", 0)
        for n in (3, 4, 5, 6, 8):
            self.rpt_versuche.addItem("nach %d Aussendungen ohne Antwort" % n, n)
        self.rpt_versuche.setCurrentIndex(max(0, self.rpt_versuche.findData(int(m.get("RapportVersuche", 3) or 0))))
        self.rpt_versuche.setToolTip("Gilt für Tx1, Tx2 und Tx3:\n"
                                     "Rufst du eine Station mit Tx1 und sie antwortet nach so vielen Anrufen nicht,\n"
                                     "geht Tx aus (Tx1 bleibt gewählt, „Tx aktivieren“ ruft wieder so oft).\n"
                                     "Bekommt die Gegenstation deinen Rapport nicht mit (sie wiederholt immer wieder\n"
                                     "ihren Locator oder ihren Rapport), wird das QSO nach so vielen Aussendungen\n"
                                     "von Tx2 bzw. Tx3 aufgegeben: zurück auf CQ, Tx aus wie nach einem fertigen QSO.\n"
                                     "Es wird kein 73 gesendet, weil das QSO nicht vollständig ist.\n"
                                     "Ruft die Station danach weiter, antwortet das Programm ihr 10 Minuten lang\n"
                                     "nicht von selbst (Doppelklick auf ihre Zeile geht weiterhin).\n"
                                     "Wait & Pounce und Hound haben eigene Regeln.")
        f.addRow("QSO aufgeben:", self.rpt_versuche)
        self.stop_besetzt = QCheckBox("Gerufene Station funkt mit jemand anderem: Senden sofort einstellen")
        self.stop_besetzt.setChecked(bool(m.get("StopBesetzt", True)))
        self.stop_besetzt.setToolTip("Du rufst eine Station mit Tx1, und sie schickt einer anderen Station Locator, Rapport\n"
                                     "oder RRR: Die laufende Aussendung wird sofort abgebrochen und Tx geht aus.\n"
                                     "Beendet sie gerade ein QSO (RR73 oder 73), wird weitergerufen – gleich ist sie frei.\n"
                                     "Mit Wait & Pounce wird sie dann von selbst wieder angerufen. Hound: nicht betroffen.")
        f.addRow("", self.stop_besetzt)
        self.cqdx = QCheckBox("CQ DX aus dem eigenen Kontinent nicht anrufen (z. B. ein Franzose ruft CQ DX: "
                              "Stationen aus Europa antworten nicht)")
        self.cqdx.setChecked(bool(m.get("CqDxSperre", True)))
        self.cqdx.setToolTip("„CQ DX“ heißt: nur Stationen von anderen Kontinenten sollen antworten.\n"
                             "Eingeschaltet: Ruft eine Station aus deinem Kontinent CQ DX, übernimmt ein Doppelklick\n"
                             "sie nicht (Hinweis in der Statusleiste), und Wait & Pounce ruft sie nicht an.\n"
                             "Ruft eine Station von einem anderen Kontinent CQ DX, darfst du antworten.")
        f.addRow("", self.cqdx)
        self.smeter = QComboBox()
        for code, text in (("unten", "unten angedockt (unter „Automatik“)"), ("fenster", "schwebendes Fenster"),
                           ("dx", "unter DX Call (statt Datum/Uhrzeit)"), ("aus", "aus")):
            self.smeter.addItem(text, code)
        self.smeter.setCurrentIndex(max(0, self.smeter.findData(m.get("SMeterPlatz", "unten"))))
        self.smeter.setToolTip("S-Meter vom Funkgerät über CAT (z. B. IC-7300). Beim Senden: ALC, Leistung, SWR.")
        f.addRow("S-Meter (Funkgerät):", self.smeter)
        # Funkgerät schonen
        self.sendegrenze = QComboBox()
        for n, t in ((0, "aus"), (30, "30 %"), (40, "40 %"), (50, "50 %"), (60, "60 %"), (70, "70 %")):
            self.sendegrenze.addItem(t, n)
        self.sendegrenze.setCurrentIndex(max(0, self.sendegrenze.findData(int(m.get("SendeGrenze", 50) or 0))))
        self.sendegrenze.setToolTip("Wird in den letzten 10 Minuten mehr als dieser Anteil gesendet, legt das Programm\n"
                                    "beim CQ-Rufen von selbst Pausen ein. Ein laufendes QSO wird immer zu Ende gemacht.")
        f.addRow("Sende-Anteil höchstens:", self.sendegrenze)
        self.alcw = QComboBox()
        for code, t in (("auto", "Pwr automatisch zurücknehmen"), ("hinweis", "nur Hinweis, wenn die ALC zu hoch ist"),
                        ("aus", "aus")):
            self.alcw.addItem(t, code)
        self.alcw.setCurrentIndex(max(0, self.alcw.findData(m.get("ALCWaechter", "auto"))))
        self.alcw.setToolTip("Braucht CAT mit ALC-Anzeige (z. B. IC-7300). Liegt die ALC beim Senden über der grünen\n"
                             "Zone, kommt ein Hinweis – oder der Pwr-Regler wird je Aussendung um 1 dB zurückgenommen.\n"
                             "Hochgedreht wird nie von selbst.")
        f.addRow("ALC-Wächter:", self.alcw)
        self.swrw = QComboBox()
        for grenze, t in ((0.0, "aus"), (2.0, "bei SWR über 2,0"), (2.5, "bei SWR über 2,5 (wie WS)"), (3.0, "bei SWR über 3,0")):
            self.swrw.addItem(t, grenze)
        try:
            jetzt = float(str(m.get("SWRGrenze", 2.5)).replace(",", "."))
        except (TypeError, ValueError):
            jetzt = 2.5
        self.swrw.setCurrentIndex(max(0, self.swrw.findData(jetzt)))
        self.swrw.setToolTip("Braucht CAT mit SWR-Anzeige (z. B. IC-7300). Liegt das SWR beim Senden oder Abstimmen\n"
                             "zweimal hintereinander über der Grenze, wird sofort aufgehört und ein Hinweis gezeigt.\n"
                             "Die erste Sekunde jeder Aussendung zählt nicht (Einschwingen).")
        f.addRow("Senden stoppen:", self.swrw)
        self.sprache = QComboBox()
        self.sprache.addItem("Deutsch", "de")
        self.sprache.addItem("English", "en")
        self.sprache.setCurrentIndex(max(0, self.sprache.findData(m.get("Sprache", "de"))))
        f.addRow("Sprache (Programm startet neu):", self.sprache)
        lay.addWidget(g)
        lay.addStretch(1)
        self.setWidget(innen)

    def zeit_neu(self):
        import dxm_zeit
        z = getattr(self.app, "zeit", None)
        k = dxm_zeit.korrektur
        txt = z.text if z else ""
        txt += "<br>Korrektur im Programm: <b>%s s</b>" % dxm_zeit.zahl(k) if abs(k) >= 0.005 else "<br>Korrektur im Programm: keine"
        self.zeit_text.setText(txt)

    def _zeit_pruefen(self):
        self.app.E.m["ZeitServer"] = self.zeit_server.currentText().strip()
        self.zeit_text.setText("Frage %s …" % self.app.E.m["ZeitServer"])
        self.app.zeit.pruefen()

    def _windows_stellen(self):
        import os
        import dxm_zeit
        from PyQt5.QtWidgets import QMessageBox
        z = self.app.zeit
        if os.name != "nt":
            QMessageBox.information(self, "Uhrzeit", "Das geht nur unter Windows.")
            return
        if z.letzte_abw is None or time.time() - z.letzte_zeit > 600:
            QMessageBox.information(self, "Uhrzeit", "Bitte zuerst „Jetzt prüfen“ drücken.")
            return
        abw = z.letzte_abw
        if QMessageBox.question(self, "Windows-Uhr stellen",
                                "Die Windows-Uhr um %s Sekunden verstellen?\n\nWindows fragt gleich nach dem Administratorrecht."
                                % dxm_zeit.zahl(abw)) != QMessageBox.Yes:
            return
        if dxm_zeit.windows_uhr_stellen(abw):
            z.zuruecksetzen()                          # Windows-Uhr stimmt jetzt – keine doppelte Korrektur
            QTimer.singleShot(5000, z.pruefen)         # danach noch einmal prüfen
            self.zeit_text.setText("Windows-Uhr wird gestellt … in ein paar Sekunden wird neu geprüft.")
        else:
            QMessageBox.warning(self, "Uhrzeit", "Die Windows-Uhr wurde nicht gestellt (abgelehnt oder nicht möglich).")

    def _dxe_datei_waehlen(self):
        pfad, _ = QFileDialog.getOpenFileName(self, "Ton für DX-Expedition", os.path.join(HIER, "sounds"),
                                              "Töne (*.mp3 *.wav);;Alle Dateien (*)")
        if pfad:
            i = self.dxe_datei.findData(pfad)
            if i < 0:
                self.dxe_datei.addItem(os.path.basename(pfad), pfad)
                i = self.dxe_datei.count() - 1
            self.dxe_datei.setCurrentIndex(i)

    def _piper_ordner(self):
        from PyQt5.QtWidgets import QFileDialog, QMessageBox
        import dxm_sprache
        d = QFileDialog.getExistingDirectory(self, "Ordner mit piper.exe wählen", dxm_sprache.piper_ordner() or "")
        if not d:
            return
        if not os.path.isfile(os.path.join(d, "piper.exe")):
            QMessageBox.warning(self, "Piper", "In diesem Ordner ist keine piper.exe.")
            return
        self.app.E.m["PiperOrdner"] = d
        dxm_sprache.PIPER_ORDNER[:] = [d]
        aktuell = self.spr_stimme.currentData()
        while self.spr_stimme.count() > 1 and str(self.spr_stimme.itemData(1)).startswith("piper:"):
            self.spr_stimme.removeItem(1)
        for i, (name, pfad) in enumerate(dxm_sprache.piper_stimmen(), 1):
            self.spr_stimme.insertItem(i, name, "piper:" + pfad)
        self.spr_stimme.setCurrentIndex(max(0, self.spr_stimme.findData(aktuell)))

    def _alphabet(self):
        import dxm_sprache
        sp = getattr(self.app, "sprecher", None)
        if sp is None:
            return
        sp.einstellen(self.spr_stimme.currentData() or dxm_sprache.piper_vorgabe() or None,
                      self.spr_tempo.value(), self.spr_laut.value())
        sp.sagen(dxm_sprache.alphabet_text())

    def _probe(self):
        import dxm_sprache
        sp = getattr(self.app, "sprecher", None)
        if sp is None:
            return
        sp.einstellen(self.spr_stimme.currentData() or dxm_sprache.piper_vorgabe() or None,
                      self.spr_tempo.value(), self.spr_laut.value())
        rz = dxm_sprache.rufzeichen_sprechen("JA1XYZ", self.spr_art.currentData())
        text = "Gesuchtes Land. Japan. " + rz if self.spr_land.isChecked() else "Gesuchtes Land. " + rz
        if self.spr_snr.isChecked():
            text += ". Signal minus 12"
        if self.spr_km.isChecked():
            text += ". 9240 Kilometer"
        sp.sagen(text)

    def uebernehmen(self):
        m = self.app.E.m
        m["TonDXE"], m["TonDXEDatei"] = self.dxe_ton.isChecked(), self.dxe_datei.currentData() or ""
        m["Spr_TonDXE"], m["DXEFarbe"] = self.dxe_spr.isChecked(), self.dxe_farbe.isChecked()
        m["DXEPuls"] = self.dxe_puls.isChecked()
        m["SprAn"] = self.spr_an.isChecked()
        for k, cb in self.spr_was.items():
            m["Spr_" + k] = cb.isChecked()
        m["SprLand"], m["SprSNR"], m["SprKm"] = self.spr_land.isChecked(), self.spr_snr.isChecked(), self.spr_km.isChecked()
        m["SprBuchstabieren"] = self.spr_art.currentData()
        m["SprStimme"] = self.spr_stimme.currentData()
        m["SprTempo"], m["SprLaut"] = self.spr_tempo.value(), self.spr_laut.value()
        if getattr(self.app, "sprecher", None):
            self.app.sprache_einstellen()
        m["StationenSNR"] = self.snr.currentData()
        m["DistMin"], m["DistMax"] = self.dmin.value(), self.dmax.value()
        m["Kontinent"] = self.kont.currentData()
        m["StationenCQ"], m["StationenBand"] = self.cq.isChecked(), self.band.isChecked()
        m["GearbeiteteAus"] = self.gearb_aus.isChecked()
        m["Ignorieren"] = liste(self.ign.text())
        for k, cb in self.toene.items():
            m[k] = cb.isChecked()
        m["TonNurCQ"] = self.nur_cq.isChecked()
        m["FalseDecodes"] = self.falsch.isChecked()
        m["LandNebenCall"] = self.landneben.isChecked()
        m["FahneSpalte"] = self.fahnespalte.isChecked()
        m["SpaltenLinien"] = self.spaltenlinien.isChecked()
        m["AnzeigeStil"] = self.anzeige.currentData()
        m["KarteStil"] = self.stil.currentData()
        m["KarteGrau"], m["KarteZeiten"], m["KarteNamen"] = self.grau.isChecked(), self.zeiten.isChecked(), self.namen.isChecked()
        m["KarteAlter"] = self.alter.currentData()
        neu_sprache = self.sprache.currentData()
        if neu_sprache != m.get("Sprache", "de") and hasattr(self.app, "sprache"):
            # nach dem Schließen der Einstellungen umstellen und neu starten
            from PyQt5.QtCore import QTimer
            QTimer.singleShot(300, lambda c=neu_sprache: self.app.sprache(c))
        m["ArchivAn"] = self.archiv.isChecked()
        m["Log73"] = self.log73.isChecked()
        m["RapportVersuche"] = self.rpt_versuche.currentData()
        m["StopBesetzt"] = self.stop_besetzt.isChecked()
        m["CqDxSperre"] = self.cqdx.isChecked()
        m["RxNurMich"] = self.rxnurmich.isChecked()
        m["SofortAntworten"] = self.sofort.isChecked()
        m["AnruferMinuten"] = self.anrufer_min.value()
        m["PSKMinuten"] = self.psk_min.currentData()
        m["PSKMinutenV2"] = True
        m["PSKHoerer"] = self.psk_hoerer.isChecked()
        m["Antenne"] = self.psk_ant.text().strip()
        m["PSKRig"] = self.psk_rig.text().strip()
        try:
            self.app.empfang_einstellen()          # PSK Reporter bekommt die neuen Angaben sofort
        except Exception:
            pass
        m["LocatorPruefen"] = self.loc_pruefen.isChecked()
        m["SendeGrenze"] = self.sendegrenze.currentData()
        m["ALCWaechter"] = self.alcw.currentData()
        m["SWRGrenze"] = self.swrw.currentData()
        if getattr(self.app, "cbAutoALC", None) is not None:
            self.app.cbAutoALC.blockSignals(True)
            self.app.cbAutoALC.setChecked(m["ALCWaechter"] == "auto")
            self.app.cbAutoALC.blockSignals(False)
        m["SMeterPlatz"] = self.smeter.currentData()
        if m["SMeterPlatz"] != "aus":
            m["SMeterSichtbar"] = True
            if hasattr(self.app, "smeterAktion"):
                self.app.smeterAktion.setChecked(True)
        if hasattr(self.app, "smeter_zeigen"):
            self.app.smeter_zeigen()
        m["BandWechselLoeschen"] = self.bandweg.isChecked()
        m["ZeilenInfo"] = self.zeileninfo.isChecked()
        m["ZeilenHoverMs"] = self.zeileninfo_ms.currentData()
        m["DoppelklickUebernehmen"] = self.doppel.isChecked()
        import re as _re
        z = self.cq_zusatz.currentText().strip().upper()
        m["CQZusatz"] = z if _re.fullmatch(r"[A-Z]{1,4}|\d{3}", z) else ""
        if getattr(self.app, "genStdMsgs", None):
            self.app.genStdMsgs(schritt=False)
        m["ZeitServer"] = self.zeit_server.currentText().strip()
        m["ZeitAuto"], m["ZeitMinuten"] = self.zeit_auto.isChecked(), self.zeit_min.currentData()
        m["ZeitDT"] = self.zeit_dt.isChecked()
        if getattr(self.app, "zeit", None):
            self.app.zeit.einstellen()
        schema = self.schema.currentData()
        dunkel = schema != "hell"
        if dunkel:
            m["DunkelStil"] = schema
        self.app.extras_anwenden(dunkel)
