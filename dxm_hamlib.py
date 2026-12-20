# -*- coding: utf-8 -*-
"""„Hamlib aktualisieren“ / „Update rückgängig“ wie in WS 3.2.1 (Configuration.cpp).

Unterschied zum Original: Die WS-Installation (C:\\WS\\…\\bin) wird NIE verändert.
Die neue libhamlib-4.dll kommt in den eigenen Ordner „hamlib“ neben dem Programm,
die vorige wird dort als libhamlib-4_old.dll gesichert. Rückgängig stellt die gesicherte
wieder her – oder löscht die eigene, dann wird wieder die aus WS benutzt."""
import ctypes
import os
import shutil
import struct
import threading
import time
import urllib.request

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QMessageBox

HIER = os.path.dirname(os.path.abspath(__file__))
ORDNER = os.path.join(HIER, "hamlib")
EIGENE = os.path.join(ORDNER, "libhamlib-4.dll")
ALTE = os.path.join(ORDNER, "libhamlib-4_old.dll")
NEUE = os.path.join(ORDNER, "libhamlib-4_new.dll")
# dieselben Adressen wie WS 3.2.1
URL = {64: "https://hamlib.sourceforge.net/snapshots-4.7/dll64/libhamlib-4.dll",
       32: "https://hamlib.sourceforge.net/snapshots-4.7/dll32/libhamlib-4.dll"}
BITS = struct.calcsize("P") * 8          # 64 bei 64-Bit-Python


def version_von(pfad):
    """Versionstext aus der DLL lesen (Variable hamlib_version2, wie WS)."""
    if not pfad or not os.path.isfile(pfad):
        return ""
    try:
        if os.name == "nt":
            try:
                os.add_dll_directory(os.path.dirname(pfad))
            except (AttributeError, OSError):
                pass
            import dxm_cat
            for hilfe in (dxm_cat.hamlib_ws(), dxm_cat.hamlib_mit()):   # libgcc, libusb … aus WS bzw. mitgeliefert
                if hilfe:
                    try:
                        os.add_dll_directory(os.path.dirname(hilfe))
                    except (AttributeError, OSError):
                        pass
        lib = ctypes.CDLL(pfad)
        for name in ("hamlib_version2", "hamlib_version"):
            try:
                v = ctypes.c_char_p.in_dll(lib, name).value
                if v:
                    return v.decode("latin-1").strip()
            except ValueError:
                continue
    except OSError as e:
        return "nicht ladbar (%s)" % e
    return "unbekannt"


