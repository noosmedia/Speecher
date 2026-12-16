"""macOS-Teil von Speecher.

Ersetzt unter macOS die Linux-Werkzeuge:
- globale Tastenkombination (Carbon RegisterEventHotKey, braucht keine Freigabe)
- Mikrofon-Aufnahme (PortAudio über das Paket sounddevice, 16 kHz, 16 Bit, mono)
- Einfügen mit Cmd+V (CGEventPost, braucht die Freigabe „Bedienungshilfen“)
- Autostart (LaunchAgent in ~/Library/LaunchAgents)
- helles/dunkles Design des Systems
- nur eine laufende Instanz (Sperrdatei + lokaler Socket)
"""

import ctypes
import fcntl
import os
import plistlib
import socket
import subprocess
import threading
import time

_carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
_appservices = ctypes.CDLL(
    "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")


def _fourcc(text):
    return int.from_bytes(text.encode("ascii"), "big")


# ---------------------------------------------------------------- Tastenkombination
CMD_KEY, SHIFT_KEY, OPTION_KEY, CONTROL_KEY = 0x0100, 0x0200, 0x0800, 0x1000
_KLASSE_TASTATUR = _fourcc("keyb")
_HOTKEY_GEDRUECKT = 5


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
_carbon.InstallEventHandler.argtypes = [ctypes.c_void_p, _HANDLER, ctypes.c_uint32,
                                        ctypes.POINTER(_EventTypeSpec), ctypes.c_void_p,
                                        ctypes.POINTER(ctypes.c_void_p)]
_carbon.RegisterEventHotKey.argtypes = [ctypes.c_uint32, ctypes.c_uint32, _EventHotKeyID,
                                        ctypes.c_void_p, ctypes.c_uint32,
                                        ctypes.POINTER(ctypes.c_void_p)]
_carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]

# Virtuelle Tastencodes (Position auf der Tastatur, ANSI) als Rückfall
_TASTEN = {
    "a": 0x00, "s": 0x01, "d": 0x02, "f": 0x03, "h": 0x04, "g": 0x05, "z": 0x06, "x": 0x07,
    "c": 0x08, "v": 0x09, "b": 0x0B, "q": 0x0C, "w": 0x0D, "e": 0x0E, "r": 0x0F, "y": 0x10,
    "t": 0x11, "1": 0x12, "2": 0x13, "3": 0x14, "4": 0x15, "6": 0x16, "5": 0x17, "9": 0x19,
    "7": 0x1A, "8": 0x1C, "0": 0x1D, "o": 0x1F, "u": 0x20, "i": 0x22, "p": 0x23, "l": 0x25,
    "j": 0x26, "k": 0x28, "n": 0x2D, "m": 0x2E,
    "Return": 0x24, "Tab": 0x30, "space": 0x31, "BackSpace": 0x33, "Escape": 0x35,
    "F1": 0x7A, "F2": 0x78, "F3": 0x63, "F4": 0x76, "F5": 0x60, "F6": 0x61, "F7": 0x62,
    "F8": 0x64, "F9": 0x65, "F10": 0x6D, "F11": 0x67, "F12": 0x6F, "F13": 0x69,
    "F14": 0x6B, "F15": 0x71, "F16": 0x6A, "F17": 0x40, "F18": 0x4F, "F19": 0x50,
    "Home": 0x73, "End": 0x77, "Page_Up": 0x74, "Page_Down": 0x79,
    "Left": 0x7B, "Right": 0x7C, "Down": 0x7D, "Up": 0x7E,
}


def tasten_code(keyval_name, hardware_code, strg, umschalt, alt, befehl):
    """GTK-Taste in (Carbon-Modifikatoren, virtueller Tastencode) umrechnen.
    `hardware_code` ist unter macOS bereits der virtuelle Tastencode (oder None).
    Gibt (0, None) zurück, wenn die Taste nicht unterstützt wird."""
    mods = (CONTROL_KEY if strg else 0) | (SHIFT_KEY if umschalt else 0) | \
        (OPTION_KEY if alt else 0) | (CMD_KEY if befehl else 0)
    if hardware_code is not None:
        return mods, hardware_code
    return mods, _TASTEN.get(keyval_name, _TASTEN.get(keyval_name.lower()))


