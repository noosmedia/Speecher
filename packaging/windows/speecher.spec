# PyInstaller-Bauanleitung für Speecher unter Windows (MSYS2 UCRT64).
#
#   pyinstaller packaging/windows/speecher.spec
#
# whisper.cpp wird danach vom Build-Skript nach dist/Speecher/_internal/whisper kopiert.
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))  # noqa: F821 (SPECPATH kommt von PyInstaller)

a = Analysis(  # noqa: F821
    [os.path.join(ROOT, "speecher.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "speecher.svg"), "."),
        (os.path.join(ROOT, "jfk.wav"), "."),
    ],
    hiddenimports=["speecher_windows", "selbsttest", "certifi"],
    hooksconfig={
        "gi": {
            "icons": ["Adwaita"],
            "themes": ["Adwaita"],
            "languages": ["de", "en"],
            "module-versions": {"Gtk": "3.0"},
        },
    },
    excludes=["tkinter", "unittest", "pydoc"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Speecher",
    console=False,
    icon=os.path.join(SPECPATH, "speecher.ico"),  # noqa: F821
)
coll = COLLECT(exe, a.binaries, a.datas, name="Speecher")  # noqa: F821
