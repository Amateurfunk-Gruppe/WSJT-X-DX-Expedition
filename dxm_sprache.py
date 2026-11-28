# -*- coding: utf-8 -*-
"""Sprachausgabe: Rufzeichen und Länder vorlesen.

Benutzt die Windows-Sprachausgabe (System.Speech, in jedem Windows enthalten) über einen
dauerhaft laufenden, unsichtbaren PowerShell-Prozess. Es wird nichts installiert.
Mehrere Ansagen hintereinander werden der Reihe nach gesprochen; staut es sich, werden
alte Ansagen verworfen, damit nichts minutenlang nachgeplappert wird."""
import base64
import os
import queue
import subprocess
import threading
import time

ICAO = {"A": "Alfa", "B": "Bravo", "C": "Charlie", "D": "Delta", "E": "Echo", "F": "Foxtrott", "G": "Golf",
        "H": "Hotel", "I": "India", "J": "Juliett", "K": "Kilo", "L": "Lima", "M": "Mike", "N": "November",
        "O": "Oscar", "P": "Papa", "Q": "Quebec", "R": "Romeo", "S": "Sierra", "T": "Tango", "U": "Uniform",
        "V": "Victor", "W": "Whiskey", "X": "X-Ray", "Y": "Yankee", "Z": "Zulu"}
ZIFFERN = {"0": "Null", "1": "Eins", "2": "Zwo", "3": "Drei", "4": "Vier", "5": "Fünf", "6": "Sechs",
           "7": "Sieben", "8": "Acht", "9": "Neun"}
# Einzelbuchstaben so geschrieben, dass eine deutsche Stimme sie sauber ausspricht
BUCHSTABE = {"A": "A", "B": "Be", "C": "Ze", "D": "De", "E": "E", "F": "Eff", "G": "Ge", "H": "Ha", "I": "I",
             "J": "Jott", "K": "Ka", "L": "Ell", "M": "Emm", "N": "Enn", "O": "O", "P": "Pe", "Q": "Ku",
             "R": "Err", "S": "Ess", "T": "Te", "U": "U", "V": "Fau", "W": "We", "X": "Ix", "Y": "Üpsilon",
             "Z": "Zett"}

PS = r"""
$ErrorActionPreference = 'SilentlyContinue'
function B64($x) { [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($x)) }
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SetOutputToDefaultAudioDevice()
foreach ($v in $s.GetInstalledVoices()) { if ($v.Enabled) { [Console]::Out.WriteLine('VOICE|' + (B64 $v.VoiceInfo.Name) + '|' + $v.VoiceInfo.Culture.Name) } }
$de = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'de*' } | Select-Object -First 1
if ($de) { $s.SelectVoice($de.VoiceInfo.Name) }
[Console]::Out.WriteLine('READY|' + (B64 $s.Voice.Name))
[Console]::Out.Flush()
while ($true) {
  $z = [Console]::In.ReadLine()
  if ($z -eq $null) { break }
  $t = $z.IndexOf('|'); if ($t -lt 0) { continue }
  $cmd = $z.Substring(0, $t); $arg = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($z.Substring($t + 1)))
  switch ($cmd) {
    'VOICE' { if ($arg) { $s.SelectVoice($arg) } }
    'RATE'  { $s.Rate = [int]$arg }
    'VOL'   { $s.Volume = [int]$arg }
    'SAY'   { $s.Speak($arg); [Console]::Out.WriteLine('DONE|'); [Console]::Out.Flush() }
    'QUIT'  { exit }
  }
}
"""


def _b64aus(x):
    try:
        return base64.b64decode(x).decode("utf-8", "replace")
    except Exception:
        return x


def rufzeichen_sprechen(call, art="buchstaben"):
    """'DN9REH' -> 'De, Enn, Neun, Err, E, Ha' bzw. 'Delta November Neun Romeo Echo Hotel'."""
    teile = []
    for ch in call.upper():
        if ch.isdigit():
            teile.append(ZIFFERN[ch])
        elif ch == "/":
            teile.append("Strich")
        elif ch.isalpha():
            teile.append(ICAO.get(ch, ch) if art == "icao" else BUCHSTABE.get(ch, ch))
    return (" " if art == "icao" else ", ").join(teile)


class Sprecher:
    def __init__(self, log=None):
        self.log = log or (lambda *a: None)
        self.stimmen = []            # [(Name, Kultur)]
        self.stimme = ""             # aktuell eingestellte Stimme
        self.bereit = threading.Event()
        self.q = queue.Queue()
        self.proc = None
        self.fehler = ""
        self._einst = {}
        if os.name == "nt":
            threading.Thread(target=self._start, daemon=True).start()
        else:
            self.fehler = "Sprachausgabe gibt es nur unter Windows"

    # ---------- Prozess ----------
    def _start(self):
        try:
            enc = base64.b64encode(PS.encode("utf-16-le")).decode()
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:
            self.fehler = "Sprachausgabe nicht startbar: %s" % e
            self.log(self.fehler)
            self.bereit.set()
            return
        self._fertig = threading.Event()
        threading.Thread(target=self._lesen, daemon=True).start()
        threading.Thread(target=self._schreiben, daemon=True).start()

    def _lesen(self):
        for roh in self.proc.stdout:
            z = roh.decode("utf-8", "replace").strip().lstrip("﻿")
            if z.startswith("VOICE|"):
                _, name, kultur = (z.split("|") + ["", ""])[:3]
                self.stimmen.append((_b64aus(name), kultur))
            elif z.startswith("READY|"):
                self.stimme = _b64aus(z[6:])
                self.log("Sprachausgabe bereit, Stimme: %s" % self.stimme)
                self.bereit.set()
            elif z.startswith("DONE|"):
                self._fertig.set()
        self.bereit.set()

    def _senden(self, cmd, arg=""):
        if not self.proc or self.proc.poll() is not None:
            return False
        try:
            roh = base64.b64encode(str(arg).replace("\n", " ").encode("utf-8")).decode()
            self.proc.stdin.write(("%s|%s\n" % (cmd, roh)).encode("ascii"))
            self.proc.stdin.flush()
            return True
        except Exception:
            return False

    def _schreiben(self):
        self.bereit.wait(20)
        for k, v in list(self._einst.items()):
            self._senden(k, v)
        while True:
            text, t = self.q.get()
            if text is None:
                return
            if time.time() - t > 30:          # zu alt, nicht mehr nachplappern
                continue
            self._fertig.clear()
            if self._senden("SAY", text):
                self._fertig.wait(30)

    # ---------- öffentlich ----------
    def einstellen(self, stimme=None, tempo=None, lautstaerke=None):
        for k, v in (("VOICE", stimme), ("RATE", tempo), ("VOL", lautstaerke)):
            if v is None or v == "":
                continue
            v = int(v) if k != "VOICE" else v
            if self._einst.get(k) == v:
                continue
            self._einst[k] = v
            if self.bereit.is_set():
                self._senden(k, v)
            if k == "VOICE":
                self.stimme = v

    def sagen(self, text):
        if not text or os.name != "nt":
            return
        while self.q.qsize() >= 3:            # Stau: Älteste verwerfen
            try:
                self.q.get_nowait()
            except queue.Empty:
                break
        self.q.put((text, time.time()))

    def beenden(self):
        self.q.put((None, 0))
        self._senden("QUIT")
