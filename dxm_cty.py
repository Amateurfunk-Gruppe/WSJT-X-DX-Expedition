# -*- coding: utf-8 -*-
"""Länder aus cty.dat (AD1C), wie WSJT-X (models/AD1CCty.cpp), dazu deutsche Namen und Fahnen."""
import json
import math
import os
import re
import zipfile

_FLAGZIP = None


def flag_bytes(code):
    """PNG der Fahne: flags/<code>.png oder aus flags.zip."""
    global _FLAGZIP
    hier = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(hier, "flags", code + ".png")
    if os.path.isfile(p):
        return open(p, "rb").read()
    try:
        if _FLAGZIP is None:
            _FLAGZIP = zipfile.ZipFile(os.path.join(hier, "flags.zip"))
        return _FLAGZIP.read(code + ".png")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None

SKIP = {"P", "M", "QRP", "QRPP", "A", "B", "LH", "AE", "AG", "KT", "R", "J", "T", "N"}
CONT_NAME = {"AF": "AF", "AN": "AN", "AS": "AS", "EU": "EU", "NA": "NA", "OC": "OC", "SA": "SA"}


class Cty:
    def __init__(self, cty_path, meta_path=None):
        self.ents, self.prefix, self.exact, self.maxlen, self.version = [], {}, {}, 0, ""
        self.meta = json.load(open(meta_path, encoding="utf-8")) if meta_path and os.path.isfile(meta_path) else {}
        self.cache = {}
        self._parse(open(cty_path, encoding="latin-1").read())

    def _alias(self, a, cur):
        a = a.strip()
        if not a:
            return
        exact = a.startswith("=")
        if exact:
            a = a[1:]
        it = {"e": cur}
        m = re.search(r"\((\d+)\)", a)
        if m:
            it["cq"] = int(m.group(1))
        m = re.search(r"\[(\d+)\]", a)
        if m:
            it["itu"] = int(m.group(1))
        m = re.search(r"\{(\w+)\}", a)
        if m:
            it["cont"] = m.group(1)
        key = re.sub(r"\(.*?\)|\[.*?\]|<.*?>|\{.*?\}|~.*?~", "", a).upper()
        if not key:
            return
        if exact:
            if re.match(r"^VER\d{8}$", key):
                self.version = key[3:]
            else:
                self.exact[key] = it
        else:
            self.prefix[key] = it
            self.maxlen = max(self.maxlen, len(key))

    def _parse(self, text):
        cur, buf = None, ""
        for line in text.splitlines():
            if not line.strip():
                continue
            if not line[0].isspace():
                f = [x.strip() for x in line.split(":")]
                if len(f) < 8:
                    cur = None
                    continue
                cur = {"name": f[0], "cq": int(f[1]), "itu": int(f[2]), "cont": f[3], "lat": float(f[4]), "lon": -float(f[5]), "p": f[7]}
                self.ents.append(cur)
                buf = ""
            elif cur:
                buf += line.strip()
                if buf.endswith(";"):
                    for a in buf[:-1].split(","):
                        self._alias(a, cur)
                    buf = ""

    def _prefix(self, call):
        if call in self.exact:
            return self.exact[call]
        if call.startswith("KG4") and not re.match(r"^KG4[A-Z]{2}$", call):
            call = "K" + call[3:]
        for n in range(min(len(call), self.maxlen), 0, -1):
            it = self.prefix.get(call[:n])
            if it:
                return it
        return None

    def lookup(self, raw):
        call = (raw or "").upper().replace("<", "").replace(">", "")
        if call in self.cache:
            return self.cache[call]
        res = None
        if call in self.exact:
            res = self.exact[call]
        elif "/" in call:
            parts = [p for p in call.split("/") if p]
            if "MM" in parts or "AM" in parts:
                res = None
            else:
                parts = [p for p in parts if p not in SKIP]
                base = None
                if len(parts) == 1:
                    base = parts[0]
                elif len(parts) >= 2:
                    digit = next((p for p in parts if re.match(r"^\d$", p)), None)
                    others = [p for p in parts if not re.match(r"^\d$", p)]
                    if digit and len(others) == 1:
                        m = re.match(r"^(.*?)(\d)([A-Z]+)$", others[0])
                        base = m.group(1) + digit + m.group(3) if m else others[0]
                    elif len(others) >= 2:
                        base = others[0] if len(others[0]) <= len(others[1]) else others[1]
                    else:
                        base = others[0] if others else parts[0]
                if base:
                    res = self.exact.get(base) or self._prefix(base)
        else:
            res = self._prefix(call)
        if res:
            e = res["e"]
            res = {"e": e, "cq": res.get("cq", e["cq"]), "itu": res.get("itu", e["itu"]), "cont": res.get("cont", e["cont"])}
        self.cache[call] = res
        return res

    # ---- Namen / Fahnen ----
    def name(self, e, lang="de"):
        if not e:
            return ""
        if lang != "en":
            m = self.meta.get(e["p"])
            if m:
                return m["de"]
        return e["name"]

    def flag(self, e):
        m = self.meta.get(e["p"]) if e else None
        return m["f"] if m else ""

    def dxcc_key(self, e):
        if not e:
            return ""
        m = self.meta.get(e["p"])
        return (m and m.get("par")) or e["p"]


