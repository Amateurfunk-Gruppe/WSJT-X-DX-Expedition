# -*- coding: utf-8 -*-
"""Contest-Betrieb wie WSJT-X (Einstellungen → Advanced → „Special operating activity“).

Unterstützt in FT8, FT4 und FT2:
- NA VHF, WW Digi, ARRL Digi – ausgetauscht wird nur der 4-stellige Locator:
      CQ WW DN9REH JN59
      DN9REH DL1ABC JO62          (Anruf)
      DL1ABC DN9REH R JN59        (R + eigener Locator)
      DN9REH DL1ABC RR73
      DL1ABC DN9REH 73
- FT Roundup und ähnliche (Format des ARRL RTTY Roundup): RST + laufende Nummer (Austausch „DX“ oder „#“)
  bzw. US-Staat / kanadische Provinz:
      CQ RU DN9REH JN59
      DN9REH DL1ABC JO62          (Anruf)
      DL1ABC DN9REH 559 0001      (RST + Nummer)
      DN9REH DL1ABC R 579 0012    (R + RST + Nummer)
      DL1ABC DN9REH RR73
Nachrichten wie MainWindow::genStdMsgs / genCQMsg, Ablauf wie MainWindow::processMessage,
Austausch im Logbuch wie MainWindow::on_logQSOButton_clicked (WSJT-X widgets/mainwindow.cpp).
"""
import re

KEIN = 0
# Nummern wie Configuration::SpecialOperatingActivity (WSJT-X Configuration.hpp), so stehen sie auch in der .ini
NA_VHF, EU_VHF, FIELD_DAY, RTTY, WW_DIGI, FOX, HOUND, ARRL_DIGI, Q65_PILEUP = 1, 2, 3, 4, 5, 6, 7, 8, 9
UNTERSTUETZT = (NA_VHF, RTTY, WW_DIGI, ARRL_DIGI)
GITTER = (NA_VHF, WW_DIGI, ARRL_DIGI)          # Austausch: nur der Locator
NAME = {NA_VHF: "NA VHF", RTTY: "FT RU", WW_DIGI: "WW Digi", ARRL_DIGI: "ARRL Digi"}
CQ_WORT = {NA_VHF: "TEST", RTTY: "RU", WW_DIGI: "WW", ARRL_DIGI: "TEST"}
CONTEST_ID = {WW_DIGI: "WW-DIGI", ARRL_DIGI: "ARRL-DIGI"}     # ADIF CONTEST_ID / Cabrillo „CONTEST:“
MODI = ("FT8", "FT4", "FT2")

GRID4_RE = re.compile(r"^[A-R]{2}\d\d$")
RST_RE = re.compile(r"^5[2-9]9$")
NR_RE = re.compile(r"^\d{1,4}$")
# Austausch statt Nummer: US-Staaten, kanadische Provinzen, niederländische Provinzen, X01–X99
# (genau die Liste aus pack77_3, WSJT-X lib/77bit/packjt77.f90 – nur diese lassen sich senden)
MULT = set(("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
            "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY NB NS QC ON MB SK AB BC NWT NF LB NU YT PEI DC "
            "DR FR GD GR OV ZH ZL").split()) | {"X%02d" % i for i in range(1, 100)}


def _wahr(v):
    return str(v).strip().lower() in ("true", "1", "yes")


def art(c, mode="FT8"):
    """Gewählte Contest-Art (NA_VHF, RTTY, WW_DIGI, ARRL_DIGI) oder KEIN – aus den Einstellungen
    „Special operating activity“ (Häkchen) und „SelectedActivity“ (gewählter Knopf)."""
    if mode not in MODI or not _wahr(c.get("SpecialOpActivity", "false")):
        return KEIN
    try:
        a = int(c.get("SelectedActivity", NA_VHF))
    except (TypeError, ValueError):
        return KEIN
    return a if a in UNTERSTUETZT else KEIN


def mit_nummer(c):
    """FT Roundup: „DX“ oder „#“ (oder leer) als Austausch = laufende Nummer senden."""
    return str(c.get("RTTY_Exchange", "") or "").strip().upper() in ("", "DX", "#")


def eigener_austausch(c, nummer):
    """Was hinter dem RST gesendet wird: die laufende Nummer (0001 …) oder der eingestellte Staat/Provinz."""
    if mit_nummer(c):
        return "%04d" % max(1, min(7999, int(nummer)))
    return str(c.get("RTTY_Exchange", "")).strip().upper()


def rst(snr):
    """RST aus dem SNR wie WSJT-X: 5x9 mit x = (SNR+36)/6, begrenzt auf 2 … 9."""
    nn = int((int(snr) + 36) / 6)               # ganzzahlig Richtung 0 wie in C++
    return "5%d9" % max(2, min(9, nn))


