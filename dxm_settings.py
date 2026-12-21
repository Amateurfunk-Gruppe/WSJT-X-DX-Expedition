# -*- coding: utf-8 -*-
"""Einstellungen: Original Configuration.ui aus WSJT-X, Werte aus WS.ini (bzw. eigener Kopie davon)."""
import json
import os

from PyQt5 import uic
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QStandardItem, QStandardItemModel, QBrush
from PyQt5.QtWidgets import (QWidget, QAbstractButton, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QGroupBox, QLabel,
                             QLineEdit, QListView, QPushButton, QRadioButton, QSpinBox, QTableView, QHeaderView, QFileDialog)

HIER = os.path.dirname(os.path.abspath(__file__))

ENUMS = {
    "PTTMethod": {"PTT_method_VOX": "PTT_VOX_radio_button", "PTT_method_CAT": "PTT_CAT_radio_button", "PTT_method_DTR": "PTT_DTR_radio_button", "PTT_method_RTS": "PTT_RTS_radio_button"},
    "CATDataBits": {"default_data_bits": "CAT_default_bit_radio_button", "seven_data_bits": "CAT_7_bit_radio_button", "eight_data_bits": "CAT_8_bit_radio_button"},
    "CATStopBits": {"default_stop_bits": "CAT_default_stop_bit_radio_button", "one_stop_bit": "CAT_one_stop_bit_radio_button", "two_stop_bits": "CAT_two_stop_bit_radio_button"},
    "CATHandshake": {"handshake_default": "CAT_handshake_default_radio_button", "handshake_none": "CAT_handshake_none_radio_button",
                     "handshake_XonXoff": "CAT_handshake_xon_radio_button", "handshake_hardware": "CAT_handshake_hardware_radio_button"},
    "DataMode": {"data_mode_none": "mode_none_radio_button", "data_mode_USB": "mode_USB_radio_button", "data_mode_data": "mode_data_radio_button"},
    "SplitMode": {"split_mode_none": "split_none_radio_button", "split_mode_rig": "split_rig_radio_button", "split_mode_emulate": "split_emulate_radio_button"},
    "TXAudioSource": {"TX_audio_source_front": "TX_source_mic_radio_button", "TX_audio_source_rear": "TX_source_data_radio_button"},
}
IDX = {"type_2_msg_gen_combo_box": ["type_2_msg_1_full", "type_2_msg_3_full", "type_2_msg_5_only"], "region_combo_box": ["ALL", "R1", "R2", "R3"]}
EXTRA = {"sound_input_combo_box": "SoundInName", "sound_output_combo_box": "SoundOutName", "sound_input_channel_combo_box": "AudioInputChannel",
         "sound_output_channel_combo_box": "AudioOutputChannel", "rig_combo_box": "Rig", "CAT_port_combo_box": "CATSerialPort",
         "CAT_serial_baud_combo_box": "CATSerialRate", "PTT_port_combo_box": "PTTport", "CAT_poll_interval_spin_box": "Polling"}
CHAN = ["Mono", "Left", "Right", "Both"]
RIGS = ["None", "DX Lab Suite Commander", "Ham Radio Deluxe", "Hamlib NET rigctl", "FLRig FLRig", "OmniRig Rig 1", "OmniRig Rig 2",
        "Icom IC-705", "Icom IC-7100", "Icom IC-7300", "Icom IC-7300MK2", "Icom IC-7610", "Icom IC-756", "Icom IC-756PRO", "Icom IC-756PROII",
        "Icom IC-756PROIII", "Icom IC-9700", "Kenwood TS-480", "Kenwood TS-590S", "Kenwood TS-590SG", "Kenwood TS-890S", "Yaesu FT-710",
        "Yaesu FT-891", "Yaesu FT-991", "Yaesu FTDX10", "Yaesu FTDX101D"]
# Funkgeräte über ein anderes Programm im Netz: im Port-Feld steht dann der Netzwerkserver (wie WSJT-X)
NETZ_VORGABE = {"Ham Radio Deluxe": "127.0.0.1:7809", "Hamlib NET rigctl": "localhost:4532"}


