"""Windows-Teil von Speecher.

Ersetzt unter Windows die Linux-Werkzeuge:
- globale Tastenkombination (RegisterHotKey)
- Mikrofon-Aufnahme (waveIn, 16 kHz, 16 Bit, mono)
- Einfügen mit Strg+V (keybd_event)
- Autostart (Registry, HKCU ... Run)
- helles/dunkles Design des Systems (Registry)
- nur eine laufende Instanz (Mutex + lokaler Socket)
"""

import ctypes
import ctypes.wintypes as wt
import os
import socket
import threading
import time
import winreg

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")

CREATE_NO_WINDOW = 0x08000000

# ---------------------------------------------------------------- Tastenkombination
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
PM_NOREMOVE = 0

user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.VkKeyScanW.argtypes = [wt.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short

_VK_NAMEN = {
    "space": 0x20, "Return": 0x0D, "Tab": 0x09, "BackSpace": 0x08, "Escape": 0x1B,
    "Pause": 0x13, "Scroll_Lock": 0x91, "Menu": 0x5D, "Insert": 0x2D, "Print": 0x2C,
    "Delete": 0x2E, "Home": 0x24, "End": 0x23, "Page_Up": 0x21, "Prior": 0x21,
    "Page_Down": 0x22, "Next": 0x22, "Left": 0x25, "Up": 0x26, "Right": 0x27, "Down": 0x28,
    "KP_0": 0x60, "KP_1": 0x61, "KP_2": 0x62, "KP_3": 0x63, "KP_4": 0x64, "KP_5": 0x65,
    "KP_6": 0x66, "KP_7": 0x67, "KP_8": 0x68, "KP_9": 0x69, "KP_Multiply": 0x6A,
    "KP_Add": 0x6B, "KP_Subtract": 0x6D, "KP_Decimal": 0x6E, "KP_Divide": 0x6F,
}


def tasten_code(keyval_name, zeichen, strg, umschalt, alt, win):
    """GTK-Taste in (Windows-Modifikatoren, virtueller Tastencode) umrechnen.
    Gibt (0, 0) zurück, wenn die Taste nicht unterstützt wird."""
    mods = (MOD_CONTROL if strg else 0) | (MOD_SHIFT if umschalt else 0) | \
        (MOD_ALT if alt else 0) | (MOD_WIN if win else 0)
    vk = 0
    if keyval_name in _VK_NAMEN:
        vk = _VK_NAMEN[keyval_name]
    elif keyval_name.startswith("F") and keyval_name[1:].isdigit() and 1 <= int(keyval_name[1:]) <= 24:
        vk = 0x70 + int(keyval_name[1:]) - 1
    elif zeichen and len(zeichen) == 1:
        z = zeichen.upper()
        if "A" <= z <= "Z" or "0" <= z <= "9":
            vk = ord(z)
        else:
            r = user32.VkKeyScanW(zeichen)
            vk = (r & 0xFF) if r != -1 else 0
    return mods, vk


class GlobaleTaste:
    """Eine systemweite Tastenkombination. `ausloesen` läuft im Hintergrund-Thread."""

    def __init__(self, ausloesen):
        self.ausloesen = ausloesen
        self.thread = None
        self.thread_id = None

    def setzen(self, mods, vk):
        self.stoppen()
        if not vk:
            return False
        ergebnis, bereit = [], threading.Event()
        self.thread = threading.Thread(target=self._lauf, args=(mods, vk, ergebnis, bereit),
                                       daemon=True)
        self.thread.start()
        bereit.wait(3)
        return bool(ergebnis and ergebnis[0])

    def _lauf(self, mods, vk, ergebnis, bereit):
        self.thread_id = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)  # Nachrichtenschlange
        ok = user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk)
        ergebnis.append(bool(ok))
        bereit.set()
        if not ok:
            return
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.ausloesen()
        finally:
            user32.UnregisterHotKey(None, 1)

    def stoppen(self):
        if self.thread and self.thread.is_alive() and self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            self.thread.join(2)
        self.thread = None
        self.thread_id = None


