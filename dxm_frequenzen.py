# -*- coding: utf-8 -*-
"""Arbeitsfrequenzen wie WSJT-X (Einstellungen → Frequenzen → Arbeitsfrequenzen).

Die Liste beginnt mit den Standardfrequenzen aus WSJT-X (freqs.json). Mit der rechten Maustaste in der Liste:
Einfügen, Bearbeiten (auch Doppelklick), Löschen, Laden, Zusammenführen, Speichern unter und Zurücksetzen.
Dateien wie WSJT-X: .qrg (binär) und .qrg.json – Listen lassen sich also zwischen beiden Programmen tauschen.
Gespeichert wird nur eine geänderte Liste (DX-Expedition.json, Schlüssel „Arbeitsfrequenzen“).

Benutzt wird die Liste bei Bandknöpfen, Bandliste, Moduswechsel und Klick auf einen Spot: für Betriebsart und
Band gilt die als „bevorzugt“ markierte Frequenz, sonst die bisherige Standardfrequenz, sonst die erste passende.
Wie in WSJT-X zählen Einträge einer anderen IARU-Region (Einstellungen → Allgemein) und solche außerhalb ihres
Zeitraums nicht. Weitere Frequenzen der Betriebsart auf einem Band stehen zusätzlich in der Bandliste.
"""
import copy
import datetime
import json
import os

HIER = os.path.dirname(os.path.abspath(__file__))

REGIONEN = ["ALL", "R1", "R2", "R3"]
REGION_TEXT = {"ALL": "Alle", "R1": "Region 1", "R2": "Region 2", "R3": "Region 3"}
# Betriebsarten wie WSJT-X (Modes::Mode), dazu FT2
MODI = ["ALL", "FT8", "FT4", "FT2", "MSK144", "Q65", "JT65", "JT9", "JT4", "FST4", "FST4W", "WSPR", "Echo", "FreqCal"]
# Namen in .qrg.json (WSJT-X IARURegions::name, Modes::name)
REGION_JSON = {"ALL": "All", "R1": "Region 1", "R2": "Region 2", "R3": "Region 3"}
QRG_MAGIC = 0xADBCCBDB
QRG_VERSION = 101
QRG_VERSION_100 = 100

_standard = None
_liste = None           # None = Standardliste (nichts geändert)
_region = "ALL"


# ---------- Einträge ----------
def eintrag(f, mode="FT8", region="ALL", pref=False, text="", quelle="", start="", ende=""):
    return {"f": int(f), "mode": mode, "region": region, "pref": bool(pref), "text": text or "",
            "quelle": quelle or "", "start": start or "", "ende": ende or ""}


def standard():
    """Standardliste aus WSJT-X (freqs.json) – jedes Mal eine frische Kopie."""
    global _standard
    if _standard is None:
        try:
            roh = json.load(open(os.path.join(HIER, "freqs.json"), encoding="utf-8"))
        except (OSError, ValueError):
            roh = []
        _standard = [eintrag(f, m, r) for f, m, r in roh]
    return copy.deepcopy(_standard)


def _schluessel(e):
    return (e["f"], e["mode"], e["region"], e["pref"], e["text"], e["quelle"], e["start"], e["ende"])


def ist_standard(liste):
    return sorted(map(_schluessel, liste)) == sorted(map(_schluessel, standard()))


def bereinigen(roh):
    """Gespeicherte Liste prüfen (Einträge mit Unsinn fallen weg)."""
    aus = []
    for x in roh or []:
        try:
            e = eintrag(x["f"], x.get("mode", "FT8"), x.get("region", "ALL"), x.get("pref", False), x.get("text", ""),
                        x.get("quelle", ""), x.get("start", ""), x.get("ende", ""))
        except (KeyError, TypeError, ValueError):
            continue
        if e["f"] > 0 and e["region"] in REGIONEN:
            aus.append(e)
    return aus


def setzen(liste, region="ALL"):
    """Aktive Liste setzen (None oder leer gespeichert = Standard) und eigene IARU-Region."""
    global _liste, _region
    _liste = bereinigen(liste) if liste is not None else None
    _region = region if region in REGIONEN else "ALL"