class HamlibUpdate(QObject):
    fertig = pyqtSignal(bool, str)
    stand = pyqtSignal(str)

    def __init__(self, dlg, app):
        super().__init__(dlg)
        self.dlg, self.app = dlg, app
        self.fertig.connect(self._fertig)
        self.stand.connect(lambda t: self.dlg.in_use.setText(t))
        d = dlg
        d.rbHamlib64.setChecked(BITS == 64)
        d.rbHamlib32.setChecked(BITS == 32)
        if BITS == 64:
            d.rbHamlib32.setEnabled(False)
            d.rbHamlib32.setToolTip("Python läuft mit 64 Bit, eine 32-Bit-Hamlib kann es nicht laden.")
        d.hamlib_download_button.clicked.connect(self.aktualisieren)
        d.revert_update_button.clicked.connect(self.rueckgaengig)
        d.hamlib_download_button.setToolTip(
            "Neueste libhamlib-4.dll von hamlib.sourceforge.net laden (wie WS).\n"
            "Sie kommt in den Ordner „hamlib“ neben dem Programm – deine WS-Installation bleibt unverändert.")
        d.revert_update_button.setToolTip("Die vorige Hamlib wiederherstellen (oder wieder die aus WS bzw. die mitgelieferte benutzen).")
        self.anzeigen()

    def anzeigen(self):
        import dxm_cat
        pfad = dxm_cat.hamlib_suchen()
        v = version_von(pfad) if pfad else "keine Hamlib gefunden"
        if os.path.normcase(pfad) == os.path.normcase(EIGENE):
            wo = "eigener Ordner „hamlib“"
        elif os.path.normcase(pfad) == os.path.normcase(dxm_cat.hamlib_mit() or "-"):
            wo = "mitgeliefert"
        else:
            wo = "aus WS"
        self.dlg.in_use.setText("%s  (%s)" % (v, wo) if pfad else v)
        self.dlg.in_use.setToolTip(pfad)
        if os.path.isfile(ALTE):
            m = self.app.E.m
            datum = time.strftime("%d.%m.%Y %H:%M", time.localtime(os.path.getmtime(ALTE)))
            self.dlg.backed_up.setText(m.get("HamlibGesichert") or "gesichert am %s" % datum)
        elif os.path.isfile(EIGENE):
            self.dlg.backed_up.setText("die Hamlib aus WS (unverändert)")
        else:
            self.dlg.backed_up.setText("")

    def aktualisieren(self):
        if os.name != "nt":
            QMessageBox.information(self.dlg, "Hamlib", "Hamlib aktualisieren gibt es nur unter Windows.")
            return
        bits = 32 if self.dlg.rbHamlib32.isChecked() else 64
        if QMessageBox.question(self.dlg, "Hamlib aktualisieren",
                                "Die neueste libhamlib-4.dll (%d Bit) von hamlib.sourceforge.net herunterladen?\n\n"
                                "Sie kommt in den Ordner „hamlib“ neben dem Programm. Deine WS-Installation wird nicht "
                                "verändert. Wirksam nach einem Neustart." % bits) != QMessageBox.Yes:
            return
        self.dlg.hamlib_download_button.setEnabled(False)
        self.dlg.revert_update_button.setEnabled(False)
        self.dlg.in_use.setText("Wird heruntergeladen …")
        threading.Thread(target=self._laden, args=(bits,), daemon=True).start()

    def _laden(self, bits):
        try:
            os.makedirs(ORDNER, exist_ok=True)
            req = urllib.request.Request(URL[bits], headers={"User-Agent": "WSJT-X-DX-Expedition"})
            with urllib.request.urlopen(req, timeout=60) as r, open(NEUE, "wb") as f:
                gesamt = int(r.headers.get("Content-Length") or 0)
                n = 0
                while True:
                    b = r.read(65536)
                    if not b:
                        break
                    f.write(b)
                    n += len(b)
                    if gesamt:
                        self.stand.emit("Wird heruntergeladen … %d %%" % (100 * n // gesamt))
            with open(NEUE, "rb") as f:
                if f.read(2) != b"MZ" or os.path.getsize(NEUE) < 500000:
                    raise ValueError("Die heruntergeladene Datei ist keine gültige DLL.")
            self.fertig.emit(True, "")
        except Exception as e:
            try:
                os.remove(NEUE)
            except OSError:
                pass
            self.fertig.emit(False, str(e))

    def _fertig(self, ok, fehler):
        self.dlg.hamlib_download_button.setEnabled(True)
        self.dlg.revert_update_button.setEnabled(True)
        if not ok:
            self.anzeigen()
            QMessageBox.warning(self.dlg, "Hamlib", "Herunterladen hat nicht geklappt:\n\n%s" % fehler)
            return
        import dxm_cat
        alt = dxm_cat.hamlib_suchen()
        self.app.E.m["HamlibGesichert"] = version_von(alt) if alt else ""
        try:
            if os.path.isfile(EIGENE):
                if os.path.isfile(ALTE):
                    os.remove(ALTE)
                os.rename(EIGENE, ALTE)                     # vorige eigene sichern (geladen → umbenennen geht)
            os.rename(NEUE, EIGENE)
        except OSError as e:
            QMessageBox.warning(self.dlg, "Hamlib", "Konnte die neue Datei nicht einsetzen:\n\n%s" % e)
            return
        self.app.E.speichern()
        self.dlg.in_use.setText("Fertig – wirksam nach dem Neustart des Programms.")
        self.dlg.backed_up.setText(self.app.E.m["HamlibGesichert"] or "")
        QMessageBox.information(self.dlg, "Hamlib", "Die neue Hamlib ist geladen.\n\nBitte das Programm neu starten.")

    def rueckgaengig(self):
        try:
            if os.path.isfile(NEUE):
                os.remove(NEUE)
            if os.path.isfile(ALTE):
                if os.path.isfile(EIGENE):
                    os.rename(EIGENE, NEUE)                 # geladene Datei nur umbenennen, löschen geht nicht
                shutil.copy2(ALTE, EIGENE)
                text = "Die gesicherte Hamlib ist wiederhergestellt."
            elif os.path.isfile(EIGENE):
                os.rename(EIGENE, NEUE)                     # eigene weg → wieder die aus WS
                text = "Es wird wieder die Hamlib aus WS bzw. WSJT-X oder die mitgelieferte benutzt."
            else:
                QMessageBox.information(self.dlg, "Hamlib", "Es gibt kein Update, das rückgängig gemacht werden kann.")
                return
        except OSError as e:
            QMessageBox.warning(self.dlg, "Hamlib", "Rückgängig hat nicht geklappt:\n\n%s" % e)
            return
        self.dlg.in_use.setText("Wirksam nach dem Neustart des Programms.")
        QMessageBox.information(self.dlg, "Hamlib", text + "\n\nBitte das Programm neu starten.")