def cq_wort(c, a):
    """Wort hinter CQ: WW, TEST, RU – oder der eigene Contest-Name („Individual contest name“, höchstens 4 Buchstaben)."""
    if _wahr(c.get("Individual_Contest_Name", "false")):
        n = re.sub(r"[^A-Z]", "", str(c.get("Contest_Name", "") or "").upper())[:4]
        if n:
            return n
    return CQ_WORT.get(a, "TEST")


def nachrichten(a, dx, my, g4, snr, x_eigen, rr="RR73"):
    """Tx1 … Tx5 für die Contest-Art a (nur für Standard-Rufzeichen)."""
    t0 = "%s %s " % (dx, my)
    gesendet = g4 if a in GITTER else "%s %s" % (rst(snr), x_eigen)
    return [t0 + g4, t0 + gesendet, t0 + "R " + gesendet, t0 + rr, t0 + "73"]


def zerlegen(rest):
    """Was nach den beiden Rufzeichen kommt (Liste der Wörter) → (Typ, R?, Werte) oder None.
    Typ „gitter“: {"gitter": "JO62"} · Typ „ru“: {"rst": "579", "x": "0012" bzw. "MA"}."""
    rest = [x for x in rest if x]
    r = False
    if len(rest) >= 2 and rest[0] == "R":
        r, rest = True, rest[1:]
    if len(rest) == 1 and rest[0] != "RR73" and GRID4_RE.match(rest[0]):
        return "gitter", r, {"gitter": rest[0]}
    if len(rest) == 2 and RST_RE.match(rest[0]) and (NR_RE.match(rest[1]) or rest[1] in MULT):
        return "ru", r, {"rst": rest[0], "x": rest[1]}
    return None


def ist_austausch(a, kx):
    """Ist das der Austausch der Contest-Art a? (Bei FT Roundup ist ein Locator nur der Anruf.)"""
    if not kx:
        return False
    return (kx[0] == "gitter") if a in GITTER else (kx[0] == "ru")


def naechster_schritt(a, kx, ntx):
    """Welche eigene Nachricht auf eine Contest-Nachricht an mich folgt (wie processMessage), oder None.
    Auf „R …“ folgt RR73 (Tx4). Gitter-Conteste: auf den Locator R + eigener Locator (Tx3).
    FT Roundup: auf den Locator (= Anruf) der eigene Austausch (Tx2), auf den Austausch R + Austausch (Tx3)."""
    typ, r, _w = kx
    if r:
        return 4
    if a in GITTER:
        return 3 if typ == "gitter" and ntx in (1, 2, 3, 6) else None
    if typ == "gitter":
        return 2 if ntx in (1, 6) else None
    return 3 if ntx != 5 else None


def adif_felder(a, x_gesendet, x_empfangen):
    """ADIF-Felder für den Austausch: STX/SRX (Nummern), sonst STX_STRING/SRX_STRING; CONTEST_ID, wo bekannt."""
    f = {}
    for kurz, wert in (("STX", x_gesendet), ("SRX", x_empfangen)):
        wert = str(wert or "").strip().upper()
        if not wert:
            continue
        if a == RTTY and wert.isdigit():
            f[kurz] = str(int(wert))
        else:
            f[kurz + "_STRING"] = wert
    if a in CONTEST_ID:
        f["CONTEST_ID"] = CONTEST_ID[a]
    return f


def austausch(rec, mein_g4=""):
    """(gesendet, empfangen) aus einem Logbuch-Eintrag für Cabrillo und die Anzeige, oder None (kein Contest-QSO).
    Nummern-Conteste: „559 0001“ / „579 0012“ · Locator-Conteste: „JN59“ / „JO62“."""
    def feld(k):
        v = str(rec.get(k, "") or "").strip().upper()
        return "%04d" % int(v) if k in ("STX", "SRX") and v.isdigit() else v     # Nummer wie gesendet: 0001
    stx = feld("STX") or feld("STX_STRING")
    srx = feld("SRX") or feld("SRX_STRING")
    rs, rr = feld("RST_SENT"), feld("RST_RCVD")
    cid = feld("CONTEST_ID")
    if not (stx or srx):
        return None
    if feld("STX") or feld("SRX") or (RST_RE.match(rs) and not GRID4_RE.match(stx or "")):
        return "%s %s" % (rs or "599", stx or "-"), "%s %s" % (rr or "599", srx or "-")
    if cid in CONTEST_ID.values() or GRID4_RE.match(stx or "") or GRID4_RE.match(srx or ""):
        return (stx or mein_g4[:4] or "-"), (srx or feld("GRIDSQUARE")[:4] or "-")
    return stx or "-", srx or "-"
