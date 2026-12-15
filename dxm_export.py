# -*- coding: utf-8 -*-
"""Log exportieren in mehreren Formaten, damit jedes Logbuchprogramm die QSOs öffnen kann:
ADIF (.adi), ADIF-XML (.adx), Cabrillo (.log), CSV für Excel/LibreOffice (.csv)."""
import csv
import os
import time
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

from PyQt5.QtCore import QDate
from PyQt5.QtWidgets import (QButtonGroup, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                             QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QRadioButton, QVBoxLayout)

import dxm_log

PROGRAMM = "WSJT-X DX Expedition"
from version import VERSION

FORMATE = [
    ("adi", "ADIF (.adi)", "Standard für alle Logbuchprogramme, LoTW, DCL, eQSL, Club Log, QRZ.com"),
    ("adx", "ADIF-XML (.adx)", "die XML-Form von ADIF, z. B. für neuere Programme"),
    ("cabrillo", "Cabrillo (.log)", "für Contest-Logs (Einsendung an den Contest-Veranstalter)"),
    ("csv", "CSV für Excel / LibreOffice (.csv)", "Tabelle mit Semikolon, öffnet direkt in Excel"),
]


# ---------------------------------------------------------------------------
# Log lesen
# ---------------------------------------------------------------------------
def lesen(pfad, ab_byte=0):
    """Datensätze ab einer Byte-Position (0 = alle). Gibt (Liste, Dateigröße) zurück."""
    if not pfad or not os.path.isfile(pfad):
        return [], 0
    with open(pfad, "rb") as f:
        roh = f.read()
    if ab_byte > len(roh):
        ab_byte = 0
    text = roh[ab_byte:].decode("utf-8", errors="replace")
    if ab_byte == 0:
        i = text.lower().find("<eoh>")
        if i >= 0:
            text = text[i + 5:]
    # nur vollständige Datensätze
    ende = text.lower().rfind("<eor>")
    if ende < 0:
        return [], ab_byte
    fertig = text[:ende + 5]
    groesse = ab_byte + len(fertig.encode("utf-8")) if ab_byte else len(roh)
    recs = list(dxm_log.adif_records(fertig))
    try:
        import dxm_lotw                           # LoTW-Bestätigungen ergänzen (nur im Speicher)
        dxm_lotw.ergaenzen(recs)
    except Exception:
        pass
    return recs, groesse


