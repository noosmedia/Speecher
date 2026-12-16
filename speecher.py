#!/usr/bin/env python3
"""Speecher – lokales Diktieren mit animierter Pille (Linux, Windows und macOS).

Aufrufe:
  speecher                Pille anzeigen (ohne Aufnahme)
  speecher --umschalten     Aufnahme starten / stoppen (für das Tastenkürzel)
  speecher --einstellungen  Einstellungen öffnen
  speecher --hintergrund    nur Symbol neben der Uhr starten (Autostart)
  speecher --version
  speecher --selbsttest     prüft Oberfläche, Spracherkennung und Einfügen (für den Build)

Läuft schon eine Instanz, bekommt sie den Befehl weitergereicht
(Linux: Signal SIGHUP = Pille zeigen, SIGUSR1 = umschalten, SIGUSR2 = Einstellungen;
Windows und macOS: lokaler Socket).
"""

import array
import colorsys
import copy
import datetime
import hashlib
import json
import math
import os
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk  # noqa: E402

IST_WINDOWS = sys.platform == "win32"
IST_MAC = sys.platform == "darwin"
# Windows und macOS: Speecher meldet die Tastenkombination selbst beim System an,
# zweiter Start reicht den Befehl über einen lokalen Socket weiter
EIGENE_TASTE = IST_WINDOWS or IST_MAC
if IST_WINDOWS:
    import speecher_windows as pf  # noqa: E402
    XApp = None
elif IST_MAC:
    import speecher_macos as pf  # noqa: E402
    XApp = None
else:
    try:  # Symbol neben der Uhr unter Cinnamon/MATE/Xfce; sonst Gtk.StatusIcon
        gi.require_version("XApp", "1.0")
        from gi.repository import XApp  # noqa: E402
    except (ValueError, ImportError):
        XApp = None

VERSION = "1.6.0"
HOME = os.path.expanduser("~")
GEFROREN = getattr(sys, "frozen", False)  # mit PyInstaller gebaut (.exe / .app)
PROGRAMM = sys.executable if GEFROREN else os.path.abspath(__file__)
PROGRAMM_ORDNER = os.path.dirname(PROGRAMM)
RESSOURCEN = getattr(sys, "_MEIPASS", PROGRAMM_ORDNER)
if IST_WINDOWS:
    STARTBEFEHL = f'"{PROGRAMM}"' if GEFROREN else f'"{sys.executable}" "{PROGRAMM}"'
elif IST_MAC:
    STARTBEFEHL = PROGRAMM
else:
    STARTBEFEHL = os.environ.get("APPIMAGE") or os.environ.get("SPEECHER_START") or PROGRAMM
APP_SYMBOL = os.path.join(RESSOURCEN, "speecher.svg")
TESTAUFNAHME = os.path.join(RESSOURCEN, "jfk.wav")  # 11 s, Beispiel aus whisper.cpp
TESTAUFNAHME_SEKUNDEN = 11


def _finde_whisper():
    name = "whisper-cli.exe" if IST_WINDOWS else "whisper-cli"
    for p in (os.environ.get("SPEECHER_WHISPER"),
              os.path.join(RESSOURCEN, "whisper", name),
              os.path.join(PROGRAMM_ORDNER, "whisper", name),
              shutil.which("whisper-cli")):
        if p and os.path.isfile(p) and (IST_WINDOWS or os.access(p, os.X_OK)):
            return p
    return "whisper-cli"


WHISPER_CLI = _finde_whisper()
RATE = 16000
THREADS = str(max(2, min(12, (os.cpu_count() or 4) - 2)))

if IST_WINDOWS:
    KONFIG_ORDNER = os.path.join(os.environ.get("APPDATA", HOME), "Speecher")
    DATENORDNER = os.path.join(os.environ.get("LOCALAPPDATA", HOME), "Speecher")
elif IST_MAC:
    KONFIG_ORDNER = DATENORDNER = os.path.join(HOME, "Library/Application Support/Speecher")
else:
    KONFIG_ORDNER = os.path.join(HOME, ".config/speecher")
    DATENORDNER = os.path.join(HOME, ".local/share/speecher")
KONFIG = os.path.join(KONFIG_ORDNER, "einstellungen.json")
VERLAUF = os.path.join(DATENORDNER, "verlauf.txt")
MESSUNGEN = os.path.join(DATENORDNER, "messungen.json")
MODELL_ORDNER = [os.path.join(DATENORDNER, "modelle")]
PORTDATEI = os.path.join(DATENORDNER, "instanz.port")  # Windows und macOS
SPERRDATEI = os.path.join(DATENORDNER, "instanz.lock")  # nur macOS
AUTOSTART = os.path.join(HOME, ".config/autostart/speecher.desktop")
PIDDATEI = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "speecher.pid")
# frühere Namen (App hieß bis Version 1.4.2 „Diktat“): werden beim Start übernommen
ALT_KONFIG_ORDNER = os.path.join(HOME, ".config/diktat")
ALT_DATENORDNER = os.path.join(HOME, ".local/share/diktat")
ALT_AUTOSTART = os.path.join(HOME, ".config/autostart/diktat.desktop")
ALT_PIDDATEI = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "diktat.pid")
KB_SCHEMA_PFAD = "/org/cinnamon/desktop/keybindings/custom-keybindings/"

# Größe und SHA256 laut HuggingFace (ggerganov/whisper.cpp), abgefragt am 16.12.2026.
# Parameter und Tempo laut README von openai/whisper (Tempo gemessen auf einer
# A100-Grafikkarte mit englischer Sprache, relativ zu Large).
MODELLE = [
    {
        "datei": "ggml-base.bin", "name": "Base", "groesse": 147951465,
        "sha": "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe",
        "parameter": "74 Mio.", "tempo": "ca. 7× so schnell wie Large",
        "text": "Das kleinste Modell in dieser Liste. Lädt schnell und braucht wenig "
                "Arbeitsspeicher. Macht bei schwieriger Aussprache, Fachwörtern und "
                "Namen eher Fehler als die größeren Modelle.",
        "geeignet": "Ältere oder schwache PCs, kurze Notizen, wenn Tempo wichtiger ist "
                    "als jedes einzelne Wort.",
    },
    {
        "datei": "ggml-small.bin", "name": "Small", "groesse": 487601967,
        "sha": "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b",
        "parameter": "244 Mio.", "tempo": "ca. 4× so schnell wie Large",
        "text": "Der Mittelweg aus Tempo und Genauigkeit. Läuft auf normalen PCs "
                "ohne Grafikkarte flüssig.",
        "geeignet": "Alltag: E-Mails, Chat-Nachrichten, Notizen, Suchanfragen.",
    },
    {
        "datei": "ggml-large-v3-turbo-q5_0.bin", "name": "Large v3 Turbo (komprimiert)",
        "groesse": 574041195,
        "sha": "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
        "parameter": "809 Mio.", "tempo": "Turbo: ca. 8× so schnell wie Large",
        "text": "Das Turbo-Modell, auf 5 Bit verkleinert (Quantisierung). Laut "
                "whisper.cpp brauchen solche Modelle weniger Arbeitsspeicher und "
                "Platz und können je nach Hardware schneller laufen. Die Datei ist "
                "kaum größer als Small.",
        "geeignet": "Wenn du die Erkennung eines großen Modells willst, aber wenig "
                    "Speicherplatz oder Arbeitsspeicher hast.",
    },
    {
        "datei": "ggml-medium.bin", "name": "Medium", "groesse": 1533763059,
        "sha": "6c14d5adee5f86394037b4e4e8b59f1673b6cee10e3cf0b11bbdbee79c156208",
        "parameter": "769 Mio.", "tempo": "ca. 2× so schnell wie Large",
        "text": "Das größere Modell der klassischen Reihe. Deutlich langsamer als "
                "Small und Turbo.",
        "geeignet": "Längere Texte und Fachbegriffe, wenn Small zu viele Fehler macht "
                    "und die Wartezeit keine Rolle spielt.",
    },
    {
        "datei": "ggml-large-v3-turbo.bin", "name": "Large v3 Turbo", "groesse": 1624555275,
        "sha": "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69",
        "parameter": "809 Mio.", "tempo": "ca. 8× so schnell wie Large",
        "text": "Laut OpenAI eine optimierte Version des großen Modells Large v3: "
                "viel schneller, bei nur geringem Verlust an Genauigkeit.",
        "geeignet": "Möglichst genaue Erkennung, wenn der PC genug Leistung und "
                    "Arbeitsspeicher hat.",
    },
]
SPRACHEN = [("de", "Deutsch"), ("en", "Englisch"), ("auto", "Automatisch erkennen")]
WELLENFORMEN = [("linien", "Feine Linien"), ("balken", "Balken"),
                ("punkte", "Punkte"), ("kurve", "Weiche Kurve"),
                ("schwingung", "Schwingung"), ("mehrfach", "Mehrfachwelle"),
                ("equalizer", "Equalizer"), ("spiegel", "Spiegelung")]
FARBVORLAGEN = ["#ff6b6b", "#ff9f43", "#feca57", "#1dd1a1", "#48dbfb",
                "#54a0ff", "#a78bfa", "#f368e0"]

STANDARD = {
    # Vorgaben je System: Windows Strg+Alt+Leertaste, macOS Ctrl+Option+D
    "tastenkuerzel": ("<Control><Alt>space" if IST_WINDOWS else
                      "<Control><Alt>d" if IST_MAC else "<Super><Shift>d"),
    "mikrofon": "",
    "modell": "ggml-small.bin",
    "sprache": "de",
    "einfuegen": True,
    "ausblenden_nach_einfuegen": False,
    "autostart": True,
    "position": None,
    "farbe": "#ff6b6b",
    "wellenform": "linien",
    "design": "dunkel",
    "deckkraft": 0.95,
    "groesse": 1.0,
    "pillenform": "kapsel",
    "wellenbreite": 186,
    "wellenbewegung": "live",
    "strichbreite": 1.0,
}

WELLENBREITE_MIN, WELLENBREITE_MAX = 80, 260
# Abstand der Welle bei Aufnahme: links vom Aufnahmepunkt, rechts von der Zeit
WELLE_LINKS, WELLE_RECHTS = 60, 100
WELLENBEWEGUNGEN = [("live", "Live"), ("laufend", "Laufend")]
# Tonhöhenbereiche der Stimme (Hz): tiefe in der Mitte der Welle, hohe außen
BAENDER_HZ = (160, 260, 400, 600, 900, 1350, 2000, 3000)

PILLENFORMEN = [("kapsel", "Kapsel"), ("abgerundet", "Abgerundet"),
                ("eckig", "Eckig"), ("schraeg", "Schräg")]
GROESSE_MIN, GROESSE_MAX = 0.7, 1.6

TERMINALS = ("terminal", "konsole", "xterm", "kitty", "alacritty", "tilix",
             "terminator", "wezterm", "urxvt", "guake", "yakuake", "foot")
ZUSATZTASTEN = {"Shift", "Control", "Alt", "Super", "Meta", "Hyper", "Caps", "Num", "Mode"}

BREITE, HOEHE = 320, 48
N_WELLE = 56