class GlobaleTaste:
    """Eine systemweite Tastenkombination. `ausloesen` läuft im Hauptthread
    (Carbon liefert das Ereignis über die Ereignisschleife des Programms)."""

    def __init__(self, ausloesen):
        self.ausloesen = ausloesen
        self.ref = None
        self.thread = None  # gleiche Schnittstelle wie unter Windows
        self._handler = _HANDLER(self._ereignis)  # Verweis halten, sonst räumt Python ihn ab
        typ = _EventTypeSpec(_KLASSE_TASTATUR, _HOTKEY_GEDRUECKT)
        _carbon.InstallEventHandler(_carbon.GetApplicationEventTarget(), self._handler, 1,
                                    ctypes.byref(typ), None, None)

    def _ereignis(self, _aufruf, _ereignis, _daten):
        try:
            self.ausloesen()
        except Exception:  # noqa: BLE001
            pass
        return 0

    def setzen(self, mods, vk):
        self.stoppen()
        if vk is None:
            return False
        ref = ctypes.c_void_p()
        r = _carbon.RegisterEventHotKey(vk, mods, _EventHotKeyID(_fourcc("SPCH"), 1),
                                        _carbon.GetApplicationEventTarget(), 0, ctypes.byref(ref))
        if r != 0:
            return False
        self.ref = ref
        self.thread = True
        return True

    def stoppen(self):
        if self.ref:
            _carbon.UnregisterEventHotKey(self.ref)
        self.ref = None
        self.thread = None


def kuerzel_frei(mods, vk):
    """Prüft, ob die Kombination frei ist (kurz anmelden und wieder abmelden)."""
    if vk is None:
        return False
    ref = ctypes.c_void_p()
    r = _carbon.RegisterEventHotKey(vk, mods, _EventHotKeyID(_fourcc("SPCT"), 2),
                                    _carbon.GetApplicationEventTarget(), 0, ctypes.byref(ref))
    if r == 0:
        _carbon.UnregisterEventHotKey(ref)
        return True
    return False


# ---------------------------------------------------------------- Einfügen
_appservices.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
_appservices.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
_appservices.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
_appservices.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
_appservices.AXIsProcessTrusted.restype = ctypes.c_bool
_cf.CFRelease.argtypes = [ctypes.c_void_p]

FLAG_UMSCHALT, FLAG_STRG, FLAG_ALT, FLAG_BEFEHL = 0x20000, 0x40000, 0x80000, 0x100000
_HID_TAP = 0
_TASTE_V = 0x09


def tasten_druecken(taste, flags):
    """Eine Taste mit Zusatztasten senden (Taste runter, Taste hoch)."""
    for runter in (True, False):
        e = _appservices.CGEventCreateKeyboardEvent(None, taste, runter)
        _appservices.CGEventSetFlags(e, flags)
        _appservices.CGEventPost(_HID_TAP, e)
        _cf.CFRelease(e)
        time.sleep(0.01)


def einfuegen_erlaubt():
    """Ob Speecher Tastendrücke senden darf (Systemeinstellungen → Datenschutz &
    Sicherheit → Bedienungshilfen)."""
    return bool(_appservices.AXIsProcessTrusted())


def freigabe_oeffnen():
    subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security"
                              "?Privacy_Accessibility"])


_TASTE_CMD = 0x37


def _taste(code, runter, flags):
    e = _appservices.CGEventCreateKeyboardEvent(None, code, runter)
    _appservices.CGEventSetFlags(e, flags)
    _appservices.CGEventPost(_HID_TAP, e)
    _cf.CFRelease(e)
    time.sleep(0.02)


def einfuegen():
    """Cmd+V an das Programm im Vordergrund senden (Cmd drücken, V drücken,
    V loslassen, Cmd loslassen – wie beim Tippen von Hand)."""
    _taste(_TASTE_CMD, True, FLAG_BEFEHL)
    _taste(_TASTE_V, True, FLAG_BEFEHL)
    _taste(_TASTE_V, False, FLAG_BEFEHL)
    _taste(_TASTE_CMD, False, 0)


# ---------------------------------------------------------------- Mikrofon
def _sd():
    import sounddevice
    return sounddevice


def mikrofone():
    """Liste der Aufnahmegeräte als (name, beschreibung)."""
    try:
        return [(d["name"], d["name"]) for d in _sd().query_devices()
                if d.get("max_input_channels", 0) > 0]
    except Exception:  # noqa: BLE001
        return []


