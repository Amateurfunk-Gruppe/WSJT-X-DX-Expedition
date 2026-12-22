# -*- coding: utf-8 -*-
"""Fenster „Über WSJT-X DX Expedition“: Version, was alles drin ist (nach Bereichen) und alle Änderungen."""
import html
import os
import re

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QLabel, QTabWidget, QTextBrowser, QVBoxLayout

from version import STAND, VERSION

HIER = os.path.dirname(os.path.abspath(__file__))

# Was in der aktuellen Version alles drin ist – nach Bereichen
FUNKTIONEN = [
    ("Empfang und Senden (wie WSJT-X)", [
        "FT8-AP-Dekodierung wie WSJT-X mit DX-Rufzeichen, QSO-Stand und Sendefrequenz, dazu a7 (vorige Periode) und a8 (DX-Locator) – Menü Dekodieren → Enable AP",
        "Warteliste: wer während eines QSOs ruft, bekommt mit dem RR73 gleich seinen Rapport („A RR73; B <DN9REH> -08“)",
        "Wait & Pounce: gesuchte Station anrufen, sobald sie CQ ruft oder ein QSO beendet (Menü Werkzeuge)",
        "Sammelnachrichten der DXpeditionen („A RR73; DN9REH <DX> -08“) und Sonder-Rufzeichen (<HC1MD/2>) wie WSJT-X",
        "Kommt die Dekodierung knapp zu spät, wird die Nachricht in den ersten 2 Sekunden des Durchgangs noch getauscht (wie WSJT-X)",
        "Menü Filter: auf dem Band schon gearbeitete Stationen ausblenden; „nur CQ“ neben „Tx-Freq. halten“ zeigt nur CQ rufende Stationen (BP hebt die Filter auf)",
        "Bandaktivität: neueste Meldungen oben, Älteres rutscht nach unten (Menü Ansicht)",
        "Reiter „Beam“: Azimutalkarte um deinen Standort mit Beam-Richtung, Keule, kurzem und langem Weg; Rotor über PstRotator (UDP) drehen, die Keule zeigt die echte Richtung",
        "Reiter „Spots“: DX-Cluster (DX Summit), POTA- und SOTA-Aktivierungen mit Filter, Farben und Alarm; Sonnendaten und Bandbedingungen (N0NBH), kurz auch in der Statusleiste",
        "Menü Ansicht: Effekt, wenn jemand CQ ruft (Aufleuchten, Pulsieren, Lauflicht)",
        "Ton, wenn jemand CQ ruft – auf Wunsch nur bei neuen Rufzeichen oder Ländern",
        "Split wie WSJT-X (Fake It / Rig): NF-Ton immer 1500–1999 Hz, keine Oberwellen im Band",
        "Knopf „Frei“: ruhigste Lücke für die Sendefrequenz suchen",
        "Pegelanzeige zeigt beim Senden die ALC des Funkgeräts mit Ziel-Strich (grün/orange/rot)",
        "Wasserfall wie WSJT-X: Balken, Freq, 30 Paletten und eigene, Abflachen, Referenzspektrum, Breite bis 3000 Hz",
        "FT8-Mehrkern-Decoder wie WS (jt9 aus WS/WSJT-X ab 3.0): Menü Decode → Use multithreaded FT8 decoder, Einstellungen unter Decode → Parameters",
        "Alle Betriebsarten von WSJT-X: FT8, FT4, FT2, MSK144, Q65, JT65, JT9, JT4, FST4, FST4W, WSPR",
        "FT8 mit eigenem Decoder aus dem WSJT-X-Quelltext, die übrigen mit dem Original-Decoder jt9 / wsprd der WS- bzw. WSJT-X-Installation",
        "Sendesignale aller Betriebsarten wie WSJT-X (dxm_tx), Periode und Untermodus wählbar, Standardfrequenzen je Band",
        "Funkgerät-Steuerung über CAT (Hamlib, wie WS)",
        "Hound-Betrieb (Knopf H, FT8): Fox ruft man über 1000 Hz, R-Rapport geht auf der Fox-Frequenz zurück, Sammelnachrichten der Fox werden gelesen, RR73 = geloggt",
        "Funkgerät schonen: Sende-Anteil der letzten 10 Minuten unten rechts, ab Grenze automatisch CQ-Pausen; Auto-ALC im Kasten Automatik mit Ziel (− / +), regelt den Pwr-Regler nach jeder Aussendung; SWR unten in der Statusleiste (orange ab 1,5, rot ab 2,0)",
        "Auto-Seq, CQ-Antwort (Erster, größte Entfernung, stärkstes/schwächstes Signal), Watchdog",
        "Rapport „Auto“: immer das zuletzt gehörte SNR der Gegenstation – oder von Hand",
        "Knopf „1500“ zwischen ▲ und ▼: Tx und Rx mit einem Klick zurück auf 1500 Hz",
        "Kasten „Automatik“: Auto-Seq, Antwort auf CQ (erster, größte Entfernung, stärkstes/schwächstes Signal) und CQ-Pause: nach jedem CQ 1–5 eigene Perioden nur hören (Funkgerät schonen), Anrufe werden sofort beantwortet – auch wenn das nächste CQ schon läuft: es wird in den ersten Sekunden abgebrochen und gleich geantwortet",
        "Karte: wer dich gerufen hat, bleibt mindestens 60 Minuten sichtbar (einstellbar), auch bei kurzem „Alter“",
        "LoTW automatisch: neue QSOs von selbst senden, Bestätigungen holen (Logbuch und Karte zeigen sie)",
        "DX-Kalender (NG3K, IZ5CML, eigene ICS): laufende DX-Expeditionen kommen automatisch in die Liste und gehen nach dem Ende wieder heraus",
        "Locator-Prüfung: passt der Locator nicht zum Land (z. B. Japaner mitten im Atlantik), steht die Station in der Landesmitte",
        "Eigenes Programmsymbol (Fenster, Taskleiste, Desktop-Verknüpfung über Installieren.bat)",
        "CQ-Zusatz einstellbar, z. B. „CQ QRP DN9REH JN59“ oder „CQ DX …“",
        "Sperre für CQ DX: ruft eine Station aus dem eigenen Kontinent CQ DX, wird sie nicht angerufen (Doppelklick, Wait & Pounce), Schalter im Kasten Automatik",
        "Pwr-Regler (NF-Pegel für die ALC) und NF-Regler für den Eingang direkt neben der Pegelanzeige: schlank, giftgrün von unten, feste Breite für die dB-Zahlen",
        "Empfangsmeldungen an PSK Reporter (Spotting wie WSJT-X), mit Antenne und Funkgerät deiner Station",
        "Bandwechsel (auch über CAT) leert Bandaktivität, Rx-Frequenz, Wasserfall, Karte und Stationen",
        "Arbeitsfrequenzen wie WSJT-X (Einstellungen → Frequenzen, rechte Maustaste): einfügen, bearbeiten, bevorzugt, laden, zusammenführen, speichern (.qrg / .qrg.json), zurücksetzen; weitere Frequenzen der Betriebsart stehen in der Bandliste",
    ]),
    ("Funkgerät und Hamlib", [
        "Senden stoppen bei zu hohem SWR (2,0 / 2,5 / 3,0), auch beim Abstimmen",
        "Band-Hopping über gewählte Bänder (Menü Werkzeuge), bleibt bei DX-Expeditionen auf dem Band",
        "Einstellungen → Dateien: neueste CTY.DAT (country-files.com) und CALL3.TXT (terrestrisch/EME) herunterladen, mit Versionsanzeige",
        "Test CAT (grün = verbunden, rot = Fehler) und Test PTT mit den Werten im Fenster",
        "S-Meter vom Funkgerät über CAT (z. B. IC-7300) als schwebendes Fenster oder unter DX Call: Zeiger mit Spitzenwert, warm oder hell beleuchtet; beim Senden ALC mit ALC-Zone, Leistung und SWR",
        "Hamlib aktualisieren und Update rückgängig – in einen eigenen Ordner, die WS-Installation bleibt unverändert",
        "Hamlib 4.7.2 für Windows ist dabei: CAT geht auch ohne installiertes WS oder WSJT-X",
        "Funkgerät „Ham Radio Deluxe“: Frequenz, Betriebsart und PTT über HRD Rig Control (Netzwerkserver 127.0.0.1:7809), HRD behält den COM-Port",
        "Funkgerät „FLRig FLRig“: Steuerung über FLRig (Netzwerkserver localhost:12345), gemeinsam mit fldigi, VARA oder Winlink Express",
    ]),
    ("Bandaktivität und Rx-Frequenz", [
        "Fahne und Land neben dem Rufzeichen, Überschriften und Spaltenköpfe auf gleicher Höhe",
        "Fahnen in einer Reihe untereinander vor der Nachricht (Menü Ansicht, abschaltbar)",
        "Klick auf eine Zeile: Info-Fenster mit Entfernung, Richtung, langem Weg, Tag/Nacht – nochmal Klick oder Esc: zu",
        "„Übernehmen“ im Info-Fenster übernimmt die Station komplett (Rufzeichen, Locator, Rapport, Frequenz, Periode)",
        "Info-Fenster mit der Maus verschiebbar – es bleibt dann an dieser Stelle (Doppelklick darauf: wieder automatisch)",
        "Rechte Maustaste: QRZ.com, als DX-Expedition eintragen oder entfernen, QSO ins Logbuch eintragen",
        "Einzelne Zeilen in Bandaktivität / Rx-Frequenz löschen: Rechtsklick „Diese Zeile löschen“ oder Zeile anklicken und Entf",
        "DX-Expeditionen dunkelrot, fett, Rufzeichen golden und „★ DX-Expedition“ am Zeilenende – auch bei „CQ only“ sichtbar",
        "Phantom-Anrufer (dein Rufzeichen vorne, dahinter Rufzeichen ohne Land oder Locator weit neben dem Land – außer die Station steht mit diesem Locator in CALL3.TXT) lila und kursiv mit „? vermutlich falsch dekodiert“ – kein Alarm, nicht auf der Karte, keine automatische Antwort",
    ]),
    ("Wasserfall und Spektrum", [
        "Rufzeichen im Wasserfall anklickbar: Klick = Rx dorthin, Doppelklick = QSO beginnen",
        "Wasserfall mit Rufzeichen, Landesfahne und Land, eigene Titelleiste mit „Platz: Fenster / Oben / Mitte / Unten“",
        "Angedockt bekommt er immer sichtbaren Platz, unten wird nichts abgeschnitten",
        "Spektrum als geglättete giftgrüne Linie mit Verlauf und Spitzenwert-Linie",
    ]),
    ("Karte", [
        "Tag & Nacht (NASA, mit Stadtlichtern), Satellit (Tagbild, Graulinie als Linie), OpenStreetMap, eingebaute Karte ohne Internet",
        "Karten herunterladen für die Nutzung ohne Internet; Karte endlos verschiebbar ohne Rand",
        "Klick auf eine Station: Info-Fenster (nur eines, mit ✕) – Land, Locator, Entfernung, langer Weg, Antennenrichtung, Sonne",
        "Großkreis-Linie beim Überfahren, Schilder mit Rufzeichen und „zuletzt gehört“",
        "CQ-Rufer mit grünem Ring und „CQ“ im Schild; Stationen im QSO nur als kleiner blasser Punkt; Haken „nur CQ“ blendet sie ganz aus",
        "Filter „gehört“ von 5 Minuten bis 24 Stunden, „nur aktuelles Band“, Graulinie",
        "Karte: Funkwetter von N0NBH (hamqsl.com) unten links, mit Häkchen „Funkwetter“ ein- und ausschaltbar, alle 30 Minuten neu",
        "DX-Expeditionen: goldener Stern mit pulsierendem Ring, Schild „DX“ mit Gegenstation und Land, immer obenauf und auch im QSO und bei „nur CQ“ sichtbar; Leiste oben links mit allen gehörten Expeditionen – Klick springt hin",
        "Animierte Funkwellen (ein/aus)",
        "PSK Reporter: wo du gehört wurdest, Knopf „Aktualisieren“ (höchstens alle 5 Minuten), richtet sich nach „Alter“ (ab jetzt) oder eigenem Zeitraum, Anzeige ob eigene Spots gesendet werden, Hörer ohne Rufzeichen ausblendbar",
        "Gearbeitet: alle Länder aus dem Logbuch umrandet – gelb gearbeitet, grün bestätigt, auch je Band",
        "Knöpfe Als Bild, Alle zeigen, Welt und Reset",
        "Karte groß im eigenen Fenster (Knopf ⛶): maximierbar, F11 = Vollbild, schließen = zurück in den Reiter",
    ]),
    ("Erdkugel", [
        "Drehbare Erdkugel mit NASA-Bild, Klick auf eine Station öffnet das Info-Fenster, Großkreis-Bögen",
    ]),
    ("Reiter", [
        "Karteikarten-Reiter, der aktive mit grünem Balken",
        "Gesucht & Alarm: gesuchte Rufzeichen (* und ?), Länder-Alarm, DX-Expeditionen-Liste, Töne, Sprache",
        "Stationen: Tabelle mit Fahne, SNR-Filter, Entfernung, Merkliste, False Decodes (Beta)",
        "Logbuch: alle QSOs, Suche, Filter nach Band/Mode/Jahr, Statistik, Fahnen",
    ]),
    ("Logbuch", [
        "Cloudlog / Wavelog: neue QSOs gleich nach dem Loggen ins Online-Logbuch",
        "UDP-Schnittstelle wie WSJT-X für GridTracker, JTAlert, Log4OM, N1MM (Einstellungen → Berichte)",
        "Sekundärer UDP-Server: jedes QSO zusätzlich als ADIF, z. B. ins HRD-Logbuch (QSO Forwarding, Port 2333)",
        "Automatisch ins Logbuch, sobald du oder die Gegenstation 73 / RR73 sendet",
        "Keine doppelten Einträge (Rufzeichen, Tag, Band); vorhandene Doppelte orange markiert",
        "„＋ QSO eintragen“: fehlende QSOs der letzten 24 Stunden (nur mit 73/RR73) schon ausgefüllt, oder von Hand",
        "Löschen: einzeln mit ✕ oder mehrere markiert – immer mit Rückfrage und Sicherung",
        "CB-Funk (11 m) ausblenden",
        "Drucken mit Vorschau oder als PDF speichern – so wie gefiltert und sortiert",
        "Export als ADI, ADX, Cabrillo, CSV; Upload zu LoTW (TQSL), QRZ.com, DCL, eQSL, Club Log",
        "QRZ-API-Schlüssel verschlüsselt gespeichert (Windows DPAPI)",
    ]),
    ("Alarm, Ton und Sprache", [
        "Sprachausgabe von Rufzeichen und Ländern – Piper-Stimme Thorsten (aus dem Amateurfunk-Trainer) oder Windows-Stimme",
        "DX-Expeditionen: eigener Ton (dx_expedition.mp3 im Ordner sounds, sonst Morse „DX“)",
    ]),
    ("Uhr und Zeit", [
        "Frequenzanzeige und Uhr: automatisch Hell im hellen und Blau im dunklen Fenster, oder fest Funkgerät, Hell, Leuchtanzeige (türkis), Klassisch (gelb) – rechte Maustaste auf der Anzeige",
        "Uhr oben rechts: Datum, deutsche Zeit (gelb) und UTC (grün)",
        "Uhrzeit-Abgleich mit Zeitserver, Korrektur im Programm oder Windows-Uhr stellen, automatisch in Abständen",
        "Ohne Internet: Korrektur aus den DT-Werten der empfangenen Signale",
    ]),
    ("Sonstiges", [
        "Empfangenes bleibt über einen Neustart erhalten (24 Stunden)",
        "Hell/Dunkel-Schalter, dunkel in den Farben der ICOM-Software RS-BA1; Einstellungsfenster immer hellgrau",
        "Aktivierte Häkchen grün mit weißem Haken – in Hell und Dunkel",
        "Oberfläche Deutsch oder Englisch (Menü Sprache, gilt nach dem Neustart)",
        "Update von GitHub: beim Start (abschaltbar) oder Hilfe → Nach Update suchen; Fenster mit den Änderungen und „Jetzt aktualisieren und neu starten“, alte Dateien werden gesichert",
        "Einstellungen → DX Expedition: Sprache, DX-Ton, Uhrzeit, Darstellung (Archiv, 73-Logbuch, Bandwechsel, Info-Fenster)",
        "Eigene Einstellungen in DX-Expedition.json – deine WS.ini bleibt unverändert",
        "Fortlaufende Versionsnummer; Hilfe → Über mit allen Funktionen, Änderungen und rechtlichen Hinweisen",
    ]),
]