# ======================================================================
# Hilfsfunktionen
# ======================================================================
def lade_json(pfad, standard):
    try:
        with open(pfad, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return standard


def schreibe_json(pfad, daten):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    tmp = pfad + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(daten, f, indent=2, ensure_ascii=False)
    os.replace(tmp, pfad)


def lade_konfig():
    k = dict(STANDARD)
    k.update(lade_json(KONFIG, {}))
    return k


def speichere_konfig(k):
    schreibe_json(KONFIG, k)


def modell_pfad(datei):
    for ordner in MODELL_ORDNER:
        p = os.path.join(ordner, datei)
        if os.path.isfile(p):
            return p
    return None


def mb(b):
    return f"{b / 1e9:.1f} GB".replace(".", ",") if b >= 1e9 else f"{b / 1e6:.0f} MB"


def run(cmd, timeout=5):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def whisper_aufruf(modell, wav, sprache, timeout=900):
    """whisper-cli starten. Unter Windows ohne Konsolenfenster und mit kurzen
    Pfaden (whisper-cli kann sonst Pfade mit Umlauten nicht öffnen)."""
    extra = {}
    if IST_WINDOWS:
        modell, wav = pf.kurzer_pfad(modell), pf.kurzer_pfad(wav)
        extra["creationflags"] = pf.CREATE_NO_WINDOW
    return subprocess.run([WHISPER_CLI, "-m", modell, "-f", wav, "-l", sprache,
                           "-t", THREADS, "-nt", "-np"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, **extra)


def ssl_kontext():
    """Zertifikate aus certifi, falls vorhanden (in der Windows-.exe gibt es
    sonst keine Liste vertrauenswürdiger Zertifikate)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def mikrofone():
    if EIGENE_TASTE:
        return pf.mikrofone()
    try:
        daten = json.loads(run(["pactl", "-f", "json", "list", "sources"]) or "[]")
    except ValueError:
        return []
    return [(s["name"], s.get("description", s["name"])) for s in daten
            if ".monitor" not in s["name"]]


_TASTENNAMEN = {
    "space": "Leertaste", "Return": "Eingabe", "Tab": "Tab", "BackSpace": "Rücktaste",
    "Escape": "Esc", "Delete": "Entf", "Insert": "Einfg", "Home": "Pos1", "End": "Ende",
    "Page_Up": "Bild auf", "Prior": "Bild auf", "Page_Down": "Bild ab", "Next": "Bild ab",
    "Left": "Links", "Right": "Rechts", "Up": "Hoch", "Down": "Runter", "Pause": "Pause",
    "Print": "Druck", "Menu": "Menü", "Scroll_Lock": "Rollen",
}


def kuerzel_text(accel):
    key, mods = Gtk.accelerator_parse(accel)
    if not key:
        return accel
    if not EIGENE_TASTE:
        return Gtk.accelerator_get_label(key, mods)
    # Windows/macOS: in Worten statt Sonderzeichen (die Mac-Zeichen ⌃⌥ fehlen in
    # der Schrift der Pille und erschienen dort als Kästchen)
    m = Gdk.ModifierType
    befehl = m.META_MASK | m.SUPER_MASK | (m.MOD2_MASK if IST_MAC else 0)
    teile = [name for maske, name in (
        (m.CONTROL_MASK, "Ctrl" if IST_MAC else "Strg"),
        (m.MOD1_MASK, "Option" if IST_MAC else "Alt"),
        (m.SHIFT_MASK, "Umschalt"),
        (befehl, "Cmd" if IST_MAC else "Win")) if mods & maske]
    name = Gdk.keyval_name(key) or ""
    u = Gdk.keyval_to_unicode(key)
    taste = _TASTENNAMEN.get(name) or (chr(u).upper() if u and chr(u).isprintable()
                                       and not chr(u).isspace() else name)
    return "+".join(teile + [taste])


# ---------------- Farben und Design ----------------
def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgb_hex(r, g, b):
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(v * 255))) for v in (r, g, b)))


def mische(a, b, t):
    return tuple(x * (1 - t) + y * t for x, y in zip(a, b))


def farbton_drehen(rgb, grad):
    h, l, s = colorsys.rgb_to_hls(*rgb)
    return colorsys.hls_to_rgb((h + grad / 360) % 1, l, s)


def helligkeit(rgb):
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def ist_dunkel(k):
    if k.get("design") == "auto":
        if IST_WINDOWS:
            return pf.apps_dunkel()
        if IST_MAC:
            return pf.ist_dunkel()
        thema = run(["gsettings", "get", "org.cinnamon.desktop.interface", "gtk-theme"]).lower()
        return "dark" in thema
    return k.get("design", "dunkel") != "hell"


PALETTE = {
    True: {  # dunkel
        "bg1": (0.15, 0.16, 0.19), "bg2": (0.09, 0.10, 0.12), "text": (0.86, 0.88, 0.92),
        "dim": (0.60, 0.63, 0.70), "kreis": (1, 1, 1, 0.07), "x": (0.85, 0.87, 0.90),
        "hover": (1, 1, 1, 0.10), "fertig": (0.45, 0.84, 0.58), "fehler": (1.0, 0.62, 0.40),
        "arbeit": (0.98, 0.76, 0.36),
    },
    False: {  # hell
        "bg1": (0.995, 0.995, 1.0), "bg2": (0.93, 0.94, 0.96), "text": (0.16, 0.18, 0.22),
        "dim": (0.40, 0.43, 0.50), "kreis": (0, 0, 0, 0.06), "x": (0.25, 0.27, 0.32),
        "hover": (0, 0, 0, 0.08), "fertig": (0.16, 0.60, 0.34), "fehler": (0.86, 0.42, 0.12),
        "arbeit": (0.85, 0.58, 0.10),
    },
}


# ---------------- Wellen zeichnen (Pille und Vorschau) ----------------
def neu_abtasten(werte, n):
    if len(werte) == n:
        return list(werte)
    out = []
    for i in range(n):
        a = int(i * len(werte) / n)
        b = max(a + 1, int((i + 1) * len(werte) / n))
        stueck = werte[a:b]
        out.append(sum(stueck) / len(stueck))
    return out


def zeichne_welle(cr, stil, links, rechts, mitte, maxh, werte, farbe, dicke=1.0, phase=0.0):
    """Welle zeichnen. dicke = Breite der Striche (0.3 bis 1.0), phase = Zeit für Bewegung."""
    def rand_alpha(t):
        return 0.25 + 0.75 * math.sin(math.pi * t) ** 0.6

    def stab(x, y, w, h):
        r = w / 2
        cr.new_sub_path()
        cr.arc(x + r, y + r, r, math.pi, 0)
        cr.arc(x + r, y + h - r, r, 0, math.pi)
        cr.close_path()

    dicke = max(0.3, min(1.0, dicke))
    breite = rechts - links
    if stil == "balken":
        w = neu_abtasten(werte, max(6, round(breite / 12.8)))
        schritt = breite / len(w)
        bb = schritt * 0.58 * dicke
        for i, v in enumerate(w):
            h = max(bb, v * maxh)
            x = links + i * schritt + (schritt - bb) / 2
            cr.set_source_rgba(*farbe, rand_alpha(i / (len(w) - 1)))
            stab(x, mitte - h / 2, bb, h)
            cr.fill()
    elif stil == "punkte":
        w = neu_abtasten(werte, max(10, round(breite / 7.7)))
        schritt = breite / len(w)
        rp = 0.6 + 0.95 * dicke
        for i, v in enumerate(w):
            x = links + i * schritt + schritt / 2
            stufen = 1 + int(round(v * 4))
            cr.set_source_rgba(*farbe, rand_alpha(i / (len(w) - 1)))
            for st in range(stufen):
                for vz in ((0,) if st == 0 else (-1, 1)):
                    cr.arc(x, mitte + vz * st * 4.6, rp, 0, 2 * math.pi)
                    cr.fill()
    elif stil == "kurve":
        w = neu_abtasten(werte, max(10, round(breite / 8.2)))
        n = len(w)
        pkt = [(links + i * breite / (n - 1), max(0.6, v * maxh / 2)) for i, v in enumerate(w)]

        def pfad(vz):
            cr.move_to(pkt[0][0], mitte + vz * pkt[0][1])
            for i in range(n - 1):
                p0 = pkt[max(0, i - 1)]
                p1, p2 = pkt[i], pkt[i + 1]
                p3 = pkt[min(n - 1, i + 2)]
                c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
                c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
                cr.curve_to(c1[0], mitte + vz * c1[1], c2[0], mitte + vz * c2[1],
                            p2[0], mitte + vz * p2[1])

        verlauf = cairo.LinearGradient(links, 0, rechts, 0)
        for t, a in ((0, 0.0), (0.15, 0.35), (0.5, 0.45), (0.85, 0.35), (1, 0.0)):
            verlauf.add_color_stop_rgba(t, *farbe, a)
        pfad(-1)
        for x, h in reversed(pkt):
            cr.line_to(x, mitte + h)
        cr.close_path()
        cr.set_source(verlauf)
        cr.fill()
        linie = cairo.LinearGradient(links, 0, rechts, 0)
        for t, a in ((0, 0.15), (0.2, 0.95), (0.8, 0.95), (1, 0.15)):
            linie.add_color_stop_rgba(t, *farbe, a)
        cr.set_source(linie)
        cr.set_line_width(0.5 + 1.0 * dicke)
        for vz in (-1, 1):
            cr.new_path()
            pfad(vz)
            cr.stroke()
    elif stil in ("schwingung", "mehrfach"):
        # eine (oder drei überlagerte) schwingende Linien, Ausschlag = Lautstärke an der Stelle
        n = 90
        roh = neu_abtasten(werte, min(len(werte), 24))
        k = 2
        glatt = [sum(roh[max(0, j - k):j + k + 1]) / len(roh[max(0, j - k):j + k + 1])
                 for j in range(len(roh))]
        # weich auf n Punkte verteilen (Kosinus-Übergang zwischen den Stützwerten)
        w = []
        for i in range(n):
            pos = i / (n - 1) * (len(glatt) - 1)
            j = int(pos)
            t = pos - j
            t = (1 - math.cos(math.pi * t)) / 2
            w.append(glatt[j] * (1 - t) + glatt[min(len(glatt) - 1, j + 1)] * t)
        if stil == "schwingung":
            spuren = ((2.6, 7.0, 1.0, 0.95),)
        else:
            spuren = ((2.0, 5.0, 1.0, 0.85), (3.1, -6.5, 0.75, 0.55), (4.3, 8.5, 0.55, 0.4))
        for freq, tempo, anteil, alpha in spuren:
            verlauf = cairo.LinearGradient(links, 0, rechts, 0)
            for t, a in ((0, 0.0), (0.12, alpha), (0.88, alpha), (1, 0.0)):
                verlauf.add_color_stop_rgba(t, *farbe, a)
            cr.new_path()
            for i in range(n):
                t = i / (n - 1)
                huelle = math.sin(math.pi * t) ** 0.8
                amp = max(0.04, w[i]) * maxh / 2 * anteil * huelle
                y = mitte + amp * math.sin(t * math.pi * 2 * freq + phase * tempo)
                x = links + t * breite
                if i == 0:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
            cr.set_source(verlauf)
            cr.set_line_width((0.6 + 1.4 * dicke) * (1.0 if anteil == 1.0 else 0.8))
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.stroke()
    elif stil == "equalizer":
        # Säulen aus kleinen Kästchen, von der Mitte nach oben und unten
        w = neu_abtasten(werte, max(6, round(breite / 10)))
        schritt = breite / len(w)
        kb = schritt * 0.62 * dicke
        kh, luecke = 2.6, 1.6
        stufen_max = int((maxh / 2) // (kh + luecke))
        for i, v in enumerate(w):
            x = links + i * schritt + (schritt - kb) / 2
            stufen = max(1, int(round(v * stufen_max)))
            basis = rand_alpha(i / (len(w) - 1))
            for st in range(stufen):
                hell = 1.0 - 0.45 * st / max(1, stufen_max)
                cr.set_source_rgba(*farbe, basis * hell)
                for vz in (-1, 1):
                    y = mitte + vz * (luecke / 2 + st * (kh + luecke)) - (kh if vz < 0 else 0)
                    cr.rectangle(x, y, kb, kh)
                    cr.fill()
    elif stil == "spiegel":
        # Stäbe wachsen nach oben, darunter eine schwache Spiegelung
        w = neu_abtasten(werte, max(6, round(breite / 9)))
        schritt = breite / len(w)
        bb = schritt * 0.55 * dicke
        grund = mitte + maxh * 0.2
        for i, v in enumerate(w):
            x = links + i * schritt + (schritt - bb) / 2
            h = max(bb, v * maxh * 0.68)
            a = rand_alpha(i / (len(w) - 1))
            cr.set_source_rgba(*farbe, a)
            stab(x, grund - h, bb, h)
            cr.fill()
            sp = h * 0.42
            verlauf = cairo.LinearGradient(0, grund + 1.5, 0, grund + 1.5 + sp)
            verlauf.add_color_stop_rgba(0, *farbe, a * 0.35)
            verlauf.add_color_stop_rgba(1, *farbe, 0.0)
            cr.set_source(verlauf)
            cr.rectangle(x, grund + 1.5, bb, sp)
            cr.fill()
    else:  # linien
        werte = neu_abtasten(werte, max(16, min(len(werte), round(breite / 4.1))))
        schritt = breite / len(werte)
        cr.set_line_width(0.5 + 1.1 * dicke)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for i, v in enumerate(werte):
            h = max(1.2, v * maxh)
            x = links + i * schritt + schritt / 2
            cr.set_source_rgba(*farbe, rand_alpha(i / (len(werte) - 1)))
            cr.move_to(x, mitte - h / 2)
            cr.line_to(x, mitte + h / 2)
            cr.stroke()


def vorschau_werte(phase, n=N_WELLE, arbeit=False):
    werte = []
    for i in range(n):
        t = i / (n - 1)
        huelle = math.sin(math.pi * t) ** 0.7
        if arbeit:
            werte.append(huelle * (0.18 + 0.42 * (0.5 + 0.5 * math.sin(phase * 9 - i * 0.32))))
        else:
            v = (0.5 + 0.5 * math.sin(phase * 3.1 + i * 0.37)) * \
                (0.5 + 0.5 * math.sin(phase * 1.7 - i * 0.11))
            werte.append(0.08 + 0.85 * huelle * v)
    return werte


# ---------------- Cinnamon-Tastenkürzel ----------------
def _custom_liste():
    raw = run(["gsettings", "get", "org.cinnamon.desktop.keybindings", "custom-list"])
    try:
        return json.loads(raw.replace("'", '"')) if raw.startswith("[") else []
    except ValueError:
        return []


def eigener_kuerzel_eintrag():
    """Eigener Eintrag: Name beginnt mit „Speecher:“ (oder früher „Diktat:“),
    oder der Befehl ruft speecher.py / diktat.py auf."""
    for name in _custom_liste():
        titel = run(["dconf", "read", f"{KB_SCHEMA_PFAD}{name}/name"])
        befehl = run(["dconf", "read", f"{KB_SCHEMA_PFAD}{name}/command"])
        if titel.startswith(("'Speecher:", "'Diktat:")) or \
                any(t in befehl for t in ("speecher.py", "diktat.py")):
            return name
    return None


def kuerzel_befehl():
    if EIGENE_TASTE:
        return _befehl_text()
    name = eigener_kuerzel_eintrag()
    return run(["dconf", "read", f"{KB_SCHEMA_PFAD}{name}/command"]) if name else ""


def _befehl_text():
    b = f'"{STARTBEFEHL}"' if " " in STARTBEFEHL else STARTBEFEHL
    return "'" + (b + " --umschalten").replace("'", "\\'") + "'"


def aktuelles_kuerzel():
    if EIGENE_TASTE:
        return _WIN_KUERZEL
    name = eigener_kuerzel_eintrag()
    if not name:
        return None
    raw = run(["dconf", "read", f"{KB_SCHEMA_PFAD}{name}/binding"])
    try:
        werte = json.loads(raw.replace("'", '"'))
        return werte[0] if werte else None
    except (ValueError, IndexError):
        return None


def setze_kuerzel(accel):
    if EIGENE_TASTE:
        return _win_setze_kuerzel(accel)
    name = eigener_kuerzel_eintrag()
    liste = _custom_liste()
    if not name:
        i = 0
        while f"custom{i}" in liste:
            i += 1
        name = f"custom{i}"
        liste.append(name)
    p = f"{KB_SCHEMA_PFAD}{name}/"
    subprocess.run(["dconf", "write", p + "name", "'Speecher: Aufnahme starten / stoppen'"])
    subprocess.run(["dconf", "write", p + "command", _befehl_text()])
    subprocess.run(["dconf", "write", p + "binding", f"['{accel}']"])
    # Cinnamon liest eigene Kürzel nur neu ein, wenn sich die Liste ändert
    ohne = [n for n in liste if n != name]
    for eintraege in (ohne, liste):
        subprocess.run(["gsettings", "set", "org.cinnamon.desktop.keybindings", "custom-list",
                        "[" + ", ".join(f"'{n}'" for n in eintraege) + "]"])
        time.sleep(0.3)


def kuerzel_konflikt(accel):
    if EIGENE_TASTE:
        return _win_kuerzel_konflikt(accel)
    key, mods = Gtk.accelerator_parse(accel)
    eigen = eigener_kuerzel_eintrag()
    for name in _custom_liste():
        if name == eigen:
            continue
        raw = run(["dconf", "read", f"{KB_SCHEMA_PFAD}{name}/binding"])
        try:
            for b in json.loads(raw.replace("'", '"')):
                if Gtk.accelerator_parse(b) == (key, mods):
                    return run(["dconf", "read", f"{KB_SCHEMA_PFAD}{name}/name"]).strip("'")
        except ValueError:
            pass
    for zeile in run(["gsettings", "list-recursively"], timeout=10).splitlines():
        teile = zeile.split(" ", 2)
        if len(teile) == 3 and "keybindings" in teile[0] and "<" in teile[2]:
            try:
                for b in json.loads(teile[2].replace("'", '"')):
                    if b and Gtk.accelerator_parse(b) == (key, mods):
                        return teile[1]
            except ValueError:
                pass
    return None


# ---------------- eigene Tastenkürzel (Windows: RegisterHotKey, macOS: Carbon) ----------------
# Unter Windows und macOS meldet Speecher die Tastenkombination selbst beim System an.
# Die Funktionen oben verzweigen hierher.
_WIN_TASTE = None      # pf.GlobaleTaste, wird in App angelegt
_WIN_KUERZEL = None    # zurzeit angemeldete Kombination (GTK-Schreibweise)


def win_tasten(accel):
    key, mods = Gtk.accelerator_parse(accel)
    if not key:
        return 0, 0
    m = Gdk.ModifierType
    if IST_MAC:
        code = None
        ok, eintraege = Gdk.Keymap.get_for_display(Gdk.Display.get_default()) \
            .get_entries_for_keyval(key)
        if ok and eintraege:
            code = eintraege[0].keycode
        return pf.tasten_code(Gdk.keyval_name(key) or "", code,
                              bool(mods & m.CONTROL_MASK), bool(mods & m.SHIFT_MASK),
                              bool(mods & m.MOD1_MASK),
                              bool(mods & (m.META_MASK | m.SUPER_MASK | m.MOD2_MASK)))
    u = Gdk.keyval_to_unicode(key)
    return pf.tasten_code(Gdk.keyval_name(key) or "", chr(u) if u else "",
                           bool(mods & m.CONTROL_MASK), bool(mods & m.SHIFT_MASK),
                           bool(mods & m.MOD1_MASK), bool(mods & m.SUPER_MASK))


def _win_setze_kuerzel(accel):
    global _WIN_KUERZEL
    _WIN_KUERZEL = accel if _WIN_TASTE and _WIN_TASTE.setzen(*win_tasten(accel)) else None
    return _WIN_KUERZEL is not None


def _win_kuerzel_konflikt(accel):
    mods, vk = win_tasten(accel)
    if vk is None or (IST_WINDOWS and not vk):
        return "nicht unterstützte Taste"
    if accel == _WIN_KUERZEL and _WIN_TASTE and _WIN_TASTE.thread:
        return None
    return None if pf.kuerzel_frei(mods, vk) else "das System oder ein anderes Programm"


def kuerzel_pausieren(an):
    """Während eine neue Kombination aufgenommen wird, darf die alte unter
    Windows nicht angemeldet sein, sonst kommt sie im Fenster nicht an."""
    if EIGENE_TASTE and _WIN_TASTE:
        if an:
            _WIN_TASTE.stoppen()
        elif _WIN_KUERZEL:
            _WIN_TASTE.setzen(*win_tasten(_WIN_KUERZEL))


def setze_autostart(an):
    if IST_WINDOWS:
        pf.setze_autostart(an, f"{STARTBEFEHL} --hintergrund")
        return
    if IST_MAC:
        pf.setze_autostart(an and GEFROREN, PROGRAMM)
        return
    try:
        os.remove(ALT_AUTOSTART)
    except OSError:
        pass
    if an:
        os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
        with open(AUTOSTART, "w", encoding="utf-8") as f:
            f.write("[Desktop Entry]\nType=Application\nName=Speecher\n"
                    "Comment=Lokales Diktieren mit Symbol neben der Uhr\n"
                    f"Exec=\"{STARTBEFEHL}\" --hintergrund\nIcon=audio-input-microphone\n"
                    "Terminal=false\nX-GNOME-Autostart-enabled=true\n")
    else:
        try:
            os.remove(AUTOSTART)
        except OSError:
            pass


def umzug_von_diktat():
    """Eine noch laufende alte „Diktat“-Instanz beenden, dann ihre Daten übernehmen."""
    if EIGENE_TASTE:
        return
    try:
        with open(ALT_PIDDATEI) as f:
            pid = int(f.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"diktat.py" in f.read():
                os.kill(pid, signal.SIGTERM)
                for _ in range(30):
                    if not os.path.exists(f"/proc/{pid}"):
                        break
                    time.sleep(0.1)
    except (OSError, ValueError):
        pass
    try:
        if not os.path.exists(KONFIG_ORDNER) and os.path.isdir(ALT_KONFIG_ORDNER):
            shutil.copytree(ALT_KONFIG_ORDNER, KONFIG_ORDNER)
        if not os.path.exists(DATENORDNER) and os.path.isdir(ALT_DATENORDNER):
            os.rename(ALT_DATENORDNER, DATENORDNER)  # verschieben: Modelle nicht doppelt
    except OSError as fehler:
        print(f"Übernahme der alten Daten fehlgeschlagen: {fehler}", file=sys.stderr)


def laufende_instanz():
    try:
        with open(PIDDATEI) as f:
            pid = int(f.read().strip())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"speecher.py" in f.read():
                return pid
    except (OSError, ValueError):
        pass
    return None


def _db_zu_wert(db, unten, oben):
    return max(0.0, min(1.0, (db - unten) / (oben - unten)))


def pegel(daten):
    """Lautstärke 0..1 in Dezibel: auch leise Sprache gibt deutlichen Ausschlag."""
    a = array.array("h")
    a.frombytes(daten[: len(daten) - len(daten) % 2])
    if not a:
        return 0.0
    rms = math.sqrt(sum(x * x for x in a) / len(a)) / 32768.0
    return _db_zu_wert(20 * math.log10(max(rms, 1e-7)), -58.0, -16.0)


def baender_pegel(daten):
    """Stärke der Tonhöhenbereiche BAENDER_HZ (Goertzel), je 0..1."""
    a = array.array("h")
    a.frombytes(daten[: len(daten) - len(daten) % 2])
    n = len(a)
    if not n:
        return [0.0] * len(BAENDER_HZ)
    werte = []
    for hz in BAENDER_HZ:
        c = 2 * math.cos(2 * math.pi * hz / RATE)
        s1 = s2 = 0.0
        for x in a:
            s1, s2 = x + c * s1 - s2, s1
        leistung = max(0.0, s1 * s1 + s2 * s2 - c * s1 * s2)
        amp = 2 * math.sqrt(leistung) / n / 32768.0
        werte.append(_db_zu_wert(20 * math.log10(max(amp, 1e-7)), -68.0, -24.0))
    return werte


def kapsel(cr, x, y, w, h):
    r = h / 2
    cr.new_sub_path()
    cr.arc(x + r, y + r, r, math.pi / 2, 3 * math.pi / 2)
    cr.arc(x + w - r, y + r, r, -math.pi / 2, math.pi / 2)
    cr.close_path()


def abgerundet(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _ecken_runden(cr, punkte, r):
    """Geschlossenes Vieleck mit abgerundeten Ecken zeichnen."""
    n = len(punkte)
    cr.new_sub_path()
    for i in range(n):
        px, py = punkte[i - 1]
        cx, cy = punkte[i]
        nx, ny = punkte[(i + 1) % n]
        l1 = math.hypot(cx - px, cy - py) or 1
        l2 = math.hypot(nx - cx, ny - cy) or 1
        a = (cx + (px - cx) * r / l1, cy + (py - cy) * r / l1)
        b = (cx + (nx - cx) * r / l2, cy + (ny - cy) * r / l2)
        if i == 0:
            cr.move_to(*a)
        else:
            cr.line_to(*a)
        cr.curve_to(cx, cy, cx, cy, *b)
    cr.close_path()


def pillen_pfad(cr, form, x, y, w, h):
    """Umriss der Pille in der gewählten Form."""
    if form == "abgerundet":
        abgerundet(cr, x, y, w, h, h * 0.3)
    elif form == "eckig":
        abgerundet(cr, x, y, w, h, h * 0.1)
    elif form == "schraeg":
        s = h * 0.22
        _ecken_runden(cr, [(x + s, y), (x + w, y), (x + w - s, y + h), (x, y + h)], h * 0.18)
    else:
        kapsel(cr, x, y, w, h)


# ======================================================================
# Pille
# ======================================================================
class Pille:
    def __init__(self, app):
        self.app = app
        self.zustand = "bereit"
        self.meldung = ""
        self.proc = None
        self.audio = bytearray()
        self.welle = [0.0] * N_WELLE
        self.roh_pegel = 0.0
        self.glatt = 0.0
        self.roh_baender = [0.0] * len(BAENDER_HZ)
        self.baender = [0.0] * len(BAENDER_HZ)
        self.spitze = 0.5
        self.start_zeit = 0.0
        self.phase = 0.0
        self.anim_id = None
        self.zurueck_id = None
        self.ziehen = None
        self.gezogen = False
        self.ueber_x = False

        w = Gtk.Window(type=Gtk.WindowType.POPUP)
        w.set_app_paintable(True)
        visual = w.get_screen().get_rgba_visual()
        if visual:
            w.set_visual(visual)
        w.set_keep_above(True)
        w.set_accept_focus(False)
        w.set_focus_on_map(False)
        w.set_skip_taskbar_hint(True)
        w.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                     | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        w.connect("draw", self.zeichnen)
        w.connect("button-press-event", self.maus_runter)
        w.connect("motion-notify-event", self.maus_bewegt)
        w.connect("button-release-event", self.maus_hoch)
        w.connect("leave-notify-event", self.maus_weg)
        self.fenster = w
        self.groesse_anpassen()

    # ---------------- Sichtbarkeit ----------------
    def sichtbar(self):
        return self.fenster.get_visible()

    def faktor(self):
        try:
            f = float(self.app.konfig.get("groesse", 1.0))
        except (TypeError, ValueError):
            f = 1.0
        return max(GROESSE_MIN, min(GROESSE_MAX, f))

    def wellenbreite(self):
        try:
            w = int(self.app.konfig.get("wellenbreite", STANDARD["wellenbreite"]))
        except (TypeError, ValueError):
            w = STANDARD["wellenbreite"]
        return max(WELLENBREITE_MIN, min(WELLENBREITE_MAX, w))

    def bb(self):
        """Breite der Pille ohne Vergrößerung: Mikrofon + Welle + Zeit + Kreuz."""
        return WELLE_LINKS + self.wellenbreite() + WELLE_RECHTS

    def masse(self):
        f = self.faktor()
        return round(self.bb() * f), round(HOEHE * f)

    def groesse_anpassen(self):
        """Fenstergröße an die eingestellte Größe angleichen."""
        b, h = self.masse()
        self.fenster.set_size_request(b, h)
        self.fenster.resize(b, h)
        self.fenster.queue_draw()

    def zeigen(self):
        if not self.sichtbar():
            pos = self._gespeicherte_position()
            if pos:
                self.fenster.move(*pos)
            else:
                anz = Gdk.Display.get_default()
                _, x, y = anz.get_default_seat().get_pointer().get_position()
                g = anz.get_monitor_at_point(x, y).get_geometry()
                b, h = self.masse()
                self.fenster.move(g.x + (g.width - b) // 2, g.y + g.height - h - 90)
            self.fenster.show()
        if not self.anim_id:
            self.anim_id = GLib.timeout_add(16, self._animieren)
        self.app.tray_aktualisieren()

    def schliessen(self):
        if self.zustand == "aufnahme":
            self._aufnahme_beenden()
        if self.zustand != "arbeitet":
            self.zustand = "bereit"
        self.fenster.hide()
        if self.anim_id:
            GLib.source_remove(self.anim_id)
            self.anim_id = None
        self.app.tray_aktualisieren()

    def _gespeicherte_position(self):
        pos = self.app.konfig.get("position")
        if not pos:
            return None
        x, y = pos
        anz = Gdk.Display.get_default()
        for i in range(anz.get_n_monitors()):
            g = anz.get_monitor(i).get_geometry()
            b, h = self.masse()
            if g.x <= x + b // 2 < g.x + g.width and g.y <= y + h // 2 < g.y + g.height:
                return x, y
        return None

    # ---------------- Maus ----------------
    def _auf_x(self, x, y):
        f = self.faktor()
        x, y = x / f, y / f
        return abs(x - (self.bb() - 22)) <= 12 and abs(y - HOEHE / 2) <= 12

    def maus_runter(self, _w, e):
        if e.button == 1:
            fx, fy = self.fenster.get_position()
            self.ziehen = (e.x_root, e.y_root, fx, fy)
            self.gezogen = False
        return True

    def maus_bewegt(self, _w, e):
        ueber = self._auf_x(e.x, e.y)
        if ueber != self.ueber_x:
            self.ueber_x = ueber
            self.fenster.queue_draw()
        if self.ziehen:
            mx, my, fx, fy = self.ziehen
            dx, dy = e.x_root - mx, e.y_root - my
            if self.gezogen or abs(dx) + abs(dy) >= 5:
                self.gezogen = True
                self.fenster.move(int(fx + dx), int(fy + dy))
        return True

    def maus_weg(self, *_):
        if self.ueber_x:
            self.ueber_x = False
            self.fenster.queue_draw()
        return True

    def maus_hoch(self, _w, e):
        if e.button != 1 or not self.ziehen:
            return True
        self.ziehen = None
        if self.gezogen:
            pos = list(self.fenster.get_position())
            self.app.konfig["position"] = pos
            gespeichert = lade_konfig()
            gespeichert["position"] = pos
            speichere_konfig(gespeichert)
        elif self._auf_x(e.x, e.y):
            self.schliessen()
        else:
            self.umschalten()
        return True

    # ---------------- Ablauf ----------------
    def umschalten(self):
        if self.zustand == "aufnahme":
            self.stoppen()
        elif self.zustand != "arbeitet":
            self.starten()

    def starten(self):
        if self.zurueck_id:
            GLib.source_remove(self.zurueck_id)
            self.zurueck_id = None
        self.audio = bytearray()
        self.welle = [0.0] * N_WELLE
        self.roh_pegel = self.glatt = 0.0
        self.roh_baender = [0.0] * len(BAENDER_HZ)
        self.baender = [0.0] * len(BAENDER_HZ)
        self.spitze = 0.5
        if EIGENE_TASTE:
            try:
                self.proc = pf.Aufnahme(self.app.konfig.get("mikrofon") or "", RATE,
                                         self._block)
                self.proc.starten()
            except OSError:
                self.proc = None
                self.zeigen()
                self._melden("fehler", "Mikrofon nicht verfügbar")
                return
            self.start_zeit = time.monotonic()
            self.zustand = "aufnahme"
            self.zeigen()
            return
        cmd = ["parec", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1",
               "--latency-msec=20"]
        if self.app.konfig.get("mikrofon"):
            cmd.append(f"--device={self.app.konfig['mikrofon']}")
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            self.zeigen()
            self._melden("fehler", "Mikrofon nicht verfügbar")
            return
        self.start_zeit = time.monotonic()
        self.zustand = "aufnahme"
        threading.Thread(target=self._lesen, args=(self.proc,), daemon=True).start()
        self.zeigen()

    def _lesen(self, proc):
        while True:
            block = proc.stdout.read(640)  # 20 ms
            if not block:
                break
            self._block(block)

    def _block(self, block):
        self.audio.extend(block)
        self.roh_pegel = pegel(block)
        self.roh_baender = baender_pegel(block)

    def _aufnahme_beenden(self):
        proc, self.proc = self.proc, None
        if proc and EIGENE_TASTE:
            proc.stoppen()
        elif proc:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()

    def stoppen(self):
        self._aufnahme_beenden()
        time.sleep(0.05)
        daten = bytes(self.audio)
        if len(daten) < RATE * 2 * 0.4:
            self._melden("fehler", "Zu kurz")
            return
        modell = modell_pfad(self.app.konfig["modell"])
        if not modell:
            self._melden("fehler", "Sprachmodell fehlt")
            self.app.einstellungen_zeigen()
            return
        self.zustand = "arbeitet"
        self.app.tray_aktualisieren()
        threading.Thread(target=self._umwandeln, args=(daten, modell), daemon=True).start()

    def _umwandeln(self, daten, modell):
        fd, pfad = tempfile.mkstemp(prefix="speecher-", suffix=".wav")
        os.close(fd)
        try:
            with wave.open(pfad, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(RATE)
                wf.writeframes(daten)
            erg = whisper_aufruf(modell, pfad, self.app.konfig["sprache"])
            if erg.returncode != 0:
                GLib.idle_add(self._fertig, None)
                return
            text = " ".join(z.strip() for z in erg.stdout.splitlines() if z.strip())
            GLib.idle_add(self._fertig, text)
        except Exception:  # noqa: BLE001
            GLib.idle_add(self._fertig, None)
        finally:
            try:
                os.remove(pfad)
            except OSError:
                pass

    def _fertig(self, text):
        if text is None:
            self._melden("fehler", "Fehler bei der Umwandlung")
            return False
        text = text.strip()
        if not text or text.startswith("[") or text.startswith("("):
            self._melden("fehler", "Nichts erkannt")
            return False
        with open(VERLAUF, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}]\n{text}\n\n")
        ablage = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        ablage.set_text(text, -1)
        ablage.store()
        if IST_MAC and self.app.konfig.get("einfuegen", True) and not pf.einfuegen_erlaubt():
            # macOS: Tastendrücke senden geht erst nach Freigabe unter „Bedienungshilfen“
            if not self.app.freigabe_gezeigt:
                self.app.freigabe_gezeigt = True
                pf.freigabe_oeffnen()
            self._melden("fertig", "In der Zwischenablage")
        elif self.app.konfig.get("einfuegen", True):
            GLib.timeout_add(120, self._einfuegen)
            self._melden("fertig", "Eingefügt")
        else:
            self._melden("fertig", "In der Zwischenablage")
        return False

    def _einfuegen(self):
        if EIGENE_TASTE:
            pf.einfuegen()
            return False
        klasse = ""
        fid = run(["xdotool", "getactivewindow"])
        if fid:
            klasse = run(["xprop", "-id", fid, "WM_CLASS"]).lower()
        taste = "ctrl+shift+v" if any(t in klasse for t in TERMINALS) else "ctrl+v"
        run(["xdotool", "key", "--clearmodifiers", taste])
        return False

    def _melden(self, zustand, text):
        self.zustand, self.meldung = zustand, text
        self.app.tray_aktualisieren()
        if self.zurueck_id:
            GLib.source_remove(self.zurueck_id)

        def zurueck():
            self.zurueck_id = None
            if self.zustand in ("fertig", "fehler"):
                if self.zustand == "fertig" and self.app.konfig.get("ausblenden_nach_einfuegen"):
                    self.schliessen()
                else:
                    self.zustand = "bereit"
                    self.app.tray_aktualisieren()
            return False

        self.zurueck_id = GLib.timeout_add(1800 if zustand == "fertig" else 2600, zurueck)

    # ---------------- Zeichnen ----------------
    def _animieren(self):
        self.phase += 0.016
        if self.zustand == "aufnahme":
            p = self.roh_pegel
            if p > self.glatt:
                self.glatt += (p - self.glatt) * 0.6
            else:
                self.glatt = self.glatt * 0.82 + p * 0.18
            # automatische Verstärkung: die lauteste Stelle der letzten Sekunden = voller Ausschlag
            self.spitze = max(self.glatt, self.spitze * 0.996, 0.45)
            laut = min(1.0, self.glatt / self.spitze)
            if self.app.konfig.get("wellenbewegung", "live") == "laufend":
                self.welle = self.welle[1:] + [laut]
            else:
                self._live_welle(laut)
        self.fenster.queue_draw()
        return True

    def _live_welle(self, laut):
        """Alle Striche reagieren gleichzeitig: Mitte = tiefe Töne, außen = hohe Töne."""
        nb = len(BAENDER_HZ)
        for j in range(nb):
            ziel = self.roh_baender[j]
            alt = self.baender[j]
            self.baender[j] = alt + (ziel - alt) * (0.55 if ziel > alt else 0.2)
        bmax = max(max(self.baender), 0.35)
        n = len(self.welle)
        neu = []
        for i in range(n):
            t = i / (n - 1)
            d = abs(t - 0.5) * 2
            pos = d * (nb - 1)
            j = int(pos)
            anteil = pos - j
            band = self.baender[j] * (1 - anteil) + self.baender[min(nb - 1, j + 1)] * anteil
            v = laut ** 0.6 * (0.7 + 0.3 * band / bmax)
            zittern = 0.8 + 0.2 * math.sin(self.phase * (6 + (i * 7) % 5) + i * 2.3)
            huelle = 0.55 + 0.45 * math.cos(d * math.pi / 2)
            ziel = min(1.0, v * zittern * huelle)
            alt = self.welle[i]
            neu.append(alt + (ziel - alt) * (0.6 if ziel > alt else 0.25))
        self.welle = neu

    def _schrift_passend(self, cr, text, max_breite, groesse, minimum=9.5):
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        while groesse > minimum:
            cr.set_font_size(groesse)
            if cr.text_extents(text).x_advance <= max_breite:
                break
            groesse -= 0.5
        return groesse

    def zeichnen(self, _w, cr):
        k = self.app.konfig
        pal = PALETTE[ist_dunkel_zwischengespeichert(k)]
        akzent = hex_rgb(k.get("farbe", "#ff6b6b"))
        deck = max(0.3, min(1.0, float(k.get("deckkraft", 0.95))))

        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        f = self.faktor()
        cr.scale(f, f)

        zfarbe = {"aufnahme": akzent, "arbeitet": akzent, "fertig": pal["fertig"],
                  "fehler": pal["fehler"]}.get(self.zustand, pal["dim"])

        BB = self.bb()
        pillen_pfad(cr, k.get("pillenform", "kapsel"), 0.5, 0.5, BB - 1, HOEHE - 1)
        verlauf = cairo.LinearGradient(0, 0, 0, HOEHE)
        verlauf.add_color_stop_rgba(0, *pal["bg1"], deck)
        verlauf.add_color_stop_rgba(1, *pal["bg2"], deck)
        cr.set_source(verlauf)
        cr.fill_preserve()
        cr.set_source_rgba(*zfarbe, 0.35 * max(0.5, deck))
        cr.set_line_width(1 / f)
        cr.stroke()

        mitte = HOEHE / 2
        self._symbol(cr, 24, mitte, zfarbe, pal)

        if self.zustand in ("aufnahme", "arbeitet"):
            links, rechts = WELLE_LINKS, BB - WELLE_RECHTS
        else:
            links, rechts = 46, BB - 44
        stil = k.get("wellenform", "linien")
        dicke = float(k.get("strichbreite", 1.0))
        if self.zustand == "aufnahme":
            zeichne_welle(cr, stil, links, rechts, mitte, HOEHE - 18, self.welle, akzent,
                          dicke, self.phase)
            s = int(time.monotonic() - self.start_zeit)
            self._text(cr, f"{s // 60}:{s % 60:02d}", BB - 78, pal["text"], 12)
        elif self.zustand == "arbeitet":
            zeichne_welle(cr, stil, links, rechts, mitte, HOEHE - 18,
                          vorschau_werte(self.phase, arbeit=True), akzent, dicke, self.phase)
        elif self.zustand == "fertig":
            gr = self._schrift_passend(cr, self.meldung, rechts - links - 24, 13)
            self._text_mit_haken(cr, self.meldung, links, rechts, zfarbe, gr)
        elif self.zustand == "fehler":
            gr = self._schrift_passend(cr, self.meldung, rechts - links, 13)
            self._text_mitte(cr, self.meldung, links, rechts, zfarbe, gr)
        else:
            hinweis = kuerzel_text(k["tastenkuerzel"]) + " oder klicken"
            gr = self._schrift_passend(cr, hinweis, rechts - links, 12, 10.5)
            cr.set_font_size(gr)
            if cr.text_extents(hinweis).x_advance > rechts - links:
                hinweis = kuerzel_text(k["tastenkuerzel"])
                gr = self._schrift_passend(cr, hinweis, rechts - links, 12)
            self._text_mitte(cr, hinweis, links, rechts, pal["dim"], gr)

        cx = BB - 22
        if self.ueber_x:
            cr.set_source_rgba(*pal["hover"])
            cr.arc(cx, mitte, 11, 0, 2 * math.pi)
            cr.fill()
        cr.set_source_rgba(*pal["x"], 0.95 if self.ueber_x else 0.55)
        cr.set_line_width(1.4)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        for dx, dy in ((4, 4), (4, -4)):
            cr.move_to(cx - dx, mitte - dy)
            cr.line_to(cx + dx, mitte + dy)
        cr.stroke()
        return False

    def _symbol(self, cr, x, y, farbe, pal):
        cr.set_source_rgba(*pal["kreis"])
        cr.arc(x, y, 14, 0, 2 * math.pi)
        cr.fill()
        if self.zustand == "aufnahme":
            puls = 0.5 + 0.5 * math.sin(self.phase * 4.5)
            cr.set_source_rgba(*farbe, 0.18 * puls)
            cr.arc(x, y, 9 + 2 * puls, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(*farbe, 0.95)
            cr.arc(x, y, 5, 0, 2 * math.pi)
            cr.fill()
        elif self.zustand == "arbeitet":
            cr.set_line_width(1.8)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_source_rgba(*pal["arbeit"], 0.25)
            cr.arc(x, y, 7, 0, 2 * math.pi)
            cr.stroke()
            cr.set_source_rgba(*pal["arbeit"], 0.95)
            a = self.phase * 6
            cr.arc(x, y, 7, a, a + 1.6)
            cr.stroke()
        elif self.zustand == "fertig":
            cr.set_source_rgba(*farbe, 0.95)
            cr.set_line_width(1.8)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(x - 5, y)
            cr.line_to(x - 1.5, y + 3.5)
            cr.line_to(x + 5, y - 4)
            cr.stroke()
        else:
            zeichne_mikrofon(cr, x, y, 16, (*farbe, 0.95))

    def _text(self, cr, text, x, farbe, groesse):
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(groesse)
        ext = cr.text_extents(text)
        cr.move_to(x, HOEHE / 2 + ext.height / 2 - 1)
        cr.set_source_rgb(*farbe)
        cr.show_text(text)

    def _text_mit_haken(self, cr, text, links, rechts, farbe, groesse):
        """Gezeichnetes Häkchen im Kreis + Text, zusammen mittig."""
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(groesse)
        ext = cr.text_extents(text)
        d, luecke = 15, 7
        start = links + (rechts - links - (d + luecke + ext.x_advance)) / 2
        cx, cy, r = start + d / 2, HOEHE / 2, d / 2
        cr.set_source_rgba(*farbe, 0.95)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.97)
        cr.set_line_width(1.7)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.move_to(cx - 3.4, cy + 0.2)
        cr.line_to(cx - 1.0, cy + 2.6)
        cr.line_to(cx + 3.6, cy - 2.4)
        cr.stroke()
        self._text(cr, text, start + d + luecke, farbe, groesse)

    def _text_mitte(self, cr, text, links, rechts, farbe, groesse):
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(groesse)
        ext = cr.text_extents(text)
        self._text(cr, text, links + (rechts - links - ext.x_advance) / 2, farbe, groesse)


_DESIGN_CACHE = {"zeit": 0.0, "wert": True, "einstellung": None}


def ist_dunkel_zwischengespeichert(k):
    """ist_dunkel() mit kurzem Zwischenspeicher (die Pille zeichnet 60× pro Sekunde)."""
    jetzt = time.monotonic()
    if _DESIGN_CACHE["einstellung"] != k.get("design") or jetzt - _DESIGN_CACHE["zeit"] > 5:
        _DESIGN_CACHE.update(zeit=jetzt, wert=ist_dunkel(k), einstellung=k.get("design"))
    return _DESIGN_CACHE["wert"]


# ======================================================================
# Einstellungen im eigenen Design
# ======================================================================
CSS_VORLAGE = """
#speecher-einst {{ background: transparent; }}
#speecher-einst * {{ color: {fg}; text-shadow: none; -gtk-icon-shadow: none; }}
#speecher-einst scrolledwindow, #speecher-einst viewport,
#speecher-einst scrolledwindow > * {{ background: transparent; border: none; }}
#speecher-einst scrollbar {{ background: transparent; border: none; }}
#speecher-einst scrollbar slider {{ background: {fg_a20}; border: none; min-width: 6px;
  border-radius: 6px; }}