class Aufnahme:
    """Nimmt in 20-ms-Blöcken auf und ruft `block(bytes)` im Hintergrund auf."""

    def __init__(self, geraet_name, rate, block):
        self.rate = rate
        self.block = block
        self.geraet = None
        if geraet_name:
            for i, d in enumerate(_sd().query_devices()):
                if d["name"] == geraet_name and d.get("max_input_channels", 0) > 0:
                    self.geraet = i
                    break
        self.strom = None

    def starten(self):
        sd = _sd()

        def rueckruf(daten, _n, _zeit, _status):
            self.block(bytes(daten))

        try:
            self.strom = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16",
                                           blocksize=self.rate // 50, device=self.geraet,
                                           callback=rueckruf)
            self.strom.start()
        except Exception as e:  # noqa: BLE001
            self.strom = None
            raise OSError(f"Mikrofon lässt sich nicht öffnen: {e}") from e

    def stoppen(self):
        if self.strom:
            try:
                self.strom.stop()
                self.strom.close()
            except Exception:  # noqa: BLE001
                pass
        self.strom = None


# ---------------------------------------------------------------- Autostart und Design
AGENT = os.path.expanduser("~/Library/LaunchAgents/app.speecher.plist")


def setze_autostart(an, programm):
    if an:
        os.makedirs(os.path.dirname(AGENT), exist_ok=True)
        with open(AGENT, "wb") as f:
            plistlib.dump({"Label": "app.speecher", "ProgramArguments": [programm, "--hintergrund"],
                           "RunAtLoad": True, "ProcessType": "Interactive"}, f)
    else:
        try:
            os.remove(AGENT)
        except OSError:
            pass


def ist_dunkel():
    try:
        r = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                           capture_output=True, text=True, timeout=3)
        return r.stdout.strip().lower() == "dark"
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- nur eine Instanz
_SPERRE = None


def schon_gestartet(sperrdatei):
    global _SPERRE
    os.makedirs(os.path.dirname(sperrdatei), exist_ok=True)
    _SPERRE = open(sperrdatei, "w")
    try:
        fcntl.flock(_SPERRE, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True


def befehl_senden(port_datei, arg):
    """An die laufende Instanz senden (z. B. '--umschalten'). True bei Erfolg."""
    try:
        with open(port_datei, encoding="utf-8") as f:
            port = int(f.read().strip())
        with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
            s.sendall((arg or "-").encode("utf-8") + b"\n")
        return True
    except (OSError, ValueError):
        return False


def befehle_empfangen(port_datei, ausfuehren):
    """Lokalen Socket öffnen; `ausfuehren(arg)` läuft im Hintergrund-Thread."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    with open(port_datei, "w", encoding="utf-8") as f:
        f.write(str(server.getsockname()[1]))

    def schleife():
        while True:
            try:
                verb, _ = server.accept()
                with verb:
                    daten = verb.recv(256).decode("utf-8", "replace").strip()
                ausfuehren("" if daten == "-" else daten)
            except OSError:
                time.sleep(0.2)

    threading.Thread(target=schleife, daemon=True).start()
    return server


# ---------------------------------------------------------------- Dock und Vordergrund
_objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
_objc.objc_getClass.restype = ctypes.c_void_p
_objc.objc_getClass.argtypes = [ctypes.c_char_p]
_objc.sel_registerName.restype = ctypes.c_void_p
_objc.sel_registerName.argtypes = [ctypes.c_char_p]


def _nachricht(ziel, name, *args, argtypes=(), restype=ctypes.c_void_p):
    """Objective-C-Nachricht senden (objc_msgSend mit passender Signatur)."""
    funktion = ctypes.cast(_objc.objc_msgSend,
                           ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes))
    return funktion(ziel, _objc.sel_registerName(name.encode("ascii")), *args)


def _nsapp():
    return _nachricht(_objc.objc_getClass(b"NSApplication"), "sharedApplication")


def nur_menueleiste():
    """Kein Symbol im Dock, nur in der Menüleiste (NSApplicationActivationPolicyAccessory)."""
    try:
        _nachricht(_nsapp(), "setActivationPolicy:", 1, argtypes=(ctypes.c_long,),
                   restype=ctypes.c_bool)
    except Exception:  # noqa: BLE001
        pass


def nach_vorne():
    """Speecher in den Vordergrund holen (für Fenster, die Tastatureingaben brauchen)."""
    try:
        _nachricht(_nsapp(), "activateIgnoringOtherApps:", True, argtypes=(ctypes.c_bool,),
                   restype=None)
    except Exception:  # noqa: BLE001
        pass


def nur_in_menueleiste_aktiv():
    """True, wenn Speecher kein Dock-Symbol hat (für den Selbsttest)."""
    return _nachricht(_nsapp(), "activationPolicy", restype=ctypes.c_long) == 1