def kuerzel_frei(mods, vk):
    """Prüft, ob die Kombination frei ist (kurz anmelden und wieder abmelden)."""
    if not vk:
        return False
    ok = user32.RegisterHotKey(None, 0x5EC, mods | MOD_NOREPEAT, vk)
    if ok:
        user32.UnregisterHotKey(None, 0x5EC)
    return bool(ok)


# ---------------------------------------------------------------- Einfügen
VK_CONTROL, VK_V = 0x11, 0x56
KEYEVENTF_KEYUP = 0x0002
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]


def tasten_druecken(*vks):
    """Tasten nacheinander drücken und in umgekehrter Reihenfolge loslassen."""
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)


def einfuegen():
    """Strg+V an das Fenster im Vordergrund senden."""
    tasten_druecken(VK_CONTROL, VK_V)


# ---------------------------------------------------------------- Mikrofon (waveIn)
WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
WHDR_DONE = 0x1
MMSYSERR_NOERROR = 0


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wt.WORD), ("nChannels", wt.WORD),
                ("nSamplesPerSec", wt.DWORD), ("nAvgBytesPerSec", wt.DWORD),
                ("nBlockAlign", wt.WORD), ("wBitsPerSample", wt.WORD), ("cbSize", wt.WORD)]


class WAVEHDR(ctypes.Structure):
    pass


WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wt.DWORD),
                    ("dwBytesRecorded", wt.DWORD), ("dwUser", ctypes.c_size_t),
                    ("dwFlags", wt.DWORD), ("dwLoops", wt.DWORD),
                    ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", ctypes.c_size_t)]


class WAVEINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wt.WORD), ("wPid", wt.WORD), ("vDriverVersion", wt.UINT),
                ("szPname", wt.WCHAR * 32), ("dwFormats", wt.DWORD),
                ("wChannels", wt.WORD), ("wReserved1", wt.WORD)]


HWAVEIN = wt.HANDLE
winmm.waveInGetNumDevs.restype = wt.UINT
winmm.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(WAVEINCAPSW), wt.UINT]
winmm.waveInOpen.argtypes = [ctypes.POINTER(HWAVEIN), wt.UINT, ctypes.POINTER(WAVEFORMATEX),
                             ctypes.c_size_t, ctypes.c_size_t, wt.DWORD]
for _f in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
    getattr(winmm, _f).argtypes = [HWAVEIN, ctypes.POINTER(WAVEHDR), wt.UINT]
for _f in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
    getattr(winmm, _f).argtypes = [HWAVEIN]


def mikrofone():
    """Liste der Aufnahmegeräte als (name, beschreibung)."""
    geraete = []
    for i in range(winmm.waveInGetNumDevs()):
        caps = WAVEINCAPSW()
        if winmm.waveInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == MMSYSERR_NOERROR:
            geraete.append((caps.szPname, caps.szPname))
    return geraete


def _geraet_nummer(name):
    if name:
        for i in range(winmm.waveInGetNumDevs()):
            caps = WAVEINCAPSW()
            if winmm.waveInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0 and \
                    caps.szPname == name:
                return i
    return WAVE_MAPPER


