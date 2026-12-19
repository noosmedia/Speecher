"""Updates für Speecher: neue Version auf GitHub suchen, laden, prüfen, einspielen.

Abgefragt wird nur die öffentliche Release-Seite des Projekts. Übertragen werden dabei
keine Daten aus der App. Jede Datei wird vor dem Einspielen mit ihrer SHA256-Prüfsumme
aus dem Release verglichen.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

REPO = "https://github.com/noosmedia/Speecher"
ABFRAGE = "https://api.github.com/repos/noosmedia/Speecher/releases/latest"
DATEIEN = REPO + "/releases/download/"

# Dateiname im Release je nach Art der Installation
ENDUNG = {
    "appimage": "-x86_64.AppImage",
    "deb": "_amd64.deb",
    "windows-setup": "-windows-x64-setup.exe",
    "windows-portable": "-windows-x64-portable.zip",
    "macos": "-macos-arm64.dmg",
}
APPIMAGE_NAME = re.compile(r"Speecher-\d[\d.]*-x86_64\.AppImage")


class UpdateFehler(Exception):
    """Fehler mit einem Text, der so angezeigt werden kann."""


class Abgebrochen(Exception):
    """Vom Benutzer abgebrochen (z. B. Passwortabfrage geschlossen)."""


def art(programm, gefroren):
    """Wie ist Speecher installiert? Danach richtet sich, wie ein Update eingespielt wird."""
    if sys.platform == "win32":
        if not gefroren:
            return "quelle"
        ordner = os.path.dirname(programm)
        return "windows-setup" if glob.glob(os.path.join(ordner, "unins*.exe")) \
            else "windows-portable"
    if sys.platform == "darwin":
        return "macos" if gefroren else "quelle"
    if os.path.isfile(os.environ.get("APPIMAGE", "")):
        return "appimage"
    if programm.startswith("/usr/share/speecher/"):
        return "deb"
    return "quelle"


def _zahlen(version):
    if not re.fullmatch(r"v?\d+(\.\d+)*", version):
        raise UpdateFehler("Unbekannte Versionsnummer bei GitHub.")
    teile = [int(t) for t in version.lstrip("v").split(".")]
    return tuple(teile + [0] * (4 - len(teile)))


def _holen(adresse, kontext):
    anfrage = urllib.request.Request(adresse, headers={"User-Agent": "Speecher"})
    return urllib.request.urlopen(anfrage, timeout=20, context=kontext)


def suchen(version, wie, kontext):
    """Neueres Release als dict, sonst None."""
    with _holen(ABFRAGE, kontext) as r:
        daten = json.loads(r.read(5_000_000))
    neu = daten["tag_name"].lstrip("v")
    if _zahlen(neu) <= _zahlen(version):
        return None
    info = dict(version=neu, seite=f"{REPO}/releases/tag/{daten['tag_name']}", datei=None)
    endung = ENDUNG.get(wie)
    anhaenge = {a["name"]: a for a in daten.get("assets", [])}
    datei = next((n for n in anhaenge if endung and n.endswith(endung)), None)
    if datei and re.fullmatch(r"[\w.-]+", datei):
        a = anhaenge[datei]
        pruefsumme = (a.get("digest") or "").replace("sha256:", "")
        if not pruefsumme and "SHA256SUMS.txt" in anhaenge:
            with _holen(anhaenge["SHA256SUMS.txt"]["browser_download_url"], kontext) as r:
                for zeile in r.read(100_000).decode().splitlines():
                    teile = zeile.split()
                    if len(teile) == 2 and teile[1].lstrip("*") == datei:
                        pruefsumme = teile[0]
        if a["browser_download_url"].startswith(DATEIEN) and \
                re.fullmatch(r"[0-9a-f]{64}", pruefsumme):
            info.update(datei=datei, adresse=a["browser_download_url"], groesse=a["size"],
                        sha256=pruefsumme)
    return info


def laden(info, ordner, kontext, fortschritt):
    """Lädt die Datei nach <ordner>, prüft sie und gibt ihren Pfad zurück."""
    ziel = os.path.join(ordner, info["datei"])
    teil = ziel + ".part"
    h = hashlib.sha256()
    geladen, letzte = 0, 0.0
    try:
        with _holen(info["adresse"], kontext) as r, open(teil, "wb") as f:
            while True:
                block = r.read(1 << 18)
                if not block:
                    break
                f.write(block)
                h.update(block)
                geladen += len(block)
                if time.monotonic() - letzte > 0.1:
                    letzte = time.monotonic()
                    fortschritt(min(1.0, geladen / max(1, info["groesse"])))
        if h.hexdigest() != info["sha256"]:
            raise UpdateFehler("Prüfsumme falsch, Update verworfen.")
        os.replace(teil, ziel)
    finally:
        if os.path.exists(teil):
            os.remove(teil)
    return ziel


def zielordner(wie, downloads):
    """Wohin wird geladen? Das AppImage gleich neben das alte."""
    if wie == "appimage":
        ordner = os.path.dirname(os.environ["APPIMAGE"])
        if not os.access(ordner, os.W_OK):
            raise UpdateFehler(f"Keine Schreibrechte im Ordner {ordner}.")
        return ordner
    if wie in ("deb", "windows-setup"):
        ordner = tempfile.mkdtemp(prefix="speecher-update-")
        os.chmod(ordner, 0o755)  # die Paketverwaltung liest die Datei als anderer Benutzer
        return ordner
    os.makedirs(downloads, exist_ok=True)
    return downloads


def einspielen(wie, datei):
    """Nach dem Laden. Gibt den Befehl für den Neustart zurück (None = kein Neustart)."""
    if wie == "appimage":
        os.chmod(datei, 0o755)
        alt = os.environ["APPIMAGE"]
        if not APPIMAGE_NAME.fullmatch(os.path.basename(alt)):
            os.replace(datei, alt)  # eigener Dateiname des Benutzers bleibt erhalten
            return alt
        return datei
    if wie == "deb":
        os.chmod(datei, 0o644)
        if not shutil.which("pkexec"):
            raise UpdateFehler("Zum Installieren fehlt das Programm pkexec.")
        erg = subprocess.run(["pkexec", "apt-get", "install", "-y", datei],
                             capture_output=True, text=True)
        shutil.rmtree(os.path.dirname(datei), ignore_errors=True)
        if erg.returncode in (126, 127):
            raise Abgebrochen
        if erg.returncode:
            raise UpdateFehler("Die Paketverwaltung konnte das Update nicht installieren.")
        return "/usr/bin/speecher"
    return None


_WARTET = None  # Startprozess der neuen Version, hält die Leitung offen


def neustart(befehl):
    """Startet <befehl>, sobald dieses Programm beendet ist (Linux)."""
    umgebung = {k: v for k, v in os.environ.items() if k not in (
        "APPIMAGE", "APPDIR", "ARGV0", "OWD", "SPEECHER_START", "SPEECHER_WHISPER")}
    alt = os.environ.get("APPIMAGE")
    if alt and alt != befehl:
        umgebung["SPEECHER_ALTE_DATEI"] = alt
    # „read“ endet, wenn dieses Programm beendet ist und die Leitung zugeht.
    global _WARTET
    _WARTET = subprocess.Popen(
        ["/bin/sh", "-c", 'read -r _; exec "$@" </dev/null', "sh", befehl, "--einstellungen"],
        env=umgebung, cwd="/", start_new_session=True, stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def alte_datei_entfernen():
    """Nach dem Start der neuen Version: das abgelöste AppImage löschen."""
    alt = os.environ.pop("SPEECHER_ALTE_DATEI", "")
    neu = os.environ.get("APPIMAGE", "")
    if alt and neu and os.path.dirname(alt) == os.path.dirname(neu) and alt != neu and \
            APPIMAGE_NAME.fullmatch(os.path.basename(alt)) and os.path.isfile(alt):
        try:
            os.remove(alt)
        except OSError:
            pass


def windows_setup_starten(datei):
    """Installiert ohne Rückfragen; der Installer startet Speecher danach selbst."""
    subprocess.Popen([datei, "/SILENT", "/SP-", "/NORESTART"], close_fds=True)
