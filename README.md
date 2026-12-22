# WSJT-X DX Expedition

FT8-Programm für Windows mit Weltkarte, Alarm und Logbuch – gebaut auf dem Quelltext von WSJT-X.
Entwickelt von Dietmar, DN9REH.

> **Beta:** Das Programm ist noch jung und bisher nur an einer Station (ICOM IC-7300) im Einsatz.
> Bitte mit Fehlern rechnen und beim Senden die Station im Blick behalten.

## Was drin ist

**Empfang und Senden**
- Alle Betriebsarten von WSJT-X: FT8, FT4, MSK144, Q65, JT65, JT9, JT4, FST4, FST4W, WSPR
- FT8 mit eigenem Decoder aus dem WSJT-X-Quelltext, die übrigen mit dem Original-Decoder jt9/wsprd
  der installierten WS- bzw. WSJT-X-Version; Sendesignale aller Betriebsarten wie WSJT-X
- Funkgerät-Steuerung über CAT (Hamlib), Test CAT / Test PTT, Hamlib aktualisieren
- Funkgerät auch über Ham Radio Deluxe: Rig „Ham Radio Deluxe“, Netzwerkserver 127.0.0.1:7809 (HRD Rig Control behält den COM-Port)
- Funkgerät auch über FLRig: Rig „FLRig FLRig“, Netzwerkserver localhost:12345 (FLRig behält den COM-Port, fldigi & Co. laufen weiter)
- Auto-Seq, CQ-Antwort, Watchdog, Empfangsmeldungen an PSK Reporter
- A-priori-Dekodierung wie WSJT-X mit DX-Rufzeichen und QSO-Stand, dazu a7 und a8
- FT8-Mehrkern-Decoder wie WS (schaltbar, nutzt jt9 aus WS/WSJT-X ab 3.0)
- Warteliste mit Doppel-Nachricht wie DXpeditionen, Wait & Pounce für gesuchte Stationen
- Sperre für CQ DX: Stationen aus dem eigenen Kontinent, die CQ DX rufen, werden nicht angerufen (abschaltbar)
- Contest-Betrieb wie WSJT-X: WW Digi, ARRL Digi und NA VHF (Locator-Austausch), FT Roundup (RST + laufende Nummer)
- Reiter „Contests“: Contest-Kalender aus ICS-Dateien und ICS-Adressen, laufende und FT8/FT4-Conteste hervorgehoben
- Reiter „QRZ“: das öffentliche QRZ.com-Logbuch eines Rufzeichens (letzte QSOs, bestätigte, Gesamtzahl)
- UDP-Schnittstelle wie WSJT-X (Port 2237) für GridTracker, JTAlert, Log4OM, N1MM
- Sekundärer UDP-Server wie WSJT-X: jedes geloggte QSO als ADIF, z. B. ins HRD-Logbuch (QSO Forwarding → UDP Receive, Port 2333)
- Arbeitsfrequenzen wie WSJT-X (Einstellungen → Frequenzen): einfügen, bearbeiten, bevorzugt, laden und speichern (.qrg / .qrg.json)
- Band-Hopping über gewählte Bänder, Senden stoppen bei zu hohem SWR
- Rufzeichen im Wasserfall mit Fahne und Land: Doppelklick beginnt das QSO
- Fahne und Land neben jedem Rufzeichen, Info-Fenster zu jeder Zeile mit „Übernehmen“

**Karte und Beam**
- Tag & Nacht (NASA, mit Stadtlichtern), Satellit, OpenStreetMap, eingebaute Karte ohne Internet
- Karten herunterladen für die Nutzung ohne Internet
- Gehörte Stationen mit Rufzeichen, Info-Fenster (Entfernung, langer Weg, Antennenrichtung, Sonne)
- Großkreis-Linie, Graulinie, animierte Funkwellen
- Funkwetter von N0NBH (hamqsl.com) unten links auf der Karte, ein- und ausschaltbar
- PSK Reporter: wo das eigene Signal gehört wurde
- „Gearbeitet“: alle Länder aus dem Logbuch umrandet – gelb gearbeitet, grün bestätigt, auch je Band
- Reiter „Beam“ (auch als Kartenart): Azimutalkarte um den eigenen Standort mit Beam-Richtung und Keule,
  Grad rundherum am Rand, kurzer und langer Weg zur DX-Station, Stationen im Beam hervorgehoben