def aktiv():
    return _liste if _liste is not None else standard()


def geaendert():
    return _liste is not None


# ---------- Zeit ----------
def zeit_lesen(text):
    if not text:
        return None
    t = text.strip().replace("Z", "+00:00")
    try:
        d = datetime.datetime.fromisoformat(t)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(datetime.timezone.utc)


def zeit_text(d):
    return d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if d else ""


def im_zeitraum(e, jetzt=None):
    jetzt = jetzt or datetime.datetime.now(datetime.timezone.utc)
    a, b = zeit_lesen(e["start"]), zeit_lesen(e["ende"])
    return (a is None or a <= jetzt) and (b is None or b >= jetzt)


# ---------- Auswahl ----------
def _band(hz):
    from dxmonitor import band_of
    return band_of(hz)


def kandidaten(mode, band, liste=None, region=None, jetzt=None):
    """Einträge für Betriebsart und Band – Filter wie WSJT-X (Region, Betriebsart, Zeitraum)."""
    region = _region if region is None else region
    aus = []
    for e in (aktiv() if liste is None else liste):
        if region != "ALL" and e["region"] not in ("ALL", region):
            continue
        if not (e["mode"] == mode or (e["mode"] == "ALL" and mode != "FreqCal")):
            continue
        if band is not None and _band(e["f"]) != band:
            continue
        if not im_zeitraum(e, jetzt):
            continue
        aus.append(e)
    return aus


def waehlen(mode, band, vorgabe):
    """Frequenz für Bandknopf/Bandliste/Moduswechsel: bevorzugt, sonst die bisherige Vorgabe, sonst die erste."""
    if _liste is None:
        return vorgabe                          # Standardliste: alles wie bisher
    k = kandidaten(mode, band)
    if not k:
        return vorgabe
    for e in k:
        if e["pref"]:
            return e["f"]
    if vorgabe in [e["f"] for e in k]:
        return vorgabe
    return k[0]["f"]


def weitere(mode, band, gewaehlt):
    """Weitere Frequenzen der Betriebsart auf diesem Band (für die Bandliste), aufsteigend."""
    gesehen = {gewaehlt}
    aus = []
    for e in sorted(kandidaten(mode, band), key=lambda x: x["f"]):
        if e["f"] not in gesehen:
            gesehen.add(e["f"])
            aus.append(e)
    return aus


def passend(mode, hz, band=None):
    """Arbeitsfrequenz, auf der ein Signal bei hz (Hz) mit 200 bis 3000 Hz Tonhöhe liegt (für Spots)."""
    band = band or _band(hz)
    k = [e for e in kandidaten(mode, band) if 200 <= hz - e["f"] <= 3000]
    if not k:
        return None
    k.sort(key=lambda e: (not e["pref"], hz - e["f"]))     # bevorzugte zuerst, sonst die nächstgelegene
    return k[0]["f"]


# ---------- Text ----------
def mhz_text(f):
    """28,074 000 (wie die WSJT-X-Liste: Komma, Leerzeichen vor den letzten drei Stellen)."""
    a, b = ("%.6f" % (f / 1e6)).split(".")
    return "%s,%s %s" % (a, b[:3], b[3:])


def mhz_lesen(text):
    """MHz-Eingabe (Komma oder Punkt, Leerzeichen erlaubt) → Hz oder None."""
    t = (text or "").strip().replace(" ", "").replace("\u00a0", "").upper().replace("MHZ", "")
    if t.count(",") == 1 and "." not in t:
        t = t.replace(",", ".")
    elif t.count(".") > 1 or ("," in t and "." in t):
        return None
    try:
        mhz = float(t)
    except ValueError:
        return None
    hz = int(round(mhz * 1e6))
    return hz if hz > 0 else None


# ---------- Dateien (.qrg, .qrg.json wie WSJT-X) ----------
class DateiFehler(Exception):
    pass


def lesen(pfad):
    if pfad.lower().endswith(".json"):
        return _json_lesen(pfad)
    return _qrg_lesen(pfad)


def _region_lesen(text):
    t = str(text or "").strip().upper().replace(" ", "")
    return {"ALL": "ALL", "ALLE": "ALL", "REGION1": "R1", "REGION2": "R2", "REGION3": "R3"}.get(t, t)