# ---- Locator, Entfernung, Richtung ----
def grosskreis(a, b, n=180):
    """Punkte (lat, lon) auf dem Großkreis von a nach b – der kürzeste Weg über die Erdkugel."""
    import math
    f1, l1, f2, l2 = (math.radians(v) for v in (a[0], a[1], b[0], b[1]))
    p1 = (math.cos(f1) * math.cos(l1), math.cos(f1) * math.sin(l1), math.sin(f1))
    p2 = (math.cos(f2) * math.cos(l2), math.cos(f2) * math.sin(l2), math.sin(f2))
    d = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(p1, p2)))))
    if d < 1e-9:
        return [tuple(a), tuple(b)]
    pkt = []
    for i in range(n + 1):
        t = i / n
        s1, s2 = math.sin((1 - t) * d) / math.sin(d), math.sin(t * d) / math.sin(d)
        x, y, z = (s1 * u + s2 * v for u, v in zip(p1, p2))
        pkt.append((math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))))
    return pkt


def grid_to_ll(g):
    g = (g or "").strip().upper()
    if not re.match(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$", g):
        return None
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2
    lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) >= 6:
        lon += (ord(g[4]) - 65) * (2 / 24) + 1 / 24
        lat += (ord(g[5]) - 65) * (1 / 24) + 1 / 48
    else:
        lon += 1
        lat += 0.5
    return lat, lon


def dist_az(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    km = 6371.0 * d
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    az = (math.degrees(math.atan2(y, x)) + 360) % 360
    return km, az


# ---- Plausibilität: passt der gesendete Locator zum Land des Rufzeichens? ----
_FLAECHEN = None


def _flaechen():
    global _FLAECHEN
    if _FLAECHEN is None:
        import json, os
        try:
            _FLAECHEN = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dxcc_flaechen.json"),
                                       encoding="utf-8"))
        except Exception:
            _FLAECHEN = {}
    return _FLAECHEN


