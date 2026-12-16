# PyInstaller-Bauanleitung für Speecher unter macOS (Homebrew: GTK 3, PyGObject).
#
#   SPEECHER_WHISPER_BIN=<pfad/zu/whisper-cli> pyinstaller packaging/macos/speecher.spec
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))  # noqa: F821
VERSION = next(z.split('"')[1] for z in open(os.path.join(ROOT, "speecher.py"), encoding="utf-8")
               if z.startswith("VERSION = "))
WHISPER = os.environ["SPEECHER_WHISPER_BIN"]

a = Analysis(  # noqa: F821
    [os.path.join(ROOT, "speecher.py")],
    pathex=[ROOT],
    binaries=[(WHISPER, "whisper")],
    datas=[
        (os.path.join(ROOT, "speecher.svg"), "."),
        (os.path.join(ROOT, "jfk.wav"), "."),
    ],
    hiddenimports=["speecher_macos", "selbsttest", "certifi", "sounddevice"],
    hooksconfig={
        "gi": {
            "icons": ["Adwaita"],
            "themes": ["Adwaita"],
            "languages": ["de", "en"],
            "module-versions": {"Gtk": "3.0"},
        },
    },
    excludes=["tkinter", "unittest", "pydoc"],
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="Speecher", console=False,
    target_arch="arm64",
)
coll = COLLECT(exe, a.binaries, a.datas, name="Speecher")  # noqa: F821
app = BUNDLE(  # noqa: F821
    coll,
    name="Speecher.app",
    icon=os.path.join(SPECPATH, "speecher.icns"),  # noqa: F821
    bundle_identifier="app.speecher",
    version=VERSION,
    info_plist={
        "CFBundleName": "Speecher",
        "CFBundleDisplayName": "Speecher",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "12.0",
        "LSUIElement": True,  # kein Symbol im Dock, nur in der Menüleiste
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription":
            "Speecher nimmt deine Stimme auf und wandelt sie auf diesem Mac in Text um.",
    },
)
