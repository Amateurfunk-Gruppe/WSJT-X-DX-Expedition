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