#speecher-einst .titel {{ font-size: 20px; font-weight: 800; }}
#speecher-einst .untertitel {{ color: {dim}; font-size: 12px; }}
#speecher-einst .abschnitt {{ font-size: 11px; font-weight: 800; letter-spacing: 1.2px;
  color: {akzent_text}; }}
#speecher-einst .zeilentitel {{ font-weight: 600; }}
#speecher-einst .hinweis {{ color: {dim}; font-size: 12px; }}
#speecher-einst .warnung {{ color: #e8a33d; font-size: 12px; }}
#speecher-einst .karte {{ background: {karte}; border: 1px solid {karte_rand};
  border-radius: 16px; padding: 16px; }}
#speecher-einst .modell {{ background: {modell}; border: 1px solid {karte_rand};
  border-radius: 12px; padding: 12px; }}
#speecher-einst .modell.aktiv {{ border: 1px solid {akzent}; }}
#speecher-einst .marke {{ background: {fg_a10}; border-radius: 8px; padding: 2px 8px;
  font-size: 11px; font-weight: 700; }}
#speecher-einst .marke.aktiv {{ background: {akzent}; color: {auf_akzent}; }}
#speecher-einst .marke.installiert {{ background: {gruen_a}; }}
#speecher-einst button {{ background-image: none; background: {fg_a08};
  border: 1px solid {fg_a12}; border-radius: 10px; padding: 6px 14px; box-shadow: none;
  min-height: 0; }}