def _mode_lesen(text):
    t = str(text or "").strip()
    return "ALL" if t.upper() == "ALL" else t


def _json_lesen(pfad):
    try:
        d = json.load(open(pfad, encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise DateiFehler("Datei lässt sich nicht lesen: %s" % e)
    werte = d.get("frequencies") if isinstance(d, dict) else None
    if not werte:
        raise DateiFehler("In der Datei stehen keine Frequenzen")
    aus = []
    for x in werte:
        try:
            f = mhz_lesen(str(x.get("frequency", "")))
            mode, region = _mode_lesen(x.get("mode")), _region_lesen(x.get("region"))
            if not f or mode not in MODI or region not in REGIONEN:
                continue
            a, b = zeit_lesen(x.get("start_time") or ""), zeit_lesen(x.get("end_time") or "")
            if a and b and a >= b:
                continue
            aus.append(eintrag(f, mode, region, bool(x.get("preferred")), x.get("description") or "",
                               x.get("source") or "", zeit_text(a), zeit_text(b)))
        except (AttributeError, TypeError, ValueError):
            continue
    return aus


def _utc(q):
    if not q.isValid():
        return None
    return q.toUTC().toPyDateTime().replace(tzinfo=datetime.timezone.utc)


def _qrg_lesen(pfad):
    from PyQt5.QtCore import QDataStream, QDateTime, QFile, QIODevice
    q = QFile(pfad)
    if not q.open(QIODevice.ReadOnly):
        raise DateiFehler("Datei lässt sich nicht öffnen: %s" % q.errorString())
    try:
        ds = QDataStream(q)
        if ds.readUInt32() != QRG_MAGIC:
            raise DateiFehler("Keine Frequenzdatei (falsche Kennung)")
        version = ds.readUInt32()
        if version > QRG_VERSION:
            raise DateiFehler("Die Frequenzdatei ist zu neu (Version %d)" % version)
        aus = []
        for _ in range(ds.readUInt32()):
            f = ds.readUInt64()
            mode = bytes(ds.readBytes() or b"").rstrip(b"\0").decode("latin-1")
            region = bytes(ds.readBytes() or b"").rstrip(b"\0").decode("latin-1")
            pref, text, quelle, a, b = False, "", "", None, None
            s, e = QDateTime(), QDateTime()
            if version != QRG_VERSION_100:
                ds >> s
                ds >> e
                text, quelle, pref = ds.readQString(), ds.readQString(), ds.readBool()
            if ds.status() != QDataStream.Ok:
                raise DateiFehler("Die Frequenzdatei ist beschädigt")
            try:
                a, b = _utc(s), _utc(e)
            except (ValueError, OverflowError):
                raise DateiFehler("Die Frequenzdatei ist beschädigt")
            if f > 0 and mode in MODI and region in REGIONEN and not (a and b and a >= b):
                aus.append(eintrag(f, mode, region, pref, text, quelle, zeit_text(a), zeit_text(b)))
        if ds.status() != QDataStream.Ok or not ds.atEnd():
            raise DateiFehler("Die Frequenzdatei ist beschädigt")
        return aus
    finally:
        q.close()


def schreiben(pfad, liste, programm=""):
    if pfad.lower().endswith(".json"):
        frq = [{"frequency": "%.6f" % (e["f"] / 1e6), "mode": "All" if e["mode"] == "ALL" else e["mode"],
                "region": REGION_JSON.get(e["region"], e["region"]),
                "description": e["text"], "source": e["quelle"], "start_time": e["start"], "end_time": e["ende"],
                "preferred": e["pref"]} for e in liste]
        d = {"wsjtx_file": "qrg", "wsjtx_version": programm,
             "generated_at": zeit_text(datetime.datetime.now(datetime.timezone.utc)),
             "wsjtx_filetype": "0x%X" % QRG_MAGIC, "qrg_version": "0x%X" % QRG_VERSION,
             "frequency_count": len(frq), "frequencies": frq}
        try:
            with open(pfad, "w", encoding="utf-8") as h:
                json.dump(d, h, ensure_ascii=False, indent=4)
        except OSError as e:
            raise DateiFehler("Datei lässt sich nicht schreiben: %s" % e)
        return
    from PyQt5.QtCore import QDataStream, QDateTime, QFile, QIODevice, Qt
    q = QFile(pfad)
    if not q.open(QIODevice.WriteOnly | QIODevice.Truncate):
        raise DateiFehler("Datei lässt sich nicht schreiben: %s" % q.errorString())
    try:
        ds = QDataStream(q)
        ds.writeUInt32(QRG_MAGIC)
        ds.writeUInt32(QRG_VERSION)
        ds.writeUInt32(len(liste))
        for e in liste:
            ds.writeUInt64(e["f"])
            ds.writeBytes(e["mode"].encode("latin-1") + b"\0")
            ds.writeBytes(e["region"].encode("latin-1") + b"\0")
            for t in (e["start"], e["ende"]):
                d = zeit_lesen(t)
                ds << (QDateTime.fromSecsSinceEpoch(int(d.timestamp()), Qt.UTC) if d else QDateTime())
            ds.writeQString(e["text"])
            ds.writeQString(e["quelle"])
            ds.writeBool(e["pref"])
        if ds.status() != QDataStream.Ok:
            raise DateiFehler("Datei lässt sich nicht schreiben")
    finally:
        q.close()


# ---------- Oberfläche (Einstellungen → Frequenzen) ----------
from PyQt5.QtCore import QDateTime, QObject, Qt, QTime                                   # noqa: E402
from PyQt5.QtGui import QStandardItem, QStandardItemModel                                # noqa: E402
from PyQt5.QtWidgets import (QAction, QCheckBox, QComboBox, QDateTimeEdit, QDialog,      # noqa: E402
                             QDialogButtonBox, QFileDialog, QFormLayout, QHeaderView, QLineEdit,
                             QMessageBox, QVBoxLayout)

SORT = Qt.UserRole + 1
SPALTEN = ["IARU-Region", "Mode", "Frequenz (MHz)", "Bevorzugt", "Beschreibung", "Beginn (UTC)", "Ende (UTC)"]


def _t(text):
    try:
        import dxm_i18n
        return dxm_i18n.tr(text)
    except Exception:
        return text


def _anzeige_zeit(text):
    d = zeit_lesen(text)
    return d.strftime("%d.%m.%Y %H:%M") if d else ""


class FrequenzDialog(QDialog):
    """Frequenz einfügen oder bearbeiten (wie WSJT-X „Add Frequency“)."""

    def __init__(self, parent, e=None, titel="Frequenz einfügen"):
        super().__init__(parent)
        self.setWindowTitle(titel)
        e = e or eintrag(0, "FT8", "ALL")
        self.region = QComboBox()
        self.region.addItems([REGION_TEXT[r] for r in REGIONEN])
        self.region.setCurrentIndex(REGIONEN.index(e["region"]) if e["region"] in REGIONEN else 0)
        self.mode = QComboBox()
        self.mode.addItems(MODI)
        self.mode.setCurrentText(e["mode"] if e["mode"] in MODI else "FT8")
        self.frequenz = QLineEdit(mhz_text(e["f"]).replace(" ", "") if e["f"] else "")
        self.frequenz.setPlaceholderText("z. B. 28,091")
        self.frequenz.setToolTip("Frequenz in MHz, wie sie am Funkgerät steht (Dial-Frequenz), z. B. 28,091 oder 28.091")
        self.pref = QCheckBox()
        self.pref.setChecked(e["pref"])
        self.pref.setToolTip("Diese Frequenz bei Bandknopf und Bandliste für diese Betriebsart nehmen")
        self.text = QLineEdit(e["text"])
        self.zeitraum = QCheckBox()
        jetzt = QDateTime.currentDateTimeUtc()
        anfang = QDateTime(jetzt.date(), QTime(0, 0), Qt.UTC)
        self.start = QDateTimeEdit()
        self.ende = QDateTimeEdit()
        for w, wert, vorgabe in ((self.start, e["start"], anfang), (self.ende, e["ende"], anfang.addDays(2))):
            w.setTimeSpec(Qt.UTC)
            w.setDisplayFormat("dd.MM.yyyy HH:mm 'UTC'")
            w.setCalendarPopup(True)
            d = zeit_lesen(wert)
            w.setDateTime(QDateTime.fromSecsSinceEpoch(int(d.timestamp()), Qt.UTC) if d else vorgabe)
        self.zeitraum.setChecked(bool(e["start"] or e["ende"]))
        self.quelle = QLineEdit(e["quelle"])
        form = QFormLayout()
        form.addRow("IARU-&Region:", self.region)
        form.addRow("&Mode:", self.mode)
        form.addRow("&Frequenz (MHz):", self.frequenz)
        form.addRow("&Bevorzugt für Band/Mode:", self.pref)
        form.addRow("Be&schreibung:", self.text)
        form.addRow("&Zeitraum benutzen:", self.zeitraum)
        form.addRow("B&eginn:", self.start)
        form.addRow("&Ende:", self.ende)
        form.addRow("&Quelle:", self.quelle)
        self.knoepfe = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.knoepfe.accepted.connect(self.accept)
        self.knoepfe.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.knoepfe)
        for sig in (self.frequenz.textChanged, self.zeitraum.toggled, self.start.dateTimeChanged, self.ende.dateTimeChanged):
            sig.connect(self._pruefen)
        self._pruefen()

    def _pruefen(self, *_):
        an = self.zeitraum.isChecked()
        self.start.setEnabled(an)
        self.ende.setEnabled(an)
        ok = mhz_lesen(self.frequenz.text()) is not None
        if an and self.start.dateTime() >= self.ende.dateTime():
            ok = False
        self.knoepfe.button(QDialogButtonBox.Ok).setEnabled(ok)

    def wert(self):
        start = ende = ""
        if self.zeitraum.isChecked():
            start = zeit_text(_utc(self.start.dateTime()))
            ende = zeit_text(_utc(self.ende.dateTime()))
        return eintrag(mhz_lesen(self.frequenz.text()), self.mode.currentText(), REGIONEN[self.region.currentIndex()],
                       self.pref.isChecked(), self.text.text().strip(), self.quelle.text().strip(), start, ende)


class FrequenzTabelle(QObject):
    """Die Tabelle „Arbeitsfrequenzen“ im Einstellungsdialog mit Rechtsklick-Menü wie WSJT-X."""

    def __init__(self, tv, liste, ordner="", programm=""):
        super().__init__(tv)
        self.tv = tv
        self.ordner = ordner or os.path.expanduser("~")
        self.programm = programm
        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels([_t(s) for s in SPALTEN])
        self.model.setSortRole(SORT)
        self._sperre = False
        self.model.itemChanged.connect(self._geaendert)
        tv.setModel(self.model)
        tv.setSortingEnabled(True)
        tv.setEditTriggers(tv.NoEditTriggers)
        tv.setContextMenuPolicy(Qt.ActionsContextMenu)
        tv.setToolTip("Rechte Maustaste: Frequenzen einfügen, bearbeiten, löschen, laden, speichern oder zurücksetzen.\n"
                      "Doppelklick: Eintrag bearbeiten. „Bevorzugt“: diese Frequenz bei Bandknopf und Bandliste nehmen.")
        tv.doubleClicked.connect(lambda i: self.bearbeiten(i.row()))
        self.aktionen = {}
        for name, text, fn, taste in (("einfuegen", "Einfügen …", self.einfuegen, "Ins"),
                                      ("bearbeiten", "Bearbeiten …", lambda: self.bearbeiten(), ""),
                                      ("loeschen", "Löschen", self.loeschen, "Del"),
                                      ("laden", "Laden …", self.laden, ""),
                                      ("zusammen", "Zusammenführen …", self.zusammenfuehren, ""),
                                      ("speichern", "Speichern unter …", self.speichern, ""),
                                      ("zurueck", "Zurücksetzen", self.zuruecksetzen, "")):
            a = QAction(text, tv)
            if taste:
                a.setShortcut(taste)
                a.setShortcutContext(Qt.WidgetShortcut)
            a.triggered.connect(lambda _=False, fn=fn: fn())
            tv.addAction(a)
            self.aktionen[name] = a
        self.fuellen(liste)

    # ----- Inhalt -----
    def _zeile(self, e):
        try:
            band = _band(e["f"])
        except Exception:
            band = "OOB"
        zellen = [(_t(REGION_TEXT.get(e["region"], e["region"])), REGIONEN.index(e["region"]) if e["region"] in REGIONEN else 9),
                  (e["mode"], e["mode"]),
                  ("%s (%s)" % (mhz_text(e["f"]), band), e["f"]),
                  ("", 1 if e["pref"] else 0),
                  (e["text"], e["text"].lower()),
                  (_anzeige_zeit(e["start"]), e["start"]),
                  (_anzeige_zeit(e["ende"]), e["ende"])]
        zeile = []
        for i, (text, sort) in enumerate(zellen):
            it = QStandardItem(text)
            it.setData(sort, SORT)
            it.setTextAlignment(Qt.AlignCenter)
            it.setEditable(False)
            zeile.append(it)
        zeile[3].setCheckable(True)
        zeile[3].setCheckState(Qt.Checked if e["pref"] else Qt.Unchecked)
        zeile[0].setData(dict(e), Qt.UserRole)
        if e["quelle"]:
            for it in zeile:
                it.setToolTip(_t("Quelle: %s" % e["quelle"]))
        return zeile

    def fuellen(self, liste):
        self._sperre = True
        self.model.removeRows(0, self.model.rowCount())
        for e in liste:
            self.model.appendRow(self._zeile(e))
        self._sperre = False
        self.tv.sortByColumn(2, Qt.AscendingOrder)
        h = self.tv.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setStretchLastSection(True)

    def liste(self):
        return [dict(self.model.item(r, 0).data(Qt.UserRole)) for r in range(self.model.rowCount())]

    def _setzen(self, r, e):
        self._sperre = True
        for c, it in enumerate(self._zeile(e)):
            self.model.setItem(r, c, it)
        self._sperre = False

    def _nur_einer_bevorzugt(self, r_neu, e_neu):
        """Wie WSJT-X: nur eine bevorzugte Frequenz je Band, Betriebsart und Region."""
        if not e_neu["pref"]:
            return
        b = _band(e_neu["f"])
        if b == "OOB":
            return
        for r in range(self.model.rowCount()):
            e = self.model.item(r, 0).data(Qt.UserRole)
            if r != r_neu and e["pref"] and e["mode"] == e_neu["mode"] and e["region"] == e_neu["region"] and _band(e["f"]) == b:
                e = dict(e, pref=False)
                self._setzen(r, e)

    def _geaendert(self, it):
        if self._sperre or it.column() != 3:
            return
        r = it.row()
        e = dict(self.model.item(r, 0).data(Qt.UserRole), pref=it.checkState() == Qt.Checked)
        self._setzen(r, e)
        self._nur_einer_bevorzugt(r, e)

    def _gewaehlt(self):
        return sorted({i.row() for i in self.tv.selectionModel().selectedRows()}) if self.tv.selectionModel() else []

    def _finden(self, e):
        for r in range(self.model.rowCount()):
            if self.model.item(r, 0).data(Qt.UserRole) == e:
                return r
        return -1

    def _zeigen(self, e):
        r = self._finden(e)
        if r >= 0:
            self.tv.selectRow(r)
            self.tv.scrollTo(self.model.index(r, 0))

    # ----- Aktionen -----
    def einfuegen(self):
        vorlage = None
        g = self._gewaehlt()
        if g:
            vorlage = dict(self.model.item(g[0], 0).data(Qt.UserRole), pref=False, text="", quelle="", start="", ende="")
        dlg = FrequenzDialog(self.tv.window(), vorlage, "Frequenz einfügen")
        if dlg.exec_() != QDialog.Accepted:
            return
        e = dlg.wert()
        if self._finden(e) >= 0:
            self._zeigen(e)
            return
        self.model.appendRow(self._zeile(e))
        self._nur_einer_bevorzugt(self.model.rowCount() - 1, e)
        self.tv.sortByColumn(self.tv.horizontalHeader().sortIndicatorSection(), self.tv.horizontalHeader().sortIndicatorOrder())
        self._zeigen(e)

    def bearbeiten(self, r=None):
        if r is None:
            g = self._gewaehlt()
            if not g:
                return
            r = g[0]
        alt = self.model.item(r, 0).data(Qt.UserRole)
        dlg = FrequenzDialog(self.tv.window(), alt, "Frequenz bearbeiten")
        if dlg.exec_() != QDialog.Accepted:
            return
        e = dlg.wert()
        self._setzen(r, e)
        self._nur_einer_bevorzugt(r, e)
        self.tv.sortByColumn(self.tv.horizontalHeader().sortIndicatorSection(), self.tv.horizontalHeader().sortIndicatorOrder())
        self._zeigen(e)

    def loeschen(self):
        for r in reversed(self._gewaehlt()):
            self.model.removeRow(r)

    def _datei_waehlen(self, titel, speichern=False):
        filter_ = "Frequenzdateien (*.qrg *.qrg.json);;Alle Dateien (*.*)"
        if speichern:
            pfad, _ = QFileDialog.getSaveFileName(self.tv.window(), titel, os.path.join(self.ordner, "Arbeitsfrequenzen.qrg"), filter_)
        else:
            pfad, _ = QFileDialog.getOpenFileName(self.tv.window(), titel, self.ordner, filter_)
        if pfad:
            self.ordner = os.path.dirname(pfad)
        return pfad

    def _lesen(self, pfad):
        try:
            liste = lesen(pfad)
        except DateiFehler as e:
            QMessageBox.warning(self.tv.window(), "Keine gültige Frequenzdatei", str(e))
            return None
        if not liste:
            QMessageBox.warning(self.tv.window(), "Keine gültige Frequenzdatei", "In der Datei stehen keine brauchbaren Frequenzen.")
            return None
        return liste

    def laden(self):
        pfad = self._datei_waehlen("Arbeitsfrequenzen laden")
        if not pfad:
            return
        liste = self._lesen(pfad)
        if liste is None:
            return
        if self.model.rowCount() and QMessageBox.question(
                self.tv.window(), "Arbeitsfrequenzen ersetzen",
                "Die bisherige Liste verwerfen und durch die %d Frequenzen aus der Datei ersetzen?" % len(liste)) != QMessageBox.Yes:
            return
        self.fuellen(liste)

    def zusammenfuehren(self):
        pfad = self._datei_waehlen("Arbeitsfrequenzen zusammenführen")
        if not pfad:
            return
        liste = self._lesen(pfad)
        if liste is None:
            return
        da = {_schluessel(e) for e in self.liste()}
        neu = [e for e in liste if _schluessel(e) not in da]
        for e in neu:
            self.model.appendRow(self._zeile(e))
        self.tv.sortByColumn(self.tv.horizontalHeader().sortIndicatorSection(), self.tv.horizontalHeader().sortIndicatorOrder())
        QMessageBox.information(self.tv.window(), "Arbeitsfrequenzen zusammenführen",
                                "%d Frequenzen übernommen, %d standen schon in der Liste." % (len(neu), len(liste) - len(neu)))

    def speichern(self):
        pfad = self._datei_waehlen("Arbeitsfrequenzen speichern", True)
        if not pfad:
            return
        liste = self.liste()
        g = self._gewaehlt()
        if len(g) > 1 and QMessageBox.question(
                self.tv.window(), "Nur markierte speichern",
                "Nur die %d markierten Frequenzen speichern? „Nein“ speichert alle." % len(g)) == QMessageBox.Yes:
            liste = [liste[r] for r in g]
        try:
            schreiben(pfad, liste, self.programm)
        except DateiFehler as e:
            QMessageBox.warning(self.tv.window(), "Arbeitsfrequenzen speichern", str(e))

    def zuruecksetzen(self):
        if QMessageBox.question(self.tv.window(), "Arbeitsfrequenzen zurücksetzen",
                                "Die bisherige Liste verwerfen und die Standardfrequenzen (wie WSJT-X) wiederherstellen?") == QMessageBox.Yes:
            self.fuellen(standard())