- Rotor über PstRotator (UDP-Steuerung): Klick auf die Karte, „Auf DX richten“ oder „Langer Weg“ dreht den Rotor,
  die Keule zeigt jede Sekunde die gemeldete Richtung, Stopp und Parken
- Reiter „Spots“: DX-Cluster (DX Summit und IZ3MEZ-8), POTA und SOTA, Filter nach Band, Mode und Alter, gesuchte Stationen
  und neue Länder farbig, Alarm; Doppelklick stellt bei FT8/FT4 das Funkgerät ein
- Sonnendaten und Bandbedingungen (N0NBH) im Reiter „Spots“ und kurz in der Statusleiste

**Alarm**
- Gesuchte Rufzeichen (mit * und ?) und Länder, DX-Expeditionen-Liste mit eigenem Ton
- Sprachausgabe von Rufzeichen und Ländern (Windows-Stimme)

**Logbuch**
- Automatischer Eintrag bei 73 / RR73, keine doppelten Einträge am selben Tag
- Suche, Filter, Statistik, QSOs nachtragen und löschen (mit Sicherung)
- Drucken oder als PDF speichern
- Export (ADI, ADX, Cabrillo, CSV), Upload zu LoTW, QRZ.com, DCL, eQSL, Club Log, Cloudlog/Wavelog

**Außerdem**
- Uhr mit MEZ/MESZ und UTC, Uhrzeit-Abgleich (Zeitserver oder über die DT-Werte der Signale)
- Wasserfall frei oder angedockt, Hell/Dunkel
- Empfangenes bleibt über einen Neustart erhalten (24 Stunden)

Alle Änderungen je Version: [Versionen.txt](Versionen.txt)

## Voraussetzungen

- Windows 10 oder 11
- [Python 3](https://www.python.org/downloads/) (bei der Installation „Add Python to PATH“ anhaken)
- WSJT-X oder WS installiert für den Decoder jt9 aller Betriebsarten außer FT8 (beim ersten Start werden Rufzeichen,
  Locator und Funkgerät aus deren Einstellungen übernommen – dort wird nichts verändert). Hamlib für CAT ist dabei
  (Ordner `hamlib-win64`), CAT geht also auch ohne WS oder WSJT-X.
- Funkgerät mit CAT und Soundkarte bzw. USB-Audio, wie bei WSJT-X

## Installation

1. Rechts oben auf **Code → Download ZIP** klicken und die ZIP-Datei in einen eigenen Ordner entpacken
2. Einmalig **Installieren.bat** doppelklicken (installiert PyQt5 und numpy)
3. **WSJT-X DX Expedition starten.bat** doppelklicken

Die eigenen Einstellungen liegen in `%APPDATA%`, nicht im Programmordner.
Ein Update ist also einfach: neue Dateien über die alten kopieren.

## Wichtige Hinweise

- **Funkbetrieb:** Verantwortlich für jede Aussendung ist der Inhaber des Rufzeichens.
  Das Programm sperrt keine Bänder – Frequenzen, Leistung und Betriebsarten der eigenen
  Zulassungsklasse sind selbst einzuhalten (AFuG, AFuV).
- **Kein offizielles WSJT-X-Produkt:** Fragen und Fehler bitte hier unter *Issues* melden,
  nicht beim WSJT-X-Team.
- **PSK Reporter:** Beim Spotting werden Rufzeichen, Locator, Frequenz und Zeit öffentlich übertragen.

## Lizenz und Danksagung

Freie Software unter der **GNU General Public License v3** – siehe [LICENSE](LICENSE). Ohne jede Gewährleistung.

- WSJT-X: Joe Taylor K1JT, Steve Franke K9AN, Bill Somerville G4WJS und weitere Autoren (GPL v3)
- FFTW (GPL), Hamlib (LGPL/GPL; Hamlib 4.7.2 für Windows liegt unverändert im Ordner `hamlib-win64` bei,
  Quelltext: https://github.com/Hamlib/Hamlib), Qt / PyQt5
- Länderdaten: cty.dat von Jim Reisert AD1C (country-files.com)
- Ländergrenzen: Natural Earth (gemeinfrei)
- Karten: NASA GIBS / Worldview, OpenStreetMap-Mitwirkende (ODbL)
- PSK Reporter: Philip Gladstone N1DQ

Der Quelltext des Decoders liegt in [decoder/Quelltext](decoder/Quelltext), siehe [decoder/LIESMICH.txt](decoder/LIESMICH.txt).

73 de DN9REH