class Aufnahme:
    """Nimmt in 20-ms-Blöcken (640 Byte) auf und ruft `block(bytes)` im Hintergrund auf."""

    BLOCK = 640
    PUFFER = 10

    def __init__(self, geraet_name, rate, block):
        self.rate = rate
        self.block = block
        self.geraet = _geraet_nummer(geraet_name)
        self.handle = HWAVEIN()
        self.laeuft = False
        self.thread = None
        self.puffer = []
        self.koepfe = []

    def starten(self):
        fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, self.rate, self.rate * 2, 2, 16, 0)
        r = winmm.waveInOpen(ctypes.byref(self.handle), self.geraet, ctypes.byref(fmt), 0, 0, 0)
        if r != MMSYSERR_NOERROR:
            raise OSError(f"Mikrofon lässt sich nicht öffnen (waveInOpen {r})")
        for _ in range(self.PUFFER):
            buf = ctypes.create_string_buffer(self.BLOCK)
            kopf = WAVEHDR()
            kopf.lpData = ctypes.cast(buf, ctypes.c_void_p)
            kopf.dwBufferLength = self.BLOCK
            winmm.waveInPrepareHeader(self.handle, ctypes.byref(kopf), ctypes.sizeof(kopf))
            winmm.waveInAddBuffer(self.handle, ctypes.byref(kopf), ctypes.sizeof(kopf))
            self.puffer.append(buf)
            self.koepfe.append(kopf)
        if winmm.waveInStart(self.handle) != MMSYSERR_NOERROR:
            self._schliessen()
            raise OSError("Mikrofon-Aufnahme startet nicht")
        self.laeuft = True
        self.thread = threading.Thread(target=self._lesen, daemon=True)
        self.thread.start()

    def _lesen(self):
        i = 0
        while self.laeuft:
            kopf = self.koepfe[i]
            if kopf.dwFlags & WHDR_DONE:
                if kopf.dwBytesRecorded:
                    self.block(ctypes.string_at(self.puffer[i], kopf.dwBytesRecorded))
                kopf.dwBytesRecorded = 0
                kopf.dwFlags &= ~WHDR_DONE
                if self.laeuft:
                    winmm.waveInAddBuffer(self.handle, ctypes.byref(kopf), ctypes.sizeof(kopf))
                i = (i + 1) % self.PUFFER
            else:
                time.sleep(0.004)

    def stoppen(self):
        if not self.laeuft:
            return
        self.laeuft = False
        if self.thread:
            self.thread.join(1)
        self._schliessen()

    def _schliessen(self):
        winmm.waveInStop(self.handle)
        winmm.waveInReset(self.handle)
        for kopf in self.koepfe:
            winmm.waveInUnprepareHeader(self.handle, ctypes.byref(kopf), ctypes.sizeof(kopf))
        winmm.waveInClose(self.handle)
        self.koepfe, self.puffer = [], []


# ---------------------------------------------------------------- Autostart und Design
_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
_THEMA = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def setze_autostart(an, befehl):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN) as k:
        if an:
            winreg.SetValueEx(k, "Speecher", 0, winreg.REG_SZ, befehl)
        else:
            try:
                winreg.DeleteValue(k, "Speecher")
            except FileNotFoundError:
                pass


def _thema_wert(name, standard=1):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEMA) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return standard


def apps_dunkel():
    return _thema_wert("AppsUseLightTheme") == 0


def taskleiste_dunkel():
    return _thema_wert("SystemUsesLightTheme") == 0


# ---------------------------------------------------------------- Pfade
kernel32.GetShortPathNameW.argtypes = [wt.LPCWSTR, wt.LPWSTR, wt.DWORD]


def kurzer_pfad(pfad):
    """Kurzer 8.3-Pfad, damit whisper-cli auch Pfade mit Umlauten öffnen kann."""
    try:
        pfad.encode("ascii")
        return pfad
    except UnicodeEncodeError:
        pass
    puffer = ctypes.create_unicode_buffer(1024)
    n = kernel32.GetShortPathNameW(pfad, puffer, 1024)
    return puffer.value if 0 < n < 1024 else pfad


# ---------------------------------------------------------------- nur eine Instanz
ERROR_ALREADY_EXISTS = 183
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
_MUTEX = None


def schon_gestartet(_sperrdatei=None):
    global _MUTEX
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\SpeecherEinzelinstanz")
    return ctypes.get_last_error() == ERROR_ALREADY_EXISTS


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