def _im_ring(lat, lon, ring):
    drin = False
    n = len(ring) // 2
    j = n - 1
    for i in range(n):
        xi, yi, xj, yj = ring[2 * i], ring[2 * i + 1], ring[2 * j], ring[2 * j + 1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            drin = not drin
        j = i
    return drin


_PRUEF_CACHE = {}

import re as _re
AMATEUR = _re.compile(r"^([A-Z0-9]{1,4}/)?([0-9][A-Z]|[A-Z][0-9A-Z]?)[0-9]{1,2}[A-Z]{1,4}(/[A-Z0-9]{1,4})?$")


def ist_rufzeichen(call):
    """Sieht wie ein Amateurfunk-Rufzeichen aus? PSK Reporter meldet auch Hörer/SDRs mit
    Namen wie „WESSEX“, „SWL-HOWA“ oder „34RC088“ – die haben kein Land im Präfix."""
    return bool(AMATEUR.match((call or "").upper()))


_LAND_CACHE = {}


def land_am_locator(cty, grid):
    """Land (cty-Eintrag) an der Stelle des Locators, aus den Landesflächen; None = unbekannt."""
    g = grid_to_ll(grid or "")
    if not g or not cty:
        return None
    k = (grid or "")[:4].upper()
    if k in _LAND_CACHE:
        return _LAND_CACHE[k]
    lat, lon = g
    res = None
    for p, ringe in _flaechen().items():
        if any(_im_ring(lat, lon, r) for r in ringe):
            lk = cty.lookup(p)
            if lk and lk["e"]["p"] == p:
                res = lk
                break
            res = res or lk
    _LAND_CACHE[k] = res
    return res


def locator_abweichung(cty, call, grid):
    """Wie weit (km) liegt der Locator neben dem Land des Rufzeichens? 0 = passt; None = nicht prüfbar.
    Für FT8 typisch: falsch eingestellter Locator, Fehldekodierung oder Pirat – z. B. „JS0WLL HL00“
    (Japan, Locator mitten im Atlantik). /MM, /AM und Rufzeichen ohne Land werden nicht geprüft."""
    g = grid_to_ll(grid or "")
    if not g or not cty or not call or "/MM" in call or "/AM" in call:
        return None
    lk = cty.lookup(call)
    if not lk:
        return None
    e = lk["e"]
    k = (e["p"], (grid or "")[:4].upper())
    if k in _PRUEF_CACHE:
        return _PRUEF_CACHE[k]
    ringe = _flaechen().get(e["p"]) or _flaechen().get(cty.dxcc_key(e)) or []
    lat, lon = g
    if ringe:
        if any(_im_ring(lat, lon, r) for r in ringe):
            km = 0
        else:
            km = min(dist_az(g, (r[i + 1], r[i]))[0] for r in ringe for i in range(0, len(r), 2))
    else:                                     # kleine Insel ohne Umriss: Abstand zur Landesposition
        km = max(0, dist_az(g, (e["lat"], e["lon"]))[0] - 300)
    _PRUEF_CACHE[k] = km
    return km


import threading as _threading
_CALL3 = {"daten": None, "mtime": None, "geprueft": 0.0}
_CALL3_SPERRE = _threading.Lock()


def call3_vorladen():
    """CALL3.TXT im Hintergrund einlesen (dauert etwa eine Drittelsekunde), damit die erste Prüfung nicht hakt."""
    _threading.Thread(target=call3_locator, args=("",), daemon=True).start()


def call3_locator(call):
    """Locator (4-stellig) aus CALL3.TXT – der Liste aktiver Digimode-Stationen von WSJT-X (über 200 000
    Rufzeichen, Einstellungen → Dateien). None, wenn das Rufzeichen dort nicht steht. Liest die Datei beim
    ersten Mal und wieder, wenn sie neu heruntergeladen wurde."""
    import time as _t
    with _CALL3_SPERRE:
        return _call3_holen(call, _t.time())


def _call3_holen(call, jetzt):
    c3 = _CALL3
    if c3["daten"] is None or jetzt - c3["geprueft"] > 60:
        c3["geprueft"] = jetzt
        try:
            import dxm_dateien
            pfad = dxm_dateien.CALL3
            mt = os.path.getmtime(pfad)
        except Exception:
            pfad, mt = None, None
        if c3["daten"] is None or mt != c3["mtime"]:
            daten = {}
            if pfad:
                try:
                    with open(pfad, encoding="latin-1") as f:
                        for z in f:
                            if z.startswith("//"):
                                continue
                            t = z.split(",", 2)
                            if len(t) >= 2 and t[0]:
                                daten[t[0].strip().upper()] = t[1].strip().upper()[:4]
                except Exception:
                    daten = {}
            c3["daten"], c3["mtime"] = daten, mt
    return (c3["daten"] or {}).get((call or "").strip("<>").upper())


def call3_passt(call, grid):
    """Steht das Rufzeichen in CALL3.TXT – und, wenn ein Locator dekodiert wurde, liegt er höchstens
    300 km neben dem dort eingetragenen? Dann ist die Dekodierung echt."""
    g3 = call3_locator(call)
    if g3 is None:
        return False
    if not grid or not g3:
        return True
    a, b = grid_to_ll(grid), grid_to_ll(g3)
    if not a or not b:
        return True
    return dist_az(a, b)[0] <= 300


def phantom_anrufer(cty, call, grid=""):
    """Ruft mich jemand, den es so kaum geben kann? Typisch für Falschdekodierungen mit dem eigenen
    Rufzeichen vorne – der Decoder setzt es bei schwachen Signalen ein und rät den Rest:
    Rufzeichen ohne Land („DN9REH 2L1NPF LA04“) oder Locator weit neben dem Land
    („DN9REH 3X5PVH GL84“: Guinea, aber Locator mitten im Atlantik). /MM und /AM zählen nicht."""
    c = (call or "").strip("<>").upper()
    if not c or not cty or "." in c or "/MM" in c or "/AM" in c:
        return False
    if call3_passt(c, grid):
        return False                        # laut CALL3.TXT gibt es die Station mit diesem Locator
    if not cty.lookup(c):
        return True
    return bool(grid) and locator_falsch(cty, c, grid)


def locator_falsch(cty, call, grid, grenze=1000):
    """True, wenn der Locator mehr als `grenze` km neben dem Land liegt (4-stelliger Locator ≈ 100–200 km)."""
    km = locator_abweichung(cty, call, grid)
    return km is not None and km > grenze