class EinstellungenDialog(QDialog):
    def __init__(self, app):
        super().__init__(app)
        uic.loadUi(os.path.join(HIER, "ui", "Configuration.ui"), self)
        self.app = app
        self.c = dict(app.E.c)
        self.map = json.load(open(os.path.join(HIER, "cfgmap.json"), encoding="utf-8"))
        for w, k in EXTRA.items():
            self.map[w] = [k, "text" if not w.endswith("spin_box") else "setValue"]
        # Contest (Advanced → „Special operating activity“): Austausch und eigener CQ-Name
        self.map["RTTY_Exchange"] = ["RTTY_Exchange", "setText"]
        self.map["Contest_Name"] = ["Contest_Name", "setText"]
        self._listen_fuellen()
        self._fuellen()
        self._kontest_einrichten()
        self._netz_einrichten()
        self._adif_einrichten()
        # Reiter mit den Einstellungen der ersten Version (nur eigene Einstellungen, nicht WS.ini)
        import dxm_extra_einst
        self.extra = dxm_extra_einst.Reiter(app)
        self.configuration_tabs.addTab(self.extra, "DX Expedition")
        import dxm_rotor                             # Rotor (PstRotator) und Antenne
        self.rotor_reiter = dxm_rotor.EinstellReiter(app)
        self.configuration_tabs.addTab(self.rotor_reiter, "Rotor")
        try:
            import dxm_hamlib                    # „Hamlib aktualisieren“ / „Update rückgängig“ wie in WS
            self.hamlib_update = dxm_hamlib.HamlibUpdate(self, app)
        except Exception as e:
            app.status("Hamlib-Update: %s" % e)
        try:
            import dxm_dateien                   # CTY.DAT und CALL3.TXT herunterladen wie WSJT-X
            self.dateien = dxm_dateien.DateienDownload(self, app)
        except Exception as e:
            app.status("Dateien-Download: %s" % e)
        self._hell_machen()
        bb = self.findChild(QDialogButtonBox)
        if bb:
            bb.accepted.connect(self.accept)
            bb.rejected.connect(self.reject)
        # Test CAT / Test PTT wie in WS: mit den Werten, die gerade im Fenster stehen
        self._cat_getestet = False
        if getattr(self, "test_CAT_push_button", None):
            self.test_CAT_push_button.clicked.connect(self._test_cat)
        if getattr(self, "test_PTT_push_button", None):
            self.test_PTT_push_button.setCheckable(True)
            self.test_PTT_push_button.toggled.connect(self._test_ptt)
        if getattr(self, "refresh_push_button", None):
            self.refresh_push_button.clicked.connect(self._listen_fuellen)
        if getattr(self, "save_path_select_push_button", None):
            self.save_path_select_push_button.clicked.connect(lambda: self._ordner("SaveDir", "save_path_display_label"))
        if getattr(self, "azel_path_select_push_button", None):
            self.azel_path_select_push_button.clicked.connect(lambda: self._ordner("AzElDir", "azel_path_display_label"))
        g = app.E.m.get("EinstGeo")
        if g:
            from PyQt5.QtCore import QByteArray
            self.restoreGeometry(QByteArray.fromBase64(g.encode()))

    # Knöpfe in „Special operating activity“ mit den Nummern aus WSJT-X (Configuration::SpecialOperatingActivity)
    KONTEST_KNOEPFE = {"rbNA_VHF_Contest": 1, "rbEU_VHF_Contest": 2, "rbField_Day": 3, "rbRTTY_Roundup": 4,
                       "rbWW_DIGI": 5, "rbFox": 6, "rbHound": 7, "rbARRL_Digi": 8, "rbQ65pileup": 9}

    def _kontest_einrichten(self):
        """Contest-Arten wie WSJT-X wählbar machen. Was das Programm (noch) nicht kann, ist ausgegraut."""
        import dxm_kontest
        from PyQt5.QtCore import QRegularExpression
        from PyQt5.QtGui import QRegularExpressionValidator
        gruppe = getattr(self, "special_op_activity_button_group", None)
        try:
            gewaehlt = int(self.c.get("SelectedActivity", 1) or 1)
        except (TypeError, ValueError):
            gewaehlt = 1
        for name, nr in self.KONTEST_KNOEPFE.items():
            b = getattr(self, name, None)
            if b is None:
                continue
            if gruppe is not None:
                gruppe.setId(b, nr)
            b.setChecked(nr == gewaehlt)
            if nr == dxm_kontest.HOUND:
                b.setToolTip("Hound-Betrieb: Knopf „H“ im Hauptfenster.")
            elif nr not in dxm_kontest.UNTERSTUETZT:
                b.setToolTip("Gibt es in WSJT-X DX Expedition noch nicht.")
        self._kontest_aus()
        gb = getattr(self, "gbSpecialOpActivity", None)
        if gb is not None:
            gb.toggled.connect(lambda _an: self._kontest_aus())      # Häkchen schaltet die Kinder wieder ein
        x = getattr(self, "RTTY_Exchange", None)
        if isinstance(x, QLineEdit):
            muster = "DX|#|" + "|".join(sorted(dxm_kontest.MULT, key=len, reverse=True)) + "|0{0,3}[1-9]\\d{0,3}"
            x.setValidator(QRegularExpressionValidator(QRegularExpression(
                "^(%s)$" % muster, QRegularExpression.CaseInsensitiveOption), x))
            x.setToolTip("Austausch hinter dem RST: „DX“ = laufende Nummer (0001, 0002 …, Feld „Tx#“ im Hauptfenster).\n"
                         "Stationen in den USA und Kanada geben ihren Staat bzw. ihre Provinz an (z. B. MA, ON).")
            if not str(self.c.get("RTTY_Exchange", "") or "").strip():
                x.setText("DX")                 # Vorgabe außerhalb USA/Kanada (in der .ui steht „NJ“ aus WSJT-X)
        n = getattr(self, "Contest_Name", None)
        if isinstance(n, QLineEdit):
            n.setValidator(QRegularExpressionValidator(QRegularExpression("^[A-Za-z]{0,4}$"), n))
            n.setToolTip("Eigenes Wort hinter CQ (höchstens 4 Buchstaben), z. B. „CQ BU DN9REH JN59“.")

    KONTEST_GESPERRT = ("Field_Day_Exchange", "labFD", "cb_NCCC_Sprint", "cbSuperFox", "cbOTP", "OTPSeed", "lblOTPSeed",
                        "sbOTPinterval", "lblOTPEvery", "OTPUrl", "lblOTPUrl", "cbShowOTP")

    def _kontest_aus(self):
        """Was das Programm nicht kann, ausgrauen: EU VHF, Field Day, Fox, Hound (Knopf „H“), Q65 Pileup, OTP."""
        import dxm_kontest
        for name, nr in self.KONTEST_KNOEPFE.items():
            b = getattr(self, name, None)
            if b is not None and nr not in dxm_kontest.UNTERSTUETZT:
                b.setEnabled(False)
        for name in self.KONTEST_GESPERRT:
            w = getattr(self, name, None)
            if w is not None:
                w.setEnabled(False)

    def _netz_einrichten(self):
        """Port-Feld wie WSJT-X: bei „Ham Radio Deluxe“ und „Hamlib NET rigctl“ der Netzwerkserver
        (gespeichert als CATNetworkPort), sonst der COM-Port (CATSerialPort)."""
        self._seriell_port = str(self.c.get("CATSerialPort", "") or "")
        self._netz_port = str(self.c.get("CATNetworkPort", "") or "")
        self._port_netz = False
        lab = getattr(self, "CAT_port_label", None)
        self._port_label_text = lab.text() if lab is not None else ""
        w = getattr(self, "CAT_port_combo_box", None)
        self._port_tipp = w.toolTip() if w is not None else ""
        rc = getattr(self, "rig_combo_box", None)
        if isinstance(rc, QComboBox):
            rc.currentTextChanged.connect(self._rig_art)
        self._rig_art()

    def _rig_art(self, *_):
        w = getattr(self, "CAT_port_combo_box", None)
        rc = getattr(self, "rig_combo_box", None)
        if not isinstance(w, QComboBox) or not isinstance(rc, QComboBox):
            return
        rig = rc.currentText()
        netz = rig in NETZ_VORGABE
        if netz and not self._port_netz:
            self._seriell_port = w.currentText()
            w.clear()
            w.setEditText(self._netz_port)
        elif not netz and self._port_netz:
            self._netz_port = w.currentText().strip()
            self._ports_fuellen(self._seriell_port)
        self._port_netz = netz
        lab = getattr(self, "CAT_port_label", None)
        if netz:
            if w.lineEdit() is not None:
                w.lineEdit().setPlaceholderText(NETZ_VORGABE[rig])
            if lab is not None:
                lab.setText("Netzwerkserver:")
            if rig == "Ham Radio Deluxe":
                w.setToolTip("Adresse von HRD Rig Control (Rechner:Port). Leer = 127.0.0.1:7809 auf diesem PC.\n"
                             "HRD Rig Control zuerst starten und mit dem Funkgerät verbinden –\n"
                             "HRD behält den COM-Port, dieses Programm steuert über HRD.")
            else:
                w.setToolTip("Adresse von rigctld (Rechner:Port). Leer = localhost:4532.")
        else:
            if w.lineEdit() is not None:
                w.lineEdit().setPlaceholderText("")
            if lab is not None:
                lab.setText(self._port_label_text)
            w.setToolTip(self._port_tipp)
        g = getattr(self, "CAT_serial_port_parameters_group_box", None)
        if g is not None:
            g.setEnabled(not netz)

    def _ports_fuellen(self, aktuell):
        w = getattr(self, "CAT_port_combo_box", None)
        if not isinstance(w, QComboBox):
            return
        try:
            import dxm_empfang
            ports = dxm_empfang.com_ports()
        except Exception:
            ports = []
        w.clear()
        w.addItems(list(dict.fromkeys(([aktuell] if aktuell else []) + list(ports))))
        if aktuell:
            w.setCurrentText(aktuell)

    def _ports_uebernehmen(self, c):
        """Netzwerkserver und COM-Port getrennt speichern (wie WSJT-X)."""
        if not hasattr(self, "_port_netz"):
            return c
        w = getattr(self, "CAT_port_combo_box", None)
        if self._port_netz and w is not None:
            c["CATNetworkPort"] = w.currentText().strip()
            c["CATSerialPort"] = self._seriell_port
        else:
            c["CATNetworkPort"] = self._netz_port
        return c

    def _adif_einrichten(self):
        """Zweiter UDP-Server (ADIF): Vorgaben wie WSJT-X, Hinweis auf das HRD-Logbuch."""
        cb = getattr(self, "enable_n1mm_broadcast_check_box", None)
        if cb is not None:
            cb.setToolTip("Jedes geloggte QSO zusätzlich als ADIF-Satz an diesen Server schicken –\n"
                          "z. B. HRD-Logbuch (Tools → Configure → QSO Forwarding → UDP Receive, Port 2333),\n"
                          "N1MM Logger+ oder Log4OM. Der UDP-Server oben (GridTracker, JTAlert) bleibt davon unberührt.")
        n = getattr(self, "n1mm_server_name_line_edit", None)
        if isinstance(n, QLineEdit):
            n.setPlaceholderText("127.0.0.1")
            n.setToolTip("Rechner, der die QSOs bekommt – meist dieser PC: 127.0.0.1")
        sp = getattr(self, "n1mm_server_port_spin_box", None)
        if isinstance(sp, QSpinBox):
            sp.setToolTip("Port des Logbuchprogramms – HRD-Logbuch und N1MM Logger+: 2333")

    def _ordner(self, key, label):
        d = QFileDialog.getExistingDirectory(self, "", self.c.get(key, ""))
        if d:
            self.c[key] = d
            getattr(self, label).setText(d)

    def _listen_fuellen(self):
        try:
            import dxm_empfang
            ein, aus, ports = dxm_empfang.geraete(), dxm_empfang.ausgabe_geraete(), dxm_empfang.com_ports()
        except Exception:
            ein, aus, ports = [], [], []
        def fill(name, items, cur):
            w = getattr(self, name, None)
            if not isinstance(w, QComboBox):
                return
            w.clear()
            liste = list(dict.fromkeys(([cur] if cur else []) + list(items)))
            w.addItems(liste)
            if cur:
                w.setCurrentText(cur)
        c = self.c
        rc = getattr(self, "rig_combo_box", None)
        if getattr(self, "_port_netz", False):          # „Aktualisieren“, während der Netzwerkserver angezeigt wird
            self._netz_port = self.CAT_port_combo_box.currentText().strip()
            self._port_netz = False
        if isinstance(rc, QComboBox):
            rc.blockSignals(True)
        fill("sound_input_combo_box", ein, c.get("SoundInName"))
        fill("sound_output_combo_box", aus, c.get("SoundOutName"))
        fill("rig_combo_box", RIGS, c.get("Rig", "None"))
        fill("CAT_port_combo_box", ports, getattr(self, "_seriell_port", None) or c.get("CATSerialPort"))
        fill("PTT_port_combo_box", ["None", "CAT"] + ports, c.get("PTTport"))
        if isinstance(rc, QComboBox):
            rc.blockSignals(False)
        if hasattr(self, "_port_netz"):
            self._rig_art()
        for n in ("sound_input_channel_combo_box", "sound_output_channel_combo_box"):
            w = getattr(self, n, None)
            if isinstance(w, QComboBox) and w.count() == 0:
                w.addItems(["Mono", "Links", "Rechts", "Beide"])
        w = getattr(self, "region_combo_box", None)
        if isinstance(w, QComboBox) and w.count() == 0:
            w.addItems(["Alle", "Region 1", "Region 2", "Region 3"])
        w = getattr(self, "type_2_msg_gen_combo_box", None)
        if isinstance(w, QComboBox) and w.count() == 0:
            w.addItems([self.tr("Full call in Tx1"), self.tr("Full call in Tx3"), self.tr("Full call in Tx5 only")])

    def _set(self, name, meth, v):
        w = getattr(self, name, None)
        if w is None or v is None:
            return
        if isinstance(w, (QCheckBox, QRadioButton)) or (isinstance(w, QGroupBox) and w.isCheckable()):
            w.setChecked(str(v).lower() == "true")
        elif isinstance(w, QPushButton) and w.isCheckable():
            w.setChecked(str(v).lower() == "true")
        elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
            try:
                x = float(v)
                if name == "CAT_poll_interval_spin_box":
                    x = int(x) & 0xFFFF
                w.setValue(int(x) if isinstance(w, QSpinBox) else x)
            except ValueError:
                pass
        elif isinstance(w, QComboBox):
            if name.endswith("channel_combo_box"):
                if v in CHAN:
                    w.setCurrentIndex(CHAN.index(v))
            elif meth == "setCurrentIndex":
                try:
                    i = int(v)
                except ValueError:
                    i = IDX.get(name, []).index(v) if v in IDX.get(name, []) else -1
                if 0 <= i < w.count():
                    w.setCurrentIndex(i)
            else:
                if w.findText(v) < 0:
                    w.addItem(v)
                w.setCurrentText(v)
        elif isinstance(w, QLineEdit):
            w.setText(str(v))
        elif isinstance(w, QLabel):
            w.setText(str(v))

    def _get(self, name, meth):
        w = getattr(self, name, None)
        if w is None:
            return None
        if isinstance(w, (QCheckBox, QRadioButton)) or (isinstance(w, QGroupBox) and w.isCheckable()) or (isinstance(w, QPushButton) and w.isCheckable()):
            return "true" if w.isChecked() else "false"
        if isinstance(w, QSpinBox):
            v = w.value()
            if name == "CAT_poll_interval_spin_box":
                v = (int(float(self.c.get("Polling", 0) or 0)) & ~0xFFFF) | v
            return str(v)
        if isinstance(w, QDoubleSpinBox):
            return str(w.value())
        if isinstance(w, QComboBox):
            if name.endswith("channel_combo_box"):
                return CHAN[max(0, w.currentIndex())]
            if meth == "setCurrentIndex":
                return IDX[name][w.currentIndex()] if name in IDX and 0 <= w.currentIndex() < len(IDX[name]) else str(w.currentIndex())
            return w.currentText()
        if isinstance(w, QLineEdit):
            return w.text()
        return None

    def _fuellen(self):
        c = self.c
        # Vorgaben wie WSJT-X, wenn noch nichts eingestellt ist (sonst würde OK den UDP-Server abschalten)
        if not str(c.get("UDPServer", "") or "").strip() and str(c.get("UDPServerPort", "") or "0").strip() in ("", "0"):
            c["UDPServer"], c["UDPServerPort"] = "127.0.0.1", "2237"
        if not str(c.get("UDPTTL", "") or "").strip():
            c["UDPTTL"] = "1"
        if not str(c.get("N1MMServer", "") or "").strip() and str(c.get("N1MMServerPort", "") or "0").strip() in ("", "0"):
            c["N1MMServer"], c["N1MMServerPort"] = "127.0.0.1", "2333"       # Vorgabe wie WSJT-X
        for name, (key, meth) in self.map.items():
            if key in c:
                self._set(name, meth, c[key])
        for key, m in ENUMS.items():
            if c.get(key) in m:
                w = getattr(self, m[c[key]], None)
                if w:
                    w.setChecked(True)
        for n, key in (("save_path_display_label", "SaveDir"), ("azel_path_display_label", "AzElDir")):
            w = getattr(self, n, None)
            if w and c.get(key):
                w.setText(c[key])
        # Tx-Makros
        lv = getattr(self, "macros_list_view", None)
        if isinstance(lv, QListView):
            self.mac_model = QStandardItemModel(self)
            for t in [x.strip() for x in (c.get("Macros") or "").split(",") if x.strip()]:
                self.mac_model.appendRow(QStandardItem(t))
            lv.setModel(self.mac_model)
            if getattr(self, "add_macro_push_button", None):
                self.add_macro_push_button.clicked.connect(self._makro_neu)
            if getattr(self, "delete_macro_push_button", None):
                self.delete_macro_push_button.clicked.connect(lambda: [self.mac_model.removeRow(i.row()) for i in lv.selectedIndexes()])
        # Farben (Liste wie WSJT-X)
        hv = getattr(self, "highlighting_list_view", None)
        if isinstance(hv, QListView):
            namen = {"MyCall": "My Call in message", "Continent": "New Continent", "ContinentBand": "New Continent on Band", "CQZone": "New CQ Zone",
                     "CQZoneBand": "New CQ Zone on Band", "ITUZone": "New ITU Zone", "ITUZoneBand": "New ITU Zone on Band", "DXCC": "New DXCC",
                     "DXCCBand": "New DXCC on Band", "Grid": "New Grid", "GridBand": "New Grid on Band", "Call": "New Call", "CallBand": "New Call on Band",
                     "LotW": "LoTW User", "CQ": "CQ in message", "Tx": "Transmitted message", "USState": "New US State", "USStateBand": "New US State on Band"}
            self.hl_model = QStandardItemModel(self)
            from PyQt5.QtCore import QCoreApplication
            for name, en, fg, bg in self.app.hl:
                it = QStandardItem(QCoreApplication.translate("DecodeHighlightingModel", namen.get(name, name)))
                it.setCheckable(True)
                it.setCheckState(Qt.Checked if en else Qt.Unchecked)
                if bg is not None:
                    it.setBackground(QBrush(bg))
                if fg is not None:
                    it.setForeground(QBrush(fg))
                it.setData(name, Qt.UserRole)
                self.hl_model.appendRow(it)
            hv.setModel(self.hl_model)
        # Arbeitsfrequenzen (Standardliste aus WSJT-X)
        tv = getattr(self, "frequencies_table_view", None)
        if isinstance(tv, QTableView):
            fm = QStandardItemModel(self)
            fm.setHorizontalHeaderLabels(["IARU Region", "Mode", "Frequency", "Pref", "Description", "Start Date/Time", "End Date/Time"])
            try:
                fq = json.load(open(os.path.join(HIER, "freqs.json"), encoding="utf-8"))
            except OSError:
                fq = []
            from dxmonitor import band_of
            reg = {"ALL": "All", "R1": "Region 1", "R2": "Region 2", "R3": "Region 3"}
            for f, mo, r in fq:
                mhz = "%.6f" % (f / 1e6)
                a, b = mhz.split(".")
                row = [QStandardItem(reg.get(r, r)), QStandardItem(mo), QStandardItem("%s,%s %s MHz (%s)" % (a, b[:3], b[3:], band_of(f) if band_of(f) != "OOB" else "OOB"))]
                p = QStandardItem()
                p.setCheckable(True)
                row += [p, QStandardItem(), QStandardItem(), QStandardItem()]
                for it in row:
                    it.setTextAlignment(Qt.AlignCenter)
                fm.appendRow(row)
            tv.setModel(fm)
            tv.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
            tv.horizontalHeader().setStretchLastSection(True)
        sv = getattr(self, "stations_table_view", None)
        if isinstance(sv, QTableView):
            sm = QStandardItemModel(self)
            sm.setHorizontalHeaderLabels(["Band", "Offset", self.tr("Antenna Description")])
            sv.setModel(sm)
            sv.horizontalHeader().setStretchLastSection(True)

    def _makro_neu(self):
        e = getattr(self, "add_macro_line_edit", None)
        if e and e.text().strip():
            from PyQt5.QtGui import QStandardItem
            self.mac_model.appendRow(QStandardItem(e.text().strip().upper()))
            e.clear()

    HELL_QSS = """
        QDialog { background: #eef1f5; }
        QGroupBox { border: 1px solid #c5ccd6; border-radius: 6px; margin-top: 12px; background: #ffffff; }
        QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 3px; color: #15803d; }
        QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QListView, QTableView, QTreeView {
            background: #ffffff; color: #111827; border: 1px solid #9aa4b2; border-radius: 3px;
            selection-background-color: #2563eb; selection-color: #ffffff; }
        QComboBox QAbstractItemView { background: #ffffff; color: #111827; }
        QPushButton { background: #e2e8f0; color: #111827; border: 1px solid #b6c0cc; border-radius: 4px; padding: 3px 10px; }
        QPushButton:hover { background: #d3dbe6; }
        QPushButton:disabled { color: #9aa4b2; }
        QTabWidget::pane { border: 1px solid #b6c0cc; background: #eef1f5; top: -1px; }
        QTabBar::tab { background: #dde3ea; color: #334155; border: 1px solid #b6c0cc; border-bottom: none;
            border-top-left-radius: 8px; border-top-right-radius: 8px; padding: 4px 12px; margin-right: 2px; margin-top: 3px; }
        QTabBar::tab:selected { background: #eef1f5; color: #111827; border-top: 3px solid #39ff14; margin-top: 0px; }
        QTabBar::tab:hover:!selected { color: #111827; border-top: 2px solid #39ff14; margin-top: 1px; }
        QScrollArea, QScrollArea > QWidget > QWidget { background: #eef1f5; }
    """

    def _hell_machen(self):
        """Einstellungen immer hell (wie die helle Version), auch wenn das Hauptfenster dunkel ist."""
        from PyQt5.QtGui import QColor, QPalette
        from PyQt5.QtWidgets import QStyleFactory
        stil = QStyleFactory.create("windowsvista") or QStyleFactory.create("Fusion")
        pal = QPalette()
        farben = {QPalette.Window: "#eef1f5", QPalette.WindowText: "#1f2937", QPalette.Base: "#ffffff",
                  QPalette.AlternateBase: "#f3f5f8", QPalette.Text: "#111827", QPalette.Button: "#e2e8f0",
                  QPalette.ButtonText: "#111827", QPalette.Highlight: "#2563eb", QPalette.HighlightedText: "#ffffff",
                  QPalette.ToolTipBase: "#ffffdc", QPalette.ToolTipText: "#111827", QPalette.Light: "#ffffff",
                  QPalette.Midlight: "#e5e7eb", QPalette.Mid: "#9aa4b2", QPalette.Dark: "#6b7280", QPalette.Shadow: "#4b5563"}
        for rolle, c in farben.items():
            pal.setColor(rolle, QColor(c))
        for rolle in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
            pal.setColor(QPalette.Disabled, rolle, QColor("#9aa4b2"))
        widgets = [self] + self.findChildren(QWidget)
        for w in widgets:
            if stil is not None:
                w.setStyle(stil)
            w.setPalette(pal)
        self._hell_stil = stil                     # Referenz halten
        self.setStyleSheet(self.HELL_QSS)

    def _werte(self, c):
        """Werte aus dem Fenster in das Wörterbuch c übernehmen (Funkgerät, Audio …)."""
        for name, (key, meth) in self.map.items():
            v = self._get(name, meth)
            if v is not None:
                c[key] = v
        for key, m in ENUMS.items():
            for val, w in m.items():
                o = getattr(self, w, None)
                if o is not None and o.isChecked():
                    c[key] = val
        return self._ports_uebernehmen(c)

    def _test_cat(self):
        cat = self.app.cat
        cat.c = self._werte(dict(self.c))
        self._cat_getestet = True
        b = self.test_CAT_push_button
        if not cat.aktiv():
            b.setStyleSheet("QPushButton{background:#9ca3af; color:#111111}")
            b.setToolTip("Kein Funkgerät gewählt (Rig: None)")
            return
        b.setStyleSheet("QPushButton{background:#f59e0b; color:#111111}")
        b.setToolTip("Verbinde …")
        try:
            cat.status.disconnect(self._cat_ergebnis)
        except TypeError:
            pass
        cat.status.connect(self._cat_ergebnis)
        cat.neu_verbinden()

    def _cat_ergebnis(self, ok, text):
        b = getattr(self, "test_CAT_push_button", None)
        if b is None:
            return
        b.setStyleSheet("QPushButton{background:%s}" % ("#16a34a; color:#ffffff" if ok else "#dc2626; color:#ffffff"))
        b.setToolTip(text)
        if not ok:
            self.app.status("Test CAT: " + text)

    def _test_ptt(self, an):
        b = self.test_PTT_push_button
        if an and not self._cat_getestet:
            self._test_cat()
        self.app.cat.ptt(an)
        b.setStyleSheet("QPushButton{background:#dc2626; color:#ffffff}" if an else "")
        b.setText("PTT aus" if an else "Test PTT")

    def done(self, r):
        b = getattr(self, "test_PTT_push_button", None)
        if b is not None and b.isChecked():
            b.setChecked(False)                    # nie mit gedrückter PTT schließen
        try:
            self.app.cat.status.disconnect(self._cat_ergebnis)
        except TypeError:
            pass
        if r == 0 and self._cat_getestet:          # Abbrechen: wieder die gespeicherten Werte
            self.app.cat.c = self.app.E.c
            self.app.cat.neu_verbinden()
        super().done(r)

    def accept(self):
        c = self.c
        for name, (key, meth) in self.map.items():
            v = self._get(name, meth)
            if v is not None:
                c[key] = v
        for key, m in ENUMS.items():
            for val, w in m.items():
                o = getattr(self, w, None)
                if o is not None and o.isChecked():
                    c[key] = val
        self._ports_uebernehmen(c)
        for name, nr in self.KONTEST_KNOEPFE.items():                 # Contest-Art (wie WSJT-X SelectedActivity)
            b = getattr(self, name, None)
            if b is not None and b.isChecked():
                c["SelectedActivity"] = str(nr)
        for key in ("RTTY_Exchange", "Contest_Name"):
            if key in c:
                c[key] = str(c[key]).strip().upper()
        if hasattr(self, "mac_model"):
            c["Macros"] = ", ".join(self.mac_model.item(i).text() for i in range(self.mac_model.rowCount()))
        if hasattr(self, "hl_model"):
            neu = []
            for i in range(self.hl_model.rowCount()):
                it = self.hl_model.item(i)
                name = it.data(Qt.UserRole)
                alt = next(x for x in self.app.hl if x[0] == name)
                neu.append((name, it.checkState() == Qt.Checked, alt[2], alt[3]))
            self.app.hl = neu
            c["DecodeHighlighting_v2"] = hl_speichern(neu)
        self.app.E.d["Configuration"] = c
        self.extra.uebernehmen()
        self.rotor_reiter.uebernehmen()
        self.app.E.m["EinstGeo"] = bytes(self.saveGeometry().toBase64()).decode()
        self.app.E.speichern()
        super().accept()


def hl_speichern(items):
    import base64
    from PyQt5.QtCore import QByteArray, QDataStream, QIODevice
    from PyQt5.QtGui import QBrush
    ba = QByteArray()
    s = QDataStream(ba, QIODevice.WriteOnly)
    s.writeInt32(len(items))
    for name, en, fg, bg in items:
        s.writeBytes((name + "\0").encode("latin-1"))
        s.writeBool(bool(en))
        s << (QBrush(fg) if fg is not None else QBrush())
        s << (QBrush(bg) if bg is not None else QBrush())
    return base64.b64encode(bytes(ba)).decode()
