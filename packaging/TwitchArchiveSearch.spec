# PyInstaller spec. Build with:  pyinstaller packaging/TwitchArchiveSearch.spec
import sys
from pathlib import Path

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "run_app.py")],
    pathex=[str(root)],
    datas=[(str(root / "tas" / "web"), "tas/web")],
    hiddenimports=["zstandard", "zstandard.backend_c"],
    excludes=["tkinter", "unittest", "pydoc"],
)
pyz = PYZ(a.pure)
is_mac = sys.platform == "darwin"
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="TwitchArchiveSearch",
    console=not is_mac,  # Windows/Linux: a small window that says the app is running
    icon=str(root / "packaging" / "icon.ico") if (root / "packaging" / "icon.ico").exists() else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TwitchArchiveSearch")
if is_mac:
    app = BUNDLE(coll, name="Twitch Archive Search.app", bundle_identifier="io.github.fragilebody.twitcharchivesearch",
                 info_plist={"LSUIElement": False, "CFBundleShortVersionString": "0.1.0"})