GRUEN = "#16a34a"
SCHRIFT = "font-family:'Segoe UI'; font-size:10pt; color:#1f2937"


def _karte(titel, punkte):
    zeilen = "".join("<tr><td width='14' valign='top' style='color:%s; font-weight:bold'>&#9656;</td>"
                     "<td style='padding-bottom:3px'>%s</td></tr>" % (GRUEN, html.escape(p)) for p in punkte)
    return ("<table width='100%%' cellspacing='0' cellpadding='0' style='background:#ffffff; border:1px solid #d6dbe3'>"
            "<tr><td style='background:%s; padding:5px 9px; color:#ffffff; font-weight:bold; font-size:10.5pt'>%s</td></tr>"
            "<tr><td style='padding:7px 9px 5px 9px'><table cellspacing='0' cellpadding='1'>%s</table></td></tr></table>"
            % (GRUEN, html.escape(titel), zeilen))


def funktionen_html():
    links, rechts, hl, hr = [], [], 0, 0
    for titel, punkte in FUNKTIONEN:          # gleichmäßig auf zwei Spalten verteilen
        gewicht = 2 + sum(1 + len(p) // 55 for p in punkte)
        if hl <= hr:
            links.append(_karte(titel, punkte)); hl += gewicht
        else:
            rechts.append(_karte(titel, punkte)); hr += gewicht
    spalte = lambda k: "<br>".join(k)
    return ("<div style=\"%s\"><table width='100%%' cellspacing='0' cellpadding='0'><tr>"
            "<td width='50%%' valign='top' style='padding-right:6px'>%s</td>"
            "<td width='50%%' valign='top' style='padding-left:6px'>%s</td></tr></table>"
            "<p style='color:#64748b; font-size:9pt; margin-top:10px'>Oberfläche und Decoder aus dem Quelltext von WSJT-X "
            "(K1JT, G4WJS, K9AN u. a.). Freie Software unter der GNU GPL v3, ohne Gewährleistung – "
            "Einzelheiten im Reiter „Rechtliches“.</p></div>"
            % (SCHRIFT, spalte(links), spalte(rechts)))


def aenderungen_html():
    pfad = os.path.join(HIER, "Versionen.txt")
    try:
        text = open(pfad, encoding="utf-8").read()
    except OSError:
        return "<p>Versionen.txt nicht gefunden.</p>"
    teile, aktuell = [], None
    for zeile in text.splitlines():
        m = re.match(r"^v(\d[\d.]*)\s+\((.*)\)\s*$", zeile.strip())
        if m:
            if aktuell:
                teile.append(aktuell)
            aktuell = [m.group(1), m.group(2), []]
        elif aktuell is not None and zeile.strip():
            if zeile.strip().startswith("- "):
                aktuell[2].append(zeile.strip()[2:])
            elif aktuell[2]:
                aktuell[2][-1] += " " + zeile.strip()
    if aktuell:
        teile.append(aktuell)
    out = ["<div style=\"%s\">" % SCHRIFT]
    for v, datum, punkte in teile:
        jetzt = v == VERSION
        kopf_bg, kopf_fg, rand = ("#16a34a", "#ffffff", "#16a34a") if jetzt else ("#eef1f5", "#1f2937", "#d6dbe3")
        zeilen = "".join("<tr><td width='14' valign='top' style='color:%s; font-weight:bold'>&#9656;</td>"
                         "<td style='padding-bottom:3px'>%s</td></tr>" % (GRUEN, html.escape(p)) for p in punkte)
        out.append("<table width='100%%' cellspacing='0' cellpadding='0' style='background:#ffffff; border:1px solid %s'>"
                   "<tr><td style='background:%s; color:%s; padding:4px 9px'><b>v%s</b> &nbsp; %s%s</td></tr>"
                   "<tr><td style='padding:6px 9px 4px 9px'><table cellspacing='0' cellpadding='1'>%s</table></td></tr></table><br>"
                   % (rand, kopf_bg, kopf_fg, v, html.escape(datum),
                      " &nbsp; <b>&#8592; diese Version</b>" if jetzt else "", zeilen))
    out.append("</div>")
    return "".join(out)


RECHTLICHES = [
    ("Lizenz", [
        "WSJT-X DX Expedition ist freie Software. Sie enthält Teile aus dem Quelltext von WSJT-X "
        "(Copyright © Joe Taylor K1JT, Steve Franke K9AN, Bill Somerville G4WJS und weitere Autoren) "
        "und steht deshalb wie WSJT-X unter der GNU General Public License, Version 3 (GPL v3).",
        "Du darfst das Programm nutzen, weitergeben und verändern. Wer es weitergibt, muss den Quelltext "
        "mitgeben oder zugänglich machen und die GPL v3 beilegen. Volltext: https://www.gnu.org/licenses/gpl-3.0.html",
        "Dies ist kein offizielles Produkt des WSJT-X-Entwicklerteams und wird von ihm nicht unterstützt. "
        "Fragen und Fehler bitte nicht an die WSJT-X-Gruppe richten.",
    ]),
    ("Keine Gewährleistung", [
        "Das Programm wird ohne jede Gewährleistung bereitgestellt, soweit gesetzlich zulässig "
        "(GPL v3, Abschnitte 15 und 16). Die Nutzung erfolgt auf eigene Verantwortung.",
        "Für Schäden an Funkgerät, Antenne oder Rechner, für Fehlaussendungen, verlorene Logbuch-Einträge "
        "oder falsche Uhrzeit wird nicht gehaftet. Vor dem Löschen im Logbuch legt das Programm eine Sicherung an.",
    ]),
    ("Funkbetrieb", [
        "Verantwortlich für jede Aussendung ist allein der Inhaber des Rufzeichens. Es gelten das "
        "Amateurfunkgesetz (AFuG), die Amateurfunkverordnung (AFuV) und die Zulassungsklasse – "
        "Frequenzbereiche, Leistung und Betriebsarten der eigenen Klasse sind selbst einzuhalten.",
        "Das Programm sperrt keine Bänder. Ob eine Frequenz für die eigene Klasse freigegeben ist, "
        "muss vor dem Senden selbst geprüft werden.",
        "Automatische Funktionen (Auto-Seq, CQ-Antwort) entbinden nicht von der Aufsicht über die Station.",
    ]),
    ("Dienste und Daten Dritter", [
        "PSK Reporter (pskreporter.info, Philip Gladstone N1DQ): Empfangsmeldungen werden mit Rufzeichen, Locator, "
        "Frequenz und Zeit öffentlich übertragen. Abfragen höchstens alle 5 Minuten, wie vom Betreiber gewünscht.",
        "Karten: Tag & Nacht und Satellit von NASA GIBS / Worldview. OpenStreetMap-Kacheln © OpenStreetMap-Mitwirkende, "
        "Daten unter der ODbL; es gilt die Tile Usage Policy der OSM Foundation (keine Massen-Downloads). "
        "Ländergrenzen für „Gearbeitet“: Natural Earth (naturalearthdata.com), gemeinfrei.",
        "Hamlib (Funkgerät-Steuerung) steht unter der GNU LGPL / GPL. Für Windows liegt Hamlib 4.7.2 unverändert "
        "im Ordner hamlib-win64 bei (LGPL 2.1, Quelltext: github.com/Hamlib/Hamlib). Länderdaten nach der cty.dat von "
        "Jim Reisert AD1C (country-files.com).",
        "QRZ.com, LoTW (ARRL), eQSL, Club Log und DCL (DARC) sind Dienste ihrer jeweiligen Betreiber; "
        "Namen und Marken gehören den Inhabern. Für Uploads gelten deren Nutzungsbedingungen.",
    ]),
    ("Datenschutz", [
        "Logbuch, Einstellungen und empfangene Meldungen bleiben auf deinem Rechner. Übertragen wird nur, "
        "was du einschaltest: PSK Reporter, Uploads, Zeitabgleich mit einem Zeitserver, Karten aus dem Internet.",
        "Der QRZ-API-Schlüssel wird mit Windows (DPAPI) verschlüsselt gespeichert und nur an QRZ.com geschickt.",
        "Rufzeichen anderer Stationen stammen aus öffentlichen Aussendungen. Beim Veröffentlichen von "
        "Bildschirmfotos trotzdem mit Bedacht vorgehen.",
    ]),
]


def rechtliches_html():
    karten = [_karte(t, p) for t, p in RECHTLICHES]
    return ("<div style=\"%s\">%s<p style='color:#64748b; font-size:9pt; margin-top:10px'>"
            "Diese Hinweise sind eine Zusammenfassung und keine Rechtsberatung. Maßgeblich sind der Lizenztext "
            "der GPL v3 und die jeweiligen Gesetze und Nutzungsbedingungen.</p></div>"
            % (SCHRIFT, "<br>".join(karten)))


STIL = """
QDialog { background:#f3f4f6; }
QLabel#kopf { background:#0b0f14; border-bottom:3px solid #39ff14; padding:14px 18px; }
QTabWidget::pane { border:none; background:#f3f4f6; }
QTabBar::tab { background:#e5e7eb; color:#374151; border:1px solid #d1d5db; border-bottom:none;
               border-top-left-radius:6px; border-top-right-radius:6px; padding:7px 22px; margin-right:3px; }
QTabBar { font-size:10pt; }
QTabBar::tab:selected { background:#ffffff; color:#15803d; border-top:3px solid #16a34a; }
QTabBar::tab:hover:!selected { background:#f9fafb; }
QTextBrowser { background:#f3f4f6; border:none; padding:6px; }
QPushButton { background:#16a34a; color:white; border:none; border-radius:5px; padding:7px 26px; font-weight:bold; font-size:10pt; }
QPushButton:hover { background:#15803d; }
QScrollBar:vertical { background:#eef0f3; width:11px; }
QScrollBar::handle:vertical { background:#c3c9d2; border-radius:5px; min-height:30px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; }
"""


class UeberFenster(QDialog):
    def __init__(self, eltern=None):
        super().__init__(eltern)
        self.setWindowTitle("Über WSJT-X DX Expedition")
        self.resize(940, 680)
        self.setStyleSheet(STIL)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 10)
        kopf = QLabel("<span style='font-size:19pt; font-weight:bold; color:#ffffff'>WSJT-X DX Expedition</span>"
                      "&nbsp;&nbsp;<span style='font-size:19pt; font-weight:bold; color:#39ff14'>v%s</span><br>"
                      "<span style='font-size:10pt; color:#facc15'>Stand %s</span>"
                      "<span style='font-size:10pt; color:#9ca3af'> &nbsp;·&nbsp; by DN9REH &nbsp;·&nbsp; "
                      "FT8-Betrieb mit Karte, Alarm und Logbuch</span>" % (VERSION, STAND))
        kopf.setObjectName("kopf")
        kopf.setTextFormat(Qt.RichText)
        v.addWidget(kopf)
        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        tabs.tabBar().setElideMode(Qt.ElideNone)
        tabs.tabBar().setExpanding(False)
        tabs.tabBar().setFont(QFont("Segoe UI", 10))
        drin = QTextBrowser()
        drin.setHtml(funktionen_html())
        aend = QTextBrowser()
        import dxm_i18n
        hinweis = ("<p style='color:#64748b'><i>The change log is written in German only.</i></p>"
                   if dxm_i18n.aktiv() else "")
        aend.setHtml(hinweis + aenderungen_html())
        tabs.addTab(drin, "Was ist drin")
        tabs.addTab(aend, "Änderungen je Version")
        recht = QTextBrowser()
        recht.setHtml(rechtliches_html())
        tabs.addTab(recht, "Rechtliches")
        unten = QVBoxLayout()
        unten.setContentsMargins(12, 8, 12, 0)
        unten.addWidget(tabs, 1)
        v.addLayout(unten, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.button(QDialogButtonBox.Ok).setText("Schließen")
        bb.accepted.connect(self.accept)
        bb.setContentsMargins(0, 0, 14, 0)
        v.addWidget(bb)