#speecher-einst button:hover {{ background: {fg_a14}; }}
#speecher-einst button:active, #speecher-einst button:checked {{ background: {akzent_a35};
  border-color: {akzent}; }}
#speecher-einst button.primaer {{ background: {akzent}; border-color: {akzent}; }}
#speecher-einst button.primaer label {{ color: {auf_akzent}; font-weight: 700; }}
#speecher-einst button.primaer:hover {{ background: {akzent_hell}; }}
#speecher-einst button.flach {{ background: transparent; border-color: transparent;
  padding: 4px 8px; }}
#speecher-einst button.flach:hover {{ background: {fg_a10}; }}
#speecher-einst button.farbe {{ border-radius: 50%; padding: 0; min-width: 26px;
  min-height: 26px; border: 2px solid transparent; }}
#speecher-einst button.farbe:checked {{ border: 2px solid {fg}; }}
#speecher-einst button.welle {{ padding: 8px; border-radius: 12px; }}
#speecher-einst switch {{ background: {fg_a14}; border: none; border-radius: 14px;
  min-height: 22px; }}
#speecher-einst switch:checked {{ background: {akzent}; }}
#speecher-einst switch slider {{ background: #ffffff; border: none; border-radius: 50%;
  min-width: 20px; min-height: 20px; margin: 2px; box-shadow: 0 1px 2px rgba(0,0,0,0.3); }}