def zeit(rec):
    d, t = rec.get("QSO_DATE", ""), (rec.get("TIME_ON", "") + "000000")[:6]
    try:
        return datetime.strptime(d + t, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Formate
# ---------------------------------------------------------------------------
def adif_text(rec):
    return "".join("<%s:%d>%s " % (k.lower(), len(str(v)), v) for k, v in rec.items() if str(v) != "") + "<eor>"


def kopf_adi(titel="WSJT-X DX Expedition ADIF Export"):
    jetzt = time.strftime("%Y%m%d %H%M%S", time.gmtime())
    return ("%s\n<adif_ver:5>3.1.4 <programid:%d>%s <programversion:%d>%s <created_timestamp:15>%s <eoh>\n"
            % (titel, len(PROGRAMM), PROGRAMM, len(VERSION), VERSION, jetzt))


def schreibe_adi(recs, ziel, titel="WSJT-X DX Expedition ADIF Export"):
    with open(ziel, "w", encoding="utf-8", newline="\n") as f:
        f.write(kopf_adi(titel))
        for r in recs:
            f.write(adif_text(r) + "\n")


def schreibe_adx(recs, ziel):
    with open(ziel, "w", encoding="utf-8", newline="\n") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<ADX>\n  <HEADER>\n')
        f.write("    <ADIF_VER>3.1.4</ADIF_VER>\n    <PROGRAMID>%s</PROGRAMID>\n    <PROGRAMVERSION>%s</PROGRAMVERSION>\n"
                % (PROGRAMM, VERSION))
        f.write("    <CREATED_TIMESTAMP>%s</CREATED_TIMESTAMP>\n  </HEADER>\n  <RECORDS>\n"
                % time.strftime("%Y%m%d %H%M%S", time.gmtime()))
        for r in recs:
            f.write("    <RECORD>\n")
            for k, v in r.items():
                if str(v) != "":
                    f.write("      <%s>%s</%s>\n" % (k.upper(), escape(str(v)), k.upper()))
            f.write("    </RECORD>\n")
        f.write("  </RECORDS>\n</ADX>\n")


def _cab_mode(rec):
    m = (rec.get("MODE") or "").upper()
    if m in ("CW",):
        return "CW"
    if m in ("SSB", "USB", "LSB", "AM", "FM"):
        return "PH" if m != "FM" else "FM"
    if m == "RTTY":
        return "RY"
    return "DG"          # FT8, FT4, MFSK … = digital


def _cab_freq(rec):
    try:
        return "%5d" % int(float(rec.get("FREQ", "0")) * 1000)
    except ValueError:
        return {"160m": " 1800", "80m": " 3500", "40m": " 7000", "20m": "14000", "15m": "21000", "10m": "28000"}.get(
            (rec.get("BAND") or "").lower(), "    0")


def schreibe_cabrillo(recs, ziel, mein_call, mein_grid, contest, name=""):
    with open(ziel, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("START-OF-LOG: 3.0\n")
        f.write("CALLSIGN: %s\n" % mein_call)
        f.write("CONTEST: %s\n" % (contest or "DX"))
        f.write("CATEGORY-OPERATOR: SINGLE-OP\nCATEGORY-ASSISTED: NON-ASSISTED\nCATEGORY-BAND: ALL\n")
        f.write("CATEGORY-MODE: DIGI\nCATEGORY-POWER: LOW\nCATEGORY-TRANSMITTER: ONE\n")
        if mein_grid:
            f.write("GRID-LOCATOR: %s\n" % mein_grid[:6])
        if name:
            f.write("NAME: %s\n" % name)
        f.write("CREATED-BY: %s %s\n" % (PROGRAMM, VERSION))
        import dxm_kontest
        for r in recs:
            z = zeit(r)
            if not z:
                continue
            mein_x = (r.get("MY_GRIDSQUARE") or mein_grid or "")[:4]
            sein_x = (r.get("GRIDSQUARE") or "")[:4] or "-"
            x = dxm_kontest.austausch(r, mein_x)
            if x:
                # Contest-QSO: genau der Austausch – Locator („JN59“) bzw. RST + Nummer/Staat („559 1“)
                f.write("QSO: %s %s %s %s %-13s %-10s %-13s %-10s\n" % (
                    _cab_freq(r), _cab_mode(r), z.strftime("%Y-%m-%d"), z.strftime("%H%M"),
                    (r.get("STATION_CALLSIGN") or mein_call), x[0], r.get("CALL", ""), x[1]))
                continue
            f.write("QSO: %s %s %s %s %-13s %-4s %-6s %-13s %-4s %-6s\n" % (
                _cab_freq(r), _cab_mode(r), z.strftime("%Y-%m-%d"), z.strftime("%H%M"),
                (r.get("STATION_CALLSIGN") or mein_call), r.get("RST_SENT") or "-", mein_x,
                r.get("CALL", ""), r.get("RST_RCVD") or "-", sein_x))
        f.write("END-OF-LOG:\n")


def schreibe_csv(recs, ziel, cty=None):
    spalten = ["Datum", "Zeit (UTC)", "Rufzeichen", "Land", "Locator", "Band", "Frequenz (MHz)", "Mode",
               "RST gesendet", "RST empfangen", "Leistung", "Eigenes Rufzeichen", "Eigener Locator", "Name", "Kommentar"]
    with open(ziel, "w", encoding="utf-8-sig", newline="") as f:       # BOM, damit Excel Umlaute richtig zeigt
        w = csv.writer(f, delimiter=";")
        w.writerow(spalten)
        for r in recs:
            z = zeit(r)
            land = ""
            if cty and r.get("CALL"):
                lk = cty.lookup(r["CALL"])
                land = cty.name(lk["e"], "de") if lk else ""
            fr = r.get("FREQ", "")
            try:
                fr = ("%.6f" % float(fr)).replace(".", ",")
            except ValueError:
                pass
            mode = r.get("MODE", "")
            if r.get("SUBMODE"):
                mode = r["SUBMODE"]
            w.writerow([z.strftime("%d.%m.%Y") if z else r.get("QSO_DATE", ""), z.strftime("%H:%M:%S") if z else "",
                        r.get("CALL", ""), land, r.get("GRIDSQUARE", ""), r.get("BAND", ""), fr, mode,
                        r.get("RST_SENT", ""), r.get("RST_RCVD", ""), r.get("TX_PWR", ""),
                        r.get("STATION_CALLSIGN", ""), r.get("MY_GRIDSQUARE", ""), r.get("NAME", ""),
                        r.get("COMMENT", "")])


def schreiben(fmt, recs, ziel, app=None, contest=""):
    if fmt == "adi":
        schreibe_adi(recs, ziel)
    elif fmt == "adx":
        schreibe_adx(recs, ziel)
    elif fmt == "cabrillo":
        schreibe_cabrillo(recs, ziel, app.my_call if app else "", app.my_grid if app else "", contest)
    elif fmt == "csv":
        schreibe_csv(recs, ziel, app.cty if app else None)


# ---------------------------------------------------------------------------
# Fenster „Log exportieren“
# ---------------------------------------------------------------------------
class ExportDialog(QDialog):
    def __init__(self, app, pfad):
        super().__init__(app)
        self.app, self.pfad = app, pfad
        self.setWindowTitle("Log exportieren")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Log: %s" % (pfad or "nicht gefunden")))
        g = QGroupBox("Format")
        gl = QVBoxLayout(g)
        self.fmt = QButtonGroup(self)
        m = app.E.m.get("ExportFormat", "adi")
        for i, (key, name, info) in enumerate(FORMATE):
            rb = QRadioButton("%s – %s" % (name, info))
            rb.setProperty("fmt", key)
            rb.setChecked(key == m)
            self.fmt.addButton(rb, i)
            gl.addWidget(rb)
        lay.addWidget(g)
        z = QGroupBox("Welche QSOs")
        zl = QFormLayout(z)
        self.bereich = QComboBox()
        self.bereich.addItems(["Alle QSOs", "Heute", "Letzte 7 Tage", "Letzte 30 Tage", "Ab Datum"])
        self.ab = QDateEdit(QDate.currentDate().addDays(-7))
        self.ab.setCalendarPopup(True)
        self.ab.setDisplayFormat("dd.MM.yyyy")
        self.ab.setEnabled(False)
        self.bereich.currentIndexChanged.connect(lambda i: self.ab.setEnabled(i == 4))
        zeile = QHBoxLayout()
        zeile.addWidget(self.bereich)
        zeile.addWidget(self.ab)
        zl.addRow("Zeitraum:", zeile)
        vorschlag = app.E.m.get("CabrilloContest", "")
        try:
            import dxm_kontest                          # Contest-Modus an: dessen Cabrillo-Name vorschlagen
            ka = dxm_kontest.art(app.E.c, getattr(app, "mode", "FT8"))
            if ka in dxm_kontest.CONTEST_ID and not vorschlag:
                vorschlag = dxm_kontest.CONTEST_ID[ka]
        except Exception:
            pass
        self.contest = QLineEdit(vorschlag)
        self.contest.setPlaceholderText("z. B. DARC-WAEDC, WW-DIGI, ARRL-DIGI")
        zl.addRow("Contest (nur Cabrillo):", self.contest)
        lay.addWidget(z)
        self.status = QLabel("")
        lay.addWidget(self.status)
        bb = QDialogButtonBox()
        ok = bb.addButton("Speichern …", QDialogButtonBox.AcceptRole)
        bb.addButton("Schließen", QDialogButtonBox.RejectRole)
        ok.clicked.connect(self._speichern)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _auswahl(self):
        recs, _ = lesen(self.pfad)
        i = self.bereich.currentIndex()
        if i == 0:
            return recs
        jetzt = datetime.now(timezone.utc)
        if i == 1:
            ab = jetzt.replace(hour=0, minute=0, second=0, microsecond=0)
        elif i in (2, 3):
            ab = jetzt - timedelta(days=7 if i == 2 else 30)
        else:
            d = self.ab.date()
            ab = datetime(d.year(), d.month(), d.day(), tzinfo=timezone.utc)
        return [r for r in recs if (zeit(r) or jetzt) >= ab]

    def _speichern(self):
        fmt = self.fmt.checkedButton().property("fmt")
        recs = self._auswahl()
        if not recs:
            self.status.setText("Keine QSOs im gewählten Zeitraum.")
            return
        endung = {"adi": "adi", "adx": "adx", "cabrillo": "log", "csv": "csv"}[fmt]
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        vorschlag = os.path.join(desktop if os.path.isdir(desktop) else os.path.expanduser("~"),
                                 "%s_Log_%s.%s" % (self.app.my_call or "WSJT-X DX Expedition", time.strftime("%Y-%m-%d"), endung))
        ziel, _ = QFileDialog.getSaveFileName(self, "Log speichern", vorschlag, "*.%s" % endung)
        if not ziel:
            return
        try:
            schreiben(fmt, recs, ziel, self.app, self.contest.text().strip())
        except OSError as e:
            QMessageBox.warning(self, "Log exportieren", "Konnte nicht speichern: %s" % e)
            return
        self.app.E.m["ExportFormat"] = fmt
        self.app.E.m["CabrilloContest"] = self.contest.text().strip()
        self.app.E.speichern()
        self.status.setText("%d QSOs gespeichert: %s" % (len(recs), ziel))