#speecher-einst combobox button {{ padding: 4px 10px; }}
#speecher-einst scale trough {{ background: {fg_a14}; border: none; border-radius: 4px;
  min-height: 6px; }}
#speecher-einst scale highlight {{ background: {akzent}; border: none; border-radius: 4px; }}
#speecher-einst scale slider {{ background: #ffffff; border: none; border-radius: 50%;
  min-width: 18px; min-height: 18px; box-shadow: 0 1px 3px rgba(0,0,0,0.35); }}
#speecher-einst progressbar trough {{ background: {fg_a14}; border: none; border-radius: 4px;
  min-height: 6px; }}
#speecher-einst progressbar progress {{ background: {akzent}; border: none;
  border-radius: 4px; min-height: 6px; }}
#speecher-einst progressbar text {{ color: {dim}; font-size: 11px; }}
#speecher-einst separator {{ background: {fg_a10}; min-height: 1px; }}
"""


def rgba_css(rgb, a):
    return "rgba({},{},{},{:.3f})".format(*(round(v * 255) for v in rgb), a)


class Einstellungen:
    def __init__(self, app):
        self.app = app
        self.original = copy.deepcopy(app.konfig)
        self.entwurf = copy.deepcopy(app.konfig)
        self.warte_auf_taste = False
        self.downloads = set()
        self.messungen = lade_json(MESSUNGEN, {})
        self.messung_laeuft = set()
        self.phase = 0.0
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

        w = Gtk.Window(title="Speecher – Einstellungen")
        w.set_name("speecher-einst")
        w.set_decorated(False)
        w.set_app_paintable(True)
        visual = w.get_screen().get_rgba_visual()
        if visual:
            w.set_visual(visual)
        w.set_default_size(660, 780)
        w.set_position(Gtk.WindowPosition.CENTER)
        if os.path.isfile(APP_SYMBOL):
            w.set_icon_from_file(APP_SYMBOL)
        w.connect("draw", self._hintergrund)
        w.connect("key-press-event", self._taste)
        w.connect("destroy", self._zerstoert)
        self.fenster = w

        aussen = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        aussen.set_margin_start(2)
        aussen.set_margin_end(2)
        aussen.set_margin_top(2)
        aussen.set_margin_bottom(2)
        w.add(aussen)

        aussen.pack_start(self._kopf(), False, False, 0)

        rollen = Gtk.ScrolledWindow()
        rollen.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.rollen = rollen
        inhalt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        for seite in ("start", "end"):
            getattr(inhalt, f"set_margin_{seite}")(24)
        inhalt.set_margin_bottom(8)
        rollen.add(inhalt)
        aussen.pack_start(rollen, True, True, 0)

        inhalt.pack_start(self._karte_allgemein(), False, False, 0)
        inhalt.pack_start(self._karte_aussehen(), False, False, 0)
        inhalt.pack_start(self._karte_aufnahme(), False, False, 0)
        inhalt.pack_start(self._karte_modelle(), False, False, 0)

        aussen.pack_start(self._fuss(), False, False, 0)

        # Mausrad über Auswahlfeldern und Reglern scrollt die Seite statt Werte zu ändern
        for widget in (self.mikro, self.sprache, self.deck_regler, self.groesse_regler,
                       self.wbreite_regler, self.strich_regler):
            widget.connect("scroll-event", self._rad_weiterreichen)

        self._css_anwenden()
        self._modelle_aktualisieren()
        self.anim_id = GLib.timeout_add(33, self._animieren)
        w.show_all()
        self.fortschritt_alle_verstecken()

    # ---------------- Grundgerüst ----------------
    def zeigen(self):
        self.fenster.present()

    def _dunkel(self):
        return ist_dunkel(self.entwurf)

    def _farben(self):
        dunkel = self._dunkel()
        akzent = hex_rgb(self.entwurf["farbe"])
        fg = (0.91, 0.92, 0.95) if dunkel else (0.11, 0.13, 0.16)
        dim = (0.64, 0.67, 0.74) if dunkel else (0.36, 0.39, 0.45)
        return dunkel, akzent, fg, dim

    def _css_anwenden(self):
        dunkel, akzent, fg, dim = self._farben()
        auf_akzent = "#111318" if helligkeit(akzent) > 0.6 else "#ffffff"
        akzent_text = mische(akzent, fg, 0.15) if dunkel else mische(akzent, (0, 0, 0), 0.25)
        css = CSS_VORLAGE.format(
            fg=rgb_hex(*fg), dim=rgb_hex(*dim), akzent=rgb_hex(*akzent),
            akzent_hell=rgb_hex(*mische(akzent, (1, 1, 1), 0.15)),
            akzent_text=rgb_hex(*akzent_text), akzent_a35=rgba_css(akzent, 0.35),
            auf_akzent=auf_akzent,
            fg_a08=rgba_css(fg, 0.08), fg_a10=rgba_css(fg, 0.10), fg_a12=rgba_css(fg, 0.12),
            fg_a14=rgba_css(fg, 0.14), fg_a20=rgba_css(fg, 0.25),
            karte=rgba_css((1, 1, 1), 0.055) if dunkel else rgba_css((1, 1, 1), 0.62),
            modell=rgba_css((1, 1, 1), 0.04) if dunkel else rgba_css((1, 1, 1), 0.70),
            karte_rand=rgba_css((1, 1, 1), 0.08) if dunkel else rgba_css((0, 0, 0), 0.07),
            gruen_a=rgba_css((0.30, 0.75, 0.45), 0.30),
        )
        self.css.load_from_data(css.encode())
        self.fenster.queue_draw()

    def _hintergrund(self, w, cr):
        dunkel, akzent, fg, _dim = self._farben()
        b, h = w.get_allocated_width(), w.get_allocated_height()
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        abgerundet(cr, 0.5, 0.5, b - 1, h - 1, 20)
        cr.save()
        cr.clip_preserve()
        zweit = farbton_drehen(akzent, 45)
        if dunkel:
            basis1, basis2 = mische(akzent, (0.07, 0.08, 0.10), 0.72), (0.06, 0.07, 0.09)
        else:
            basis1, basis2 = mische(akzent, (1, 1, 1), 0.82), (0.95, 0.96, 0.98)
        lin = cairo.LinearGradient(0, 0, b, h)
        lin.add_color_stop_rgb(0, *basis1)
        lin.add_color_stop_rgb(1, *basis2)
        cr.set_source(lin)
        cr.fill()
        for (cx, cy, r, farbe, a) in ((b * 0.92, -h * 0.05, b * 0.75, akzent, 0.30 if dunkel else 0.22),
                                      (-b * 0.1, h * 1.0, b * 0.8, zweit, 0.18 if dunkel else 0.14)):
            rad = cairo.RadialGradient(cx, cy, 0, cx, cy, r)
            rad.add_color_stop_rgba(0, *farbe, a)
            rad.add_color_stop_rgba(1, *farbe, 0)
            cr.set_source(rad)
            cr.paint()
        cr.restore()
        abgerundet(cr, 0.5, 0.5, b - 1, h - 1, 20)
        cr.set_source_rgba(*fg, 0.12)
        cr.set_line_width(1)
        cr.stroke()
        return False

    def _kopf(self):
        kasten = Gtk.EventBox()
        kasten.set_visible_window(False)
        kasten.connect("button-press-event", self._ziehen)
        zeile = Gtk.Box(spacing=12)
        zeile.set_margin_start(22)
        zeile.set_margin_end(14)
        zeile.set_margin_top(18)
        zeile.set_margin_bottom(14)
        if os.path.isfile(APP_SYMBOL):
            pb = GdkPixbuf.Pixbuf.new_from_file_at_size(APP_SYMBOL, 40, 40)
            zeile.pack_start(Gtk.Image.new_from_pixbuf(pb), False, False, 0)
        texte = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        t = Gtk.Label(label="Speecher", xalign=0)
        t.get_style_context().add_class("titel")
        u = Gtk.Label(label=f"Einstellungen · Version {VERSION}", xalign=0)
        u.get_style_context().add_class("untertitel")
        texte.pack_start(t, False, False, 0)
        texte.pack_start(u, False, False, 0)
        zeile.pack_start(texte, True, True, 0)
        zu = Gtk.Button()
        kreuz = Gtk.DrawingArea()
        kreuz.set_size_request(16, 16)
        kreuz.connect("draw", self._kreuz_zeichnen)
        zu.add(kreuz)
        zu.set_tooltip_text("Schließen ohne Speichern")
        zu.get_style_context().add_class("flach")
        zu.set_valign(Gtk.Align.CENTER)
        zu.connect("clicked", lambda *_: self._abbrechen())
        zeile.pack_end(zu, False, False, 0)
        kasten.add(zeile)
        return kasten

    def _kreuz_zeichnen(self, flaeche, cr):
        """Schließen-Kreuz als Linien gezeichnet (kein Schriftzeichen)."""
        _d, _akzent, fg, _dim = self._farben()
        b, h = flaeche.get_allocated_width(), flaeche.get_allocated_height()
        m, r = (b / 2, h / 2), 4.5
        cr.set_source_rgba(*fg, 0.85)
        cr.set_line_width(1.5)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(m[0] - r, m[1] - r)
        cr.line_to(m[0] + r, m[1] + r)
        cr.move_to(m[0] + r, m[1] - r)
        cr.line_to(m[0] - r, m[1] + r)
        cr.stroke()
        return False

    def _rad_weiterreichen(self, _w, e):
        adj = self.rollen.get_vadjustment()
        schritt = 60
        if e.direction == Gdk.ScrollDirection.UP:
            delta = -schritt
        elif e.direction == Gdk.ScrollDirection.DOWN:
            delta = schritt
        elif e.direction == Gdk.ScrollDirection.SMOOTH:
            delta = e.delta_y * schritt
        else:
            delta = 0
        adj.set_value(max(adj.get_lower(),
                          min(adj.get_upper() - adj.get_page_size(), adj.get_value() + delta)))
        return True

    def _ziehen(self, _w, e):
        if e.button == 1:
            self.fenster.begin_move_drag(e.button, int(e.x_root), int(e.y_root), e.time)
        return True

    def _fuss(self):
        zeile = Gtk.Box(spacing=10)
        zeile.set_margin_start(24)
        zeile.set_margin_end(24)
        zeile.set_margin_top(12)
        zeile.set_margin_bottom(20)
        verlauf = Gtk.Button(label="Verlauf öffnen")
        verlauf.connect("clicked", lambda *_: self.app.verlauf_oeffnen())
        zeile.pack_start(verlauf, False, False, 0)
        speichern = Gtk.Button(label="Speichern")
        speichern.get_style_context().add_class("primaer")
        speichern.connect("clicked", self._speichern)
        zeile.pack_end(speichern, False, False, 0)
        abbrechen = Gtk.Button(label="Abbrechen")
        abbrechen.connect("clicked", lambda *_: self._abbrechen())
        zeile.pack_end(abbrechen, False, False, 0)
        self.fuss_hinweis = Gtk.Label(xalign=1)
        self.fuss_hinweis.get_style_context().add_class("warnung")
        zeile.pack_end(self.fuss_hinweis, True, True, 0)
        return zeile

    def _karte(self, titel):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.get_style_context().add_class("karte")
        lbl = Gtk.Label(label=titel.upper(), xalign=0)
        lbl.get_style_context().add_class("abschnitt")
        box.pack_start(lbl, False, False, 0)
        return box

    def _zeile(self, titel, beschreibung, widget):
        zeile = Gtk.Box(spacing=14)
        texte = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label=titel, xalign=0)
        t.get_style_context().add_class("zeilentitel")
        texte.pack_start(t, False, False, 0)
        if beschreibung:
            b = Gtk.Label(label=beschreibung, xalign=0)
            b.set_line_wrap(True)
            b.set_max_width_chars(48)
            b.get_style_context().add_class("hinweis")
            texte.pack_start(b, False, False, 0)
        zeile.pack_start(texte, True, True, 0)
        if widget is not None:
            widget.set_valign(Gtk.Align.CENTER)
            zeile.pack_end(widget, False, False, 0)
        return zeile

    def _schalter(self, schluessel):
        s = Gtk.Switch()
        s.set_active(bool(self.entwurf.get(schluessel)))
        s.connect("notify::active", lambda sw, _p: self.entwurf.__setitem__(schluessel,
                                                                            sw.get_active()))
        return s

    # ---------------- Karte: Allgemein ----------------
    def _karte_allgemein(self):
        k = self._karte("Allgemein")
        k.pack_start(self._zeile("Mit dem System starten",
                                 "Beim Anmelden startet Speecher im Hintergrund, das Symbol "
                                 "erscheint neben der Uhr.", self._schalter("autostart")),
                     False, False, 0)
        k.pack_start(self._zeile("Text automatisch einfügen",
                                 "Der Text wird dort eingefügt, wo der Cursor steht. Sonst "
                                 "landet er nur in der Zwischenablage.",
                                 self._schalter("einfuegen")), False, False, 0)
        k.pack_start(self._zeile("Pille nach dem Einfügen ausblenden",
                                 "Aus: Die Pille bleibt offen, bis du sie mit dem Kreuz rechts schließt.",
                                 self._schalter("ausblenden_nach_einfuegen")), False, False, 0)

        self.kuerzel_knopf = Gtk.Button(label=kuerzel_text(self.entwurf["tastenkuerzel"]))
        self.kuerzel_knopf.connect("clicked", self._kuerzel_aufnehmen)
        zeile = self._zeile("Tastenkombination",
                            "Startet und stoppt die Aufnahme. Zum Ändern anklicken und die "
                            "neue Taste oder Kombination drücken.", self.kuerzel_knopf)
        k.pack_start(zeile, False, False, 0)
        self.kuerzel_hinweis = Gtk.Label(xalign=0)
        self.kuerzel_hinweis.set_line_wrap(True)
        self.kuerzel_hinweis.get_style_context().add_class("hinweis")
        k.pack_start(self.kuerzel_hinweis, False, False, 0)
        return k

    # ---------------- Karte: Aussehen ----------------
    def _karte_aussehen(self):
        k = self._karte("Aussehen")

        # Design
        seg = Gtk.Box(spacing=6)
        self.design_knoepfe = {}
        for wert, text in (("dunkel", "Dunkel"), ("hell", "Hell"), ("auto", "Wie das System")):
            b = Gtk.ToggleButton(label=text)
            b.set_active(self.entwurf["design"] == wert)
            b.connect("toggled", self._design_gewaehlt, wert)
            self.design_knoepfe[wert] = b
            seg.pack_start(b, False, False, 0)
        k.pack_start(self._zeile("Design", "Gilt für die Pille und dieses Fenster.", seg),
                     False, False, 0)

        # Farbe
        farben = Gtk.Box(spacing=6)
        self.farb_knoepfe = {}
        for hx in FARBVORLAGEN:
            b = Gtk.ToggleButton()
            b.get_style_context().add_class("farbe")
            prov = Gtk.CssProvider()
            prov.load_from_data(f"button {{ background: {hx}; }} button:hover "
                                f"{{ background: {hx}; }} button:checked "
                                f"{{ background: {hx}; }}".encode())
            b.get_style_context().add_provider(prov, Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)
            b.set_active(self.entwurf["farbe"].lower() == hx)
            b.connect("toggled", self._farbe_gewaehlt, hx)
            self.farb_knoepfe[hx] = b
            farben.pack_start(b, False, False, 0)
        eigene = Gtk.Button(label="Eigene …")
        eigene.connect("clicked", self._eigene_farbe)
        farben.pack_start(eigene, False, False, 4)
        k.pack_start(self._zeile("Wellenfarbe", None, None), False, False, 0)
        k.pack_start(farben, False, False, 0)

        # Wellenform
        k.pack_start(self._zeile("Wellenform", "Wird in der Pille bei Aufnahme und "
                                               "Umwandlung benutzt.", None), False, False, 0)
        raster = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        self.form_knoepfe = {}
        self.vorschauen = []
        for i, (wert, text) in enumerate(WELLENFORMEN):
            b = Gtk.ToggleButton()
            b.get_style_context().add_class("welle")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            flaeche = Gtk.DrawingArea()
            flaeche.set_size_request(120, 38)
            flaeche.connect("draw", self._vorschau_zeichnen, wert)
            self.vorschauen.append(flaeche)
            box.pack_start(flaeche, False, False, 0)
            box.pack_start(Gtk.Label(label=text), False, False, 0)
            b.add(box)
            b.set_active(self.entwurf["wellenform"] == wert)
            b.connect("toggled", self._form_gewaehlt, wert)
            self.form_knoepfe[wert] = b
            raster.attach(b, i % 2, i // 2, 1, 1)
        k.pack_start(raster, False, False, 0)

        # Breite der Striche
        sb_box = Gtk.Box(spacing=10)
        sb = max(0.3, min(1.0, float(self.entwurf.get("strichbreite", 1.0))))
        self.strich_wert = Gtk.Label(label=f"{round(sb * 100)} %")
        self.strich_wert.set_width_chars(5)
        sb_regler = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 30, 100, 5)
        sb_regler.set_draw_value(False)
        sb_regler.set_value(round(sb * 100))
        sb_regler.set_size_request(220, -1)
        sb_regler.connect("value-changed", self._strichbreite)
        self.strich_regler = sb_regler
        sb_box.pack_start(sb_regler, False, False, 0)
        sb_box.pack_start(self.strich_wert, False, False, 0)
        k.pack_start(self._zeile("Breite der Striche",
                                 "Dünnere oder dickere Balken, Linien und Punkte.", sb_box),
                     False, False, 0)

        # Bewegung der Welle
        seg2 = Gtk.Box(spacing=6)
        self.bewegung_knoepfe = {}
        for wert, text in WELLENBEWEGUNGEN:
            b = Gtk.ToggleButton(label=text)
            b.set_active(self.entwurf.get("wellenbewegung", "live") == wert)
            b.connect("toggled", self._bewegung_gewaehlt, wert)
            self.bewegung_knoepfe[wert] = b
            seg2.pack_start(b, False, False, 0)
        k.pack_start(self._zeile("Bewegung der Welle",
                                 "Live: alle Striche reagieren gleichzeitig auf die Stimme. "
                                 "Laufend: die Welle läuft von rechts nach links durch.", seg2),
                     False, False, 0)

        # Breite der Welle
        wb_box = Gtk.Box(spacing=10)
        wb = max(WELLENBREITE_MIN, min(WELLENBREITE_MAX,
                                       int(self.entwurf.get("wellenbreite", 186))))
        self.wbreite_wert = Gtk.Label(label=f"{wb} px")
        self.wbreite_wert.set_width_chars(6)
        wb_regler = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,
                                             WELLENBREITE_MIN, WELLENBREITE_MAX, 2)
        wb_regler.set_draw_value(False)
        wb_regler.set_value(wb)
        wb_regler.set_size_request(220, -1)
        wb_regler.connect("value-changed", self._wellenbreite)
        self.wbreite_regler = wb_regler
        wb_box.pack_start(wb_regler, False, False, 0)
        wb_box.pack_start(self.wbreite_wert, False, False, 0)
        k.pack_start(self._zeile("Breite der Welle",
                                 "Schmaler oder breiter. Die Pille passt ihre Breite an.",
                                 wb_box), False, False, 0)

        # Form der Pille
        k.pack_start(self._zeile("Form der Pille", "Der Umriss der Pille auf dem Bildschirm.",
                                 None), False, False, 0)
        raster2 = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        self.pillenform_knoepfe = {}
        for i, (wert, text) in enumerate(PILLENFORMEN):
            b = Gtk.ToggleButton()
            b.get_style_context().add_class("welle")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            flaeche = Gtk.DrawingArea()
            flaeche.set_size_request(120, 34)
            flaeche.connect("draw", self._pillenform_zeichnen, wert)
            self.vorschauen.append(flaeche)
            box.pack_start(flaeche, False, False, 0)
            box.pack_start(Gtk.Label(label=text), False, False, 0)
            b.add(box)
            b.set_active(self.entwurf.get("pillenform", "kapsel") == wert)
            b.connect("toggled", self._pillenform_gewaehlt, wert)
            self.pillenform_knoepfe[wert] = b
            raster2.attach(b, i % 2, i // 2, 1, 1)
        k.pack_start(raster2, False, False, 0)

        # Größe der Pille
        gr_box = Gtk.Box(spacing=10)
        gr = max(GROESSE_MIN, min(GROESSE_MAX, float(self.entwurf.get("groesse", 1.0))))
        self.groesse_wert = Gtk.Label(label=f"{round(gr * 100)} %")
        self.groesse_wert.set_width_chars(5)
        gr_regler = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,
                                             GROESSE_MIN * 100, GROESSE_MAX * 100, 5)
        gr_regler.set_draw_value(False)
        gr_regler.set_value(round(gr * 100))
        gr_regler.set_size_request(220, -1)
        gr_regler.connect("value-changed", self._groesse)
        self.groesse_regler = gr_regler
        gr_box.pack_start(gr_regler, False, False, 0)
        gr_box.pack_start(self.groesse_wert, False, False, 0)
        k.pack_start(self._zeile("Größe der Pille", "100 % = normale Größe.", gr_box),
                     False, False, 0)

        # Deckkraft
        regler_box = Gtk.Box(spacing=10)
        self.deck_wert = Gtk.Label(label=f"{round(self.entwurf['deckkraft'] * 100)} %")
        self.deck_wert.set_width_chars(5)
        regler = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 30, 100, 1)
        regler.set_draw_value(False)
        regler.set_value(round(self.entwurf["deckkraft"] * 100))
        regler.set_size_request(220, -1)
        regler.connect("value-changed", self._deckkraft)
        self.deck_regler = regler
        regler_box.pack_start(regler, False, False, 0)
        regler_box.pack_start(self.deck_wert, False, False, 0)
        k.pack_start(self._zeile("Deckkraft der Pille",
                                 "Weniger Deckkraft = der Hintergrund scheint durch.",
                                 regler_box), False, False, 0)

        pos = Gtk.Button(label="Zurücksetzen")
        pos.connect("clicked", self._position_zuruecksetzen)
        k.pack_start(self._zeile("Position der Pille",
                                 "Die Pille lässt sich mit der Maus verschieben. Zurücksetzen "
                                 "= unten in der Bildschirmmitte.", pos), False, False, 0)
        return k

    def _vorschau_zeichnen(self, flaeche, cr, stil):
        _d, akzent, _fg, _dim = self._farben()
        b, h = flaeche.get_allocated_width(), flaeche.get_allocated_height()
        zeichne_welle(cr, stil, 4, b - 4, h / 2, h - 6, vorschau_werte(self.phase), akzent,
                      float(self.entwurf.get("strichbreite", 1.0)), self.phase)
        return False

    def _animieren(self):
        self.phase += 0.033
        for f in self.vorschauen:
            f.queue_draw()
        return True

    def _design_gewaehlt(self, b, wert):
        if not b.get_active():
            if self.entwurf["design"] == wert:
                b.set_active(True)
            return
        self.entwurf["design"] = wert
        for w, k in self.design_knoepfe.items():
            if w != wert and k.get_active():
                k.set_active(False)
        self._vorschau_live()

    def _farbe_gewaehlt(self, b, hx):
        if not b.get_active():
            if self.entwurf["farbe"].lower() == hx:
                b.set_active(True)
            return
        self.entwurf["farbe"] = hx
        for w, k in self.farb_knoepfe.items():
            if w != hx and k.get_active():
                k.set_active(False)
        self._vorschau_live()

    def _eigene_farbe(self, knopf):
        pop = Gtk.Popover(relative_to=knopf)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for seite in ("start", "end", "top", "bottom"):
            getattr(box, f"set_margin_{seite}")(10)
        waehler = Gtk.ColorChooserWidget()
        waehler.set_use_alpha(False)
        farbe = Gdk.RGBA()
        farbe.parse(self.entwurf["farbe"])
        waehler.set_rgba(farbe)
        box.pack_start(waehler, False, False, 0)
        ok = Gtk.Button(label="Übernehmen")
        ok.get_style_context().add_class("primaer")

        def uebernehmen(*_):
            c = waehler.get_rgba()
            self.entwurf["farbe"] = rgb_hex(c.red, c.green, c.blue)
            for k in self.farb_knoepfe.values():
                if k.get_active():
                    k.set_active(False)
            pop.popdown()
            self._vorschau_live()

        ok.connect("clicked", uebernehmen)
        box.pack_start(ok, False, False, 0)
        pop.add(box)
        pop.show_all()
        pop.popup()

    def _form_gewaehlt(self, b, wert):
        if not b.get_active():
            if self.entwurf["wellenform"] == wert:
                b.set_active(True)
            return
        self.entwurf["wellenform"] = wert
        for w, k in self.form_knoepfe.items():
            if w != wert and k.get_active():
                k.set_active(False)
        self._vorschau_live()

    def _pillenform_zeichnen(self, flaeche, cr, form):
        dunkel, akzent, _fg, _dim = self._farben()
        b, h = flaeche.get_allocated_width(), flaeche.get_allocated_height()
        pb, ph = min(b - 8, 110), 26
        x, y = (b - pb) / 2, (h - ph) / 2
        pal = PALETTE[dunkel]
        pillen_pfad(cr, form, x + 0.5, y + 0.5, pb - 1, ph - 1)
        verlauf = cairo.LinearGradient(0, y, 0, y + ph)
        verlauf.add_color_stop_rgba(0, *pal["bg1"], 1)
        verlauf.add_color_stop_rgba(1, *pal["bg2"], 1)
        cr.set_source(verlauf)
        cr.fill_preserve()
        cr.set_source_rgba(*akzent, 0.6)
        cr.set_line_width(1)
        cr.stroke()
        cr.set_source_rgba(*akzent, 0.95)
        cr.arc(x + ph / 2 + 3, y + ph / 2, 3.2, 0, 2 * math.pi)
        cr.fill()
        return False

    def _pillenform_gewaehlt(self, b, wert):
        if not b.get_active():
            if self.entwurf.get("pillenform") == wert:
                b.set_active(True)
            return
        self.entwurf["pillenform"] = wert
        for w, k in self.pillenform_knoepfe.items():
            if w != wert and k.get_active():
                k.set_active(False)
        self._vorschau_live()

    def _bewegung_gewaehlt(self, b, wert):
        if not b.get_active():
            if self.entwurf.get("wellenbewegung", "live") == wert:
                b.set_active(True)
            return
        self.entwurf["wellenbewegung"] = wert
        for w, k in self.bewegung_knoepfe.items():
            if w != wert and k.get_active():
                k.set_active(False)
        self._vorschau_live()

    def _strichbreite(self, regler):
        wert = regler.get_value()
        self.entwurf["strichbreite"] = round(wert / 100, 2)
        self.strich_wert.set_text(f"{round(wert)} %")
        self._vorschau_live()

    def _wellenbreite(self, regler):
        wert = int(round(regler.get_value()))
        self.entwurf["wellenbreite"] = wert
        self.wbreite_wert.set_text(f"{wert} px")
        self._vorschau_live()

    def _groesse(self, regler):
        wert = regler.get_value()
        self.entwurf["groesse"] = round(wert / 100, 2)
        self.groesse_wert.set_text(f"{round(wert)} %")
        self._vorschau_live()

    def _deckkraft(self, regler):
        wert = regler.get_value()
        self.entwurf["deckkraft"] = round(wert / 100, 2)
        self.deck_wert.set_text(f"{round(wert)} %")
        self._vorschau_live()

    def _vorschau_live(self):
        """Aussehen sofort an der Pille zeigen (bei Abbrechen wird es zurückgesetzt)."""
        for schl in ("design", "farbe", "wellenform", "deckkraft", "groesse", "pillenform",
                     "wellenbreite", "wellenbewegung", "strichbreite"):
            self.app.konfig[schl] = self.entwurf.get(schl, STANDARD[schl])
        _DESIGN_CACHE["einstellung"] = None
        self._css_anwenden()
        self.app.pille.groesse_anpassen()

    def _position_zuruecksetzen(self, *_):
        self.entwurf["position"] = None
        self.app.konfig["position"] = None
        gespeichert = lade_konfig()
        gespeichert["position"] = None
        speichere_konfig(gespeichert)
        self.original["position"] = None
        if self.app.pille.sichtbar():
            self.app.pille.fenster.hide()
            self.app.pille.zeigen()

    # ---------------- Karte: Aufnahme ----------------
    def _karte_aufnahme(self):
        k = self._karte("Aufnahme")
        self.mikro = Gtk.ComboBoxText()
        self.mikro.append("", "Systemstandard")
        for name, beschr in mikrofone():
            self.mikro.append(name, beschr)
        if not self.mikro.set_active_id(self.entwurf.get("mikrofon") or ""):
            self.mikro.set_active_id("")
        self.mikro.connect("changed", lambda c: self.entwurf.__setitem__(
            "mikrofon", c.get_active_id() or ""))
        k.pack_start(self._zeile("Mikrofon", None, self.mikro), False, False, 0)

        self.sprache = Gtk.ComboBoxText()
        for code, name in SPRACHEN:
            self.sprache.append(code, name)
        self.sprache.set_active_id(self.entwurf["sprache"])
        self.sprache.connect("changed", lambda c: self.entwurf.__setitem__(
            "sprache", c.get_active_id()))
        k.pack_start(self._zeile("Sprache", "Feste Sprache erkennt meist zuverlässiger als "
                                            "„Automatisch“.", self.sprache), False, False, 0)
        return k

    # ---------------- Karte: Modelle ----------------
    def _karte_modelle(self):
        k = self._karte("Sprachmodell")
        intro = Gtk.Label(xalign=0)
        intro.set_line_wrap(True)
        intro.set_max_width_chars(70)
        intro.get_style_context().add_class("hinweis")
        intro.set_text(
            "Alle Modelle laufen nur auf deinem PC und verstehen 99 Sprachen, auch Deutsch. "
            "Größere Modelle sind langsamer und brauchen mehr Speicher. Die Tempo-Angaben "
            "stammen von OpenAI (gemessen auf einer A100-Grafikkarte mit englischer "
            "Sprache). Wie schnell ein Modell auf deinem PC ist, zeigt „Tempo messen“.")
        k.pack_start(intro, False, False, 0)
        self.modell_ui = {}
        for m in MODELLE:
            k.pack_start(self._modell_karte(m), False, False, 0)
        return k

    def _modell_karte(self, m):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.get_style_context().add_class("modell")
        kopf = Gtk.Box(spacing=8)
        name = Gtk.Label(xalign=0)
        name.set_markup(f"<b>{GLib.markup_escape_text(m['name'])}</b>")
        kopf.pack_start(name, False, False, 0)
        marke = Gtk.Label()
        marke.get_style_context().add_class("marke")
        kopf.pack_start(marke, False, False, 0)
        daten = Gtk.Label(label=f"{mb(m['groesse'])} · {m['parameter']} Parameter", xalign=1)
        daten.get_style_context().add_class("hinweis")
        kopf.pack_end(daten, False, False, 0)
        box.pack_start(kopf, False, False, 0)

        for text, klasse in ((m["text"], None), ("Geeignet für: " + m["geeignet"], None),
                             ("Tempo laut OpenAI: " + m["tempo"], "hinweis")):
            lbl = Gtk.Label(label=text, xalign=0)
            lbl.set_line_wrap(True)
            lbl.set_max_width_chars(70)
            if klasse:
                lbl.get_style_context().add_class(klasse)
            box.pack_start(lbl, False, False, 0)
        mess = Gtk.Label(xalign=0)
        mess.get_style_context().add_class("hinweis")
        box.pack_start(mess, False, False, 0)

        knoepfe = Gtk.Box(spacing=8)
        verwenden = Gtk.Button(label="Verwenden")
        verwenden.get_style_context().add_class("primaer")
        verwenden.connect("clicked", lambda *_: self._modell_verwenden(m["datei"]))
        laden = Gtk.Button(label=f"Herunterladen ({mb(m['groesse'])})")
        laden.connect("clicked", lambda *_: self._herunterladen(m))
        messen = Gtk.Button(label="Tempo messen")
        messen.connect("clicked", lambda *_: self._messen(m))
        for b in (verwenden, laden, messen):
            knoepfe.pack_start(b, False, False, 0)
        box.pack_start(knoepfe, False, False, 0)
        fortschritt = Gtk.ProgressBar(show_text=True)
        box.pack_start(fortschritt, False, False, 0)
        self.modell_ui[m["datei"]] = dict(box=box, marke=marke, mess=mess, verwenden=verwenden,
                                          laden=laden, messen=messen, fortschritt=fortschritt)
        return box

    def fortschritt_alle_verstecken(self):
        for ui in self.modell_ui.values():
            if not ui["fortschritt"].get_fraction():
                ui["fortschritt"].hide()
        self._modelle_aktualisieren()

    def _modelle_aktualisieren(self):
        for m in MODELLE:
            d = m["datei"]
            ui = self.modell_ui[d]
            da = bool(modell_pfad(d))
            aktiv = self.entwurf["modell"] == d
            ctx = ui["marke"].get_style_context()
            for c in ("aktiv", "installiert"):
                ctx.remove_class(c)
            if aktiv and da:
                ui["marke"].set_text("Aktiv")
                ctx.add_class("aktiv")
            elif da:
                ui["marke"].set_text("Installiert")
                ctx.add_class("installiert")
            else:
                ui["marke"].set_text("Nicht installiert")
            kctx = ui["box"].get_style_context()
            (kctx.add_class if aktiv else kctx.remove_class)("aktiv")
            ui["verwenden"].set_visible(da and not aktiv)
            ui["laden"].set_visible(not da)
            ui["laden"].set_sensitive(d not in self.downloads)
            ui["messen"].set_visible(da)
            ui["messen"].set_sensitive(d not in self.messung_laeuft and os.path.isfile(TESTAUFNAHME))
            wert = self.messungen.get(d)
            if d in self.messung_laeuft:
                ui["mess"].set_text("Messung läuft …")
            elif wert:
                faktor = TESTAUFNAHME_SEKUNDEN / wert if wert else 0
                ui["mess"].set_text(
                    f"Auf deinem PC gemessen: {TESTAUFNAHME_SEKUNDEN} s Sprache in "
                    f"{wert:.1f} s umgewandelt ({faktor:.1f}× schneller als gesprochen)"
                    .replace(".", ","))
            else:
                ui["mess"].set_text("Auf deinem PC noch nicht gemessen." if da else "")
            ui["mess"].set_visible(bool(ui["mess"].get_text()))

    def _modell_verwenden(self, datei):
        self.entwurf["modell"] = datei
        self.fuss_hinweis.set_text("")
        self._modelle_aktualisieren()

    def _herunterladen(self, m):
        self.downloads.add(m["datei"])
        ui = self.modell_ui[m["datei"]]
        ui["fortschritt"].set_fraction(0.0001)
        ui["fortschritt"].show()
        self._modelle_aktualisieren()
        threading.Thread(target=self._download_thread, args=(m,), daemon=True).start()

    def _download_thread(self, m):
        ziel_ordner = MODELL_ORDNER[0]
        os.makedirs(ziel_ordner, exist_ok=True)
        ziel = os.path.join(ziel_ordner, m["datei"])
        teil = ziel + ".part"
        url = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{m['datei']}"
        h = hashlib.sha256()
        try:
            with urllib.request.urlopen(url, timeout=30, context=ssl_kontext()) as r, \
                    open(teil, "wb") as f:
                geladen = 0
                letzte = 0.0
                while True:
                    block = r.read(1 << 20)
                    if not block:
                        break
                    f.write(block)
                    h.update(block)
                    geladen += len(block)
                    if time.monotonic() - letzte > 0.1:
                        letzte = time.monotonic()
                        GLib.idle_add(self._dl_fortschritt, m, geladen)
            if h.hexdigest() != m["sha"]:
                os.remove(teil)
                GLib.idle_add(self._dl_ende, m, "Prüfsumme falsch – Datei verworfen.")
                return
            os.replace(teil, ziel)
            GLib.idle_add(self._dl_ende, m, None)
        except Exception as e:  # noqa: BLE001
            try:
                os.remove(teil)
            except OSError:
                pass
            GLib.idle_add(self._dl_ende, m, f"Download fehlgeschlagen: {e}")

    def _dl_fortschritt(self, m, geladen):
        if self.fenster.get_window() is None:
            return False
        fb = self.modell_ui[m["datei"]]["fortschritt"]
        fb.set_fraction(max(0.0001, min(1.0, geladen / m["groesse"])))
        fb.set_text(f"{mb(geladen)} von {mb(m['groesse'])}")
        return False

    def _dl_ende(self, m, fehler):
        self.downloads.discard(m["datei"])
        if self.fenster.get_window() is None:
            return False
        ui = self.modell_ui[m["datei"]]
        ui["fortschritt"].set_fraction(0)
        ui["fortschritt"].hide()
        if fehler:
            ui["mess"].set_text(fehler)
        elif not modell_pfad(self.entwurf["modell"]):
            self.entwurf["modell"] = m["datei"]
        self._modelle_aktualisieren()
        if fehler:
            ui["mess"].set_text(fehler)
            ui["mess"].show()
        return False

    def _messen(self, m):
        self.messung_laeuft.add(m["datei"])
        self._modelle_aktualisieren()
        threading.Thread(target=self._mess_thread, args=(m,), daemon=True).start()

    def _mess_thread(self, m):
        pfad = modell_pfad(m["datei"])
        start = time.monotonic()
        try:
            erg = whisper_aufruf(pfad, TESTAUFNAHME, "en")
        except (OSError, subprocess.SubprocessError):
            GLib.idle_add(self._mess_ende, m, None)
            return
        dauer = time.monotonic() - start
        GLib.idle_add(self._mess_ende, m, dauer if erg.returncode == 0 else None)

    def _mess_ende(self, m, dauer):
        self.messung_laeuft.discard(m["datei"])
        if dauer:
            self.messungen = lade_json(MESSUNGEN, {})
            self.messungen[m["datei"]] = round(dauer, 2)
            schreibe_json(MESSUNGEN, self.messungen)
        if self.fenster.get_window() is not None:
            self._modelle_aktualisieren()
        return False

    # ---------------- Tastenkombination ----------------
    def _kuerzel_aufnehmen(self, *_):
        self.warte_auf_taste = True
        self.app.tasten_aufnahme = True
        kuerzel_pausieren(True)
        self.kuerzel_knopf.set_label("Jetzt drücken … (Esc = abbrechen)")
        self.kuerzel_hinweis.set_text("")

    def _taste(self, _w, e):
        if not self.warte_auf_taste:
            if e.keyval == Gdk.KEY_Escape:
                self._abbrechen()
                return True
            return False
        if e.keyval == Gdk.KEY_Escape:
            self._kuerzel_ende()
            return True
        name = Gdk.keyval_name(e.keyval) or ""
        if e.is_modifier or name.split("_")[0] in ZUSATZTASTEN or name.startswith("ISO_Level"):
            return True
        mods = e.state & Gtk.accelerator_get_default_mod_mask()
        keymap = Gdk.Keymap.get_for_display(Gdk.Display.get_default())
        erg = keymap.translate_keyboard_state(e.hardware_keycode, 0, 0)
        key = Gdk.keyval_to_lower(erg[1] if erg[0] else e.keyval)
        einzeln_ok = (Gdk.KEY_F1 <= key <= Gdk.KEY_F35) or key in (
            Gdk.KEY_Pause, Gdk.KEY_Scroll_Lock, Gdk.KEY_Menu, Gdk.KEY_Insert, Gdk.KEY_Print)
        if not mods and not einzeln_ok:
            self.kuerzel_hinweis.set_text(
                "Einzelne Buchstaben gehen nicht (sie würden beim Schreiben fehlen). Bitte mit "
                "Strg, Alt, Umschalt oder Super kombinieren, oder F1–F12, Pause, Rollen, "
                "Einfg oder Menü nehmen.")
            return True
        accel = Gtk.accelerator_name(key, mods)
        self.entwurf["tastenkuerzel"] = accel
        self._kuerzel_ende()
        konflikt = kuerzel_konflikt(accel)
        if konflikt:
            self.kuerzel_hinweis.set_text(f"Achtung: schon belegt durch „{konflikt}“.")
        else:
            self.kuerzel_hinweis.set_text("Frei. Wird beim Speichern übernommen.")
        return True

    def _kuerzel_ende(self):
        self.warte_auf_taste = False
        kuerzel_pausieren(False)
        GLib.timeout_add(400, lambda: setattr(self.app, "tasten_aufnahme", False) or False)
        self.kuerzel_knopf.set_label(kuerzel_text(self.entwurf["tastenkuerzel"]))

    # ---------------- Speichern / Abbrechen ----------------
    def _speichern(self, *_):
        if not modell_pfad(self.entwurf["modell"]):
            self.fuss_hinweis.set_text("Bitte erst ein Sprachmodell herunterladen.")
            return
        if self.entwurf["tastenkuerzel"] != self.original["tastenkuerzel"] or \
                aktuelles_kuerzel() != self.entwurf["tastenkuerzel"]:
            vorher = aktuelles_kuerzel()
            if setze_kuerzel(self.entwurf["tastenkuerzel"]) is False:  # nur Windows
                if vorher:
                    setze_kuerzel(vorher)
                self.fuss_hinweis.set_text("Diese Tastenkombination ist schon belegt. "
                                           "Bitte eine andere wählen.")
                return
        self.entwurf["position"] = self.app.konfig.get("position")
        self.app.konfig.clear()
        self.app.konfig.update(self.entwurf)
        speichere_konfig(self.app.konfig)
        setze_autostart(self.app.konfig["autostart"])
        self.original = copy.deepcopy(self.app.konfig)
        _DESIGN_CACHE["einstellung"] = None
        self.app.pille.groesse_anpassen()
        self.app.tray_aktualisieren()
        self.fenster.destroy()

    def _abbrechen(self):
        pos = self.app.konfig.get("position")
        self.app.konfig.clear()
        self.app.konfig.update(self.original)
        self.app.konfig["position"] = pos
        _DESIGN_CACHE["einstellung"] = None
        self.app.pille.groesse_anpassen()
        self.fenster.destroy()

    def _zerstoert(self, *_):
        if self.warte_auf_taste:
            kuerzel_pausieren(False)
        if self.anim_id:
            GLib.source_remove(self.anim_id)
            self.anim_id = None
        Gtk.StyleContext.remove_provider_for_screen(Gdk.Screen.get_default(), self.css)
        self.app.tasten_aufnahme = False
        self.app.einstellungen = None


# ======================================================================
# Anwendung mit Symbol neben der Uhr
# ======================================================================
# ---------------- Symbol neben der Uhr während der Aufnahme ----------------
SYMBOL_ORDNER = os.path.join(os.path.expanduser("~/.cache"), "speecher", "symbole")
_MIK_KAPSEL = ("m 8 0 c -1.660156 0 -3 1.339844 -3 3 v 5 c 0 1.660156 1.339844 3 3 3 "
               "s 3 -1.339844 3 -3 v -5 c 0 -1.660156 -1.339844 -3 -3 -3 z")
_MIK_HALTER = ("m 2 6 v 2.011719 c 0 2.964843 2.164062 5.429687 5 5.90625 v 2.082031 h 2 "
               "v -2.082031 c 2.835938 -0.476563 5 -2.941407 5 -5.90625 v -2.011719 h -1.5 "
               "v 2.011719 c 0 2.5 -1.992188 4.488281 -4.5 4.488281 s -4.5 -1.988281 -4.5 "
               "-4.488281 v -2.011719 z")
def svg_pfad(cr, d):
    """Einfacher SVG-Pfad (m, c, s, v, h, z; klein = relativ) mit Cairo nachzeichnen."""
    import re
    teile = re.findall(r"[a-zA-Z]|-?[0-9]*\.?[0-9]+", d)
    i, x, y, start, letzte_c2, befehl = 0, 0.0, 0.0, (0.0, 0.0), None, None

    def zahl():
        nonlocal i
        i += 1
        return float(teile[i - 1])

    while i < len(teile):
        if teile[i].isalpha():
            befehl = teile[i]
            i += 1
        rel = befehl.islower()
        b = befehl.lower()
        if b == "z":
            cr.close_path()
            x, y = start
            letzte_c2 = None
            continue
        if b == "m":
            nx, ny = zahl(), zahl()
            x, y = (x + nx, y + ny) if rel else (nx, ny)
            cr.move_to(x, y)
            start = (x, y)
            befehl = "l" if rel else "L"
            letzte_c2 = None
        elif b == "l":
            nx, ny = zahl(), zahl()
            x, y = (x + nx, y + ny) if rel else (nx, ny)
            cr.line_to(x, y)
            letzte_c2 = None
        elif b == "h":
            n = zahl()
            x = x + n if rel else n
            cr.line_to(x, y)
            letzte_c2 = None
        elif b == "v":
            n = zahl()
            y = y + n if rel else n
            cr.line_to(x, y)
            letzte_c2 = None
        elif b == "c":
            w = [zahl() for _ in range(6)]
            if rel:
                w = [w[0] + x, w[1] + y, w[2] + x, w[3] + y, w[4] + x, w[5] + y]
            cr.curve_to(*w)
            letzte_c2 = (w[2], w[3])
            x, y = w[4], w[5]
        elif b == "s":
            w = [zahl() for _ in range(4)]
            if rel:
                w = [w[0] + x, w[1] + y, w[2] + x, w[3] + y]
            c1 = (2 * x - letzte_c2[0], 2 * y - letzte_c2[1]) if letzte_c2 else (x, y)
            cr.curve_to(c1[0], c1[1], w[0], w[1], w[2], w[3])
            letzte_c2 = (w[0], w[1])
            x, y = w[2], w[3]
        else:
            raise ValueError(f"SVG-Befehl {befehl} nicht unterstützt")


def zeichne_mikrofon(cr, mx, my, hoehe, farbe, kapsel_farbe=None):
    """Dasselbe Mikrofon wie in der Leiste (16 Einheiten hoch), mittig bei mx, my."""
    sk = hoehe / 16.0
    cr.save()
    cr.translate(mx - 8 * sk, my - 8 * sk)
    cr.scale(sk, sk)
    cr.new_path()
    svg_pfad(cr, _MIK_HALTER)
    cr.set_source_rgba(*farbe)
    cr.fill()
    cr.new_path()
    svg_pfad(cr, _MIK_KAPSEL)
    cr.set_source_rgba(*(kapsel_farbe or farbe))
    cr.fill()
    cr.restore()


# Farbe der Symbole in der Leiste (gemessen) und Kapselfarben je Zustand
_LEISTE_WEISS = "#e1e1e1"
TRAY_KAPSEL = {"aufnahme": "#ff5252", "arbeitet": "#fac25c"}


def tray_symbole():
    """Mikrofon wie das normale Symbol, nur die Kapsel farbig. Gleiche Größe:
    die Leiste zeigt Bilddateien mit 24 px, das normale Symbol mit 16 px,
    deshalb liegt das 16-px-Mikrofon mittig in einer 24-px-Fläche."""
    os.makedirs(SYMBOL_ORDNER, exist_ok=True)
    pfade = {}
    for zustand, farbe in TRAY_KAPSEL.items():
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
               'viewBox="0 0 24 24"><g transform="translate(4 4)">'
               f'<path d="{_MIK_HALTER}" fill="{_LEISTE_WEISS}"/>'
               f'<path d="{_MIK_KAPSEL}" fill="{farbe}"/></g></svg>')
        pfad = os.path.join(SYMBOL_ORDNER, f"{zustand}.svg")
        try:
            with open(pfad, encoding="utf-8") as f:
                gleich = f.read() == svg
        except OSError:
            gleich = False
        if not gleich:
            with open(pfad, "w", encoding="utf-8") as f:
                f.write(svg)
        pfade[zustand] = pfad
    return pfade


def mikrofon_pixbuf(groesse, farbe, kapsel_farbe=None):
    """Mikrofon als Bild (für das Symbol in der Windows-Taskleiste)."""
    fl = cairo.ImageSurface(cairo.FORMAT_ARGB32, groesse, groesse)
    cr = cairo.Context(fl)
    zeichne_mikrofon(cr, groesse / 2, groesse / 2, groesse, hex_rgb(farbe),
                     hex_rgb(kapsel_farbe) if kapsel_farbe else None)
    fl.flush()
    return Gdk.pixbuf_get_from_surface(fl, 0, 0, groesse, groesse)


class App:
    def __init__(self):
        global _WIN_TASTE
        os.makedirs(DATENORDNER, exist_ok=True)
        erster_start = not os.path.exists(KONFIG)
        self.konfig = lade_konfig()
        self.freigabe_gezeigt = False
        if EIGENE_TASTE:
            _WIN_TASTE = pf.GlobaleTaste(lambda: GLib.idle_add(self._von_taste))
        vorhanden = aktuelles_kuerzel()
        if vorhanden:
            if vorhanden != self.konfig["tastenkuerzel"]:
                self.konfig["tastenkuerzel"] = vorhanden
                speichere_konfig(self.konfig)
            if kuerzel_befehl() != _befehl_text():
                setze_kuerzel(vorhanden)
        elif setze_kuerzel(self.konfig["tastenkuerzel"]) is False:  # nur Windows
            GLib.idle_add(self._kuerzel_belegt)
        if erster_start:
            speichere_konfig(self.konfig)
        setze_autostart(bool(self.konfig["autostart"]))

        self.tasten_aufnahme = False
        self.einstellungen = None
        self.pille = Pille(self)

        self.tray_bilder = {}
        self.win_symbole = {}
        if not EIGENE_TASTE:
            try:
                self.tray_bilder = tray_symbole()
            except OSError:
                pass
        if XApp:
            self.tray = XApp.StatusIcon()
            self.tray.set_name("speecher")
            self.tray.connect("activate", self._tray_klick)
        else:
            self.tray = Gtk.StatusIcon()
            self.tray.set_title("Speecher")
            self.tray.connect("activate", lambda *_: self._pille_umschalten())
            self.tray.connect("popup-menu", lambda _i, knopf, zeit: self.menue.popup(
                None, None, None, None, knopf, zeit))
        self.menue = Gtk.Menu()
        self.m_diktat = self._menuepunkt("Aufnahme starten", lambda: self.umschalten())
        self.m_pille = self._menuepunkt("Pille anzeigen", self._pille_umschalten)
        self.menue.append(Gtk.SeparatorMenuItem())
        self._menuepunkt("Einstellungen …", self.einstellungen_zeigen)
        self._menuepunkt("Verlauf öffnen", self.verlauf_oeffnen)
        self.menue.append(Gtk.SeparatorMenuItem())
        self._menuepunkt("Beenden", Gtk.main_quit)
        self.menue.show_all()
        if XApp:
            self.tray.set_secondary_menu(self.menue)
        if IST_MAC:
            pf.nur_menueleiste()  # kein Symbol im Dock
        self.tray_aktualisieren()

    def _von_taste(self):
        self.umschalten()
        return False

    def _kuerzel_belegt(self):
        self.pille.zeigen()
        self.pille._melden("fehler", "Tastenkombination belegt")
        return False

    def _win_symbol(self, zustand):
        """Taskleiste hell: dunkles Mikrofon, Taskleiste dunkel: weißes."""
        dunkel = pf.taskleiste_dunkel() if IST_WINDOWS else pf.ist_dunkel()
        farbe = "#ffffff" if dunkel else "#1f1f1f"
        schluessel = (zustand if zustand in TRAY_KAPSEL else "", farbe)
        if schluessel not in self.win_symbole:
            self.win_symbole[schluessel] = mikrofon_pixbuf(32, farbe, TRAY_KAPSEL.get(zustand))
        return self.win_symbole[schluessel]

    def _menuepunkt(self, text, funktion):
        item = Gtk.MenuItem(label=text)
        item.connect("activate", lambda *_: funktion())
        self.menue.append(item)
        return item

    def tray_aktualisieren(self):
        z = self.pille.zustand
        if EIGENE_TASTE:
            self.tray.set_from_pixbuf(self._win_symbol(z))
        elif z in self.tray_bilder:
            if XApp:
                self.tray.set_icon_name(self.tray_bilder[z])
            else:
                self.tray.set_from_file(self.tray_bilder[z])
        else:
            symbol = "audio-input-microphone-symbolic"
            if not Gtk.IconTheme.get_default().has_icon(symbol):
                symbol = "audio-input-microphone"
            if XApp:
                self.tray.set_icon_name(symbol)
            else:
                self.tray.set_from_icon_name(symbol)
        kz = kuerzel_text(self.konfig["tastenkuerzel"])
        self.tray.set_tooltip_text({
            "aufnahme": "Speecher: Aufnahme läuft",
            "arbeitet": "Speecher: wird umgewandelt …",
        }.get(z, f"Speecher – {kz} zum Diktieren"))
        self.m_diktat.set_label("Aufnahme stoppen und einfügen" if z == "aufnahme"
                                else "Aufnahme starten")
        self.m_pille.set_label("Pille ausblenden" if self.pille.sichtbar() else "Pille anzeigen")

    def _tray_klick(self, _icon, knopf, _zeit):
        if knopf == 1:
            self._pille_umschalten()

    def _pille_umschalten(self):
        if self.pille.sichtbar():
            self.pille.schliessen()
        else:
            self.pille.zeigen()

    def pille_zeigen(self):
        self.pille.zeigen()

    def umschalten(self):
        if self.tasten_aufnahme:
            return
        self.pille.umschalten()

    def einstellungen_zeigen(self):
        if IST_MAC:
            pf.nach_vorne()  # sonst bekommt das Fenster keine Tastatureingaben
        if self.einstellungen:
            self.einstellungen.zeigen()
        else:
            self.einstellungen = Einstellungen(self)

    def verlauf_oeffnen(self):
        if not os.path.exists(VERLAUF):
            open(VERLAUF, "a").close()
        if IST_WINDOWS:
            os.startfile(VERLAUF)  # noqa: S606
        elif IST_MAC:
            subprocess.Popen(["open", "-t", VERLAUF])
        else:
            subprocess.Popen(["xdg-open", VERLAUF])


def _main_eigen(arg):
    """Start unter Windows und macOS."""
    os.makedirs(DATENORDNER, exist_ok=True)
    if pf.schon_gestartet(SPERRDATEI):
        for _ in range(20):  # die erste Instanz braucht beim Start einen Moment
            if pf.befehl_senden(PORTDATEI, arg):
                break
            time.sleep(0.25)
        return 0
    app = App()

    def ausfuehren(a):
        aktion = {"--umschalten": app.umschalten, "--einstellungen": app.einstellungen_zeigen,
                  "--hintergrund": lambda: None}.get(a, app.pille_zeigen)
        GLib.idle_add(lambda: (aktion(), False)[1])

    pf.befehle_empfangen(PORTDATEI, ausfuehren)
    _start_aktionen(app, arg)
    try:
        Gtk.main()
    finally:
        app.pille._aufnahme_beenden()
        if _WIN_TASTE:
            _WIN_TASTE.stoppen()
    return 0


def _start_aktionen(app, arg):
    if arg == "--einstellungen" or not modell_pfad(app.konfig["modell"]):
        GLib.idle_add(lambda: (app.einstellungen_zeigen(), False)[1])
    if arg == "--umschalten":
        GLib.idle_add(lambda: (app.umschalten(), False)[1])
    elif arg == "":
        GLib.idle_add(lambda: (app.pille_zeigen(), False)[1])


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ("--version", "-v"):
        print(f"Speecher {VERSION}\nwhisper-cli: {WHISPER_CLI}")
        return 0
    if arg == "--selbsttest":
        from selbsttest import selbsttest
        return selbsttest(sys.modules[__name__],
                          sys.argv[2] if len(sys.argv) > 2 else "selbsttest")
    if EIGENE_TASTE:
        return _main_eigen(arg)
    pid = laufende_instanz()
    if pid:
        signale = {"--umschalten": signal.SIGUSR1, "--einstellungen": signal.SIGUSR2,
                   "": signal.SIGHUP}
        if arg in signale:
            os.kill(pid, signale[arg])
        return 0
    umzug_von_diktat()

    with open(PIDDATEI, "w") as f:
        f.write(str(os.getpid()))

    app = App()
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1,
                         lambda: (app.umschalten(), True)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2,
                         lambda: (app.einstellungen_zeigen(), True)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGHUP,
                         lambda: (app.pille_zeigen(), True)[1])
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM,
                         lambda: (Gtk.main_quit(), False)[1])
    _start_aktionen(app, arg)
    try:
        Gtk.main()
    finally:
        app.pille._aufnahme_beenden()
        try:
            os.remove(PIDDATEI)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
