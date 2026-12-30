# PyInstaller recipe. Run build_exe.ps1 instead of using this directly.
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [("app/ui/styles", "app/ui/styles")]
binaries, hidden = [], ["sounddevice", "keyring.backends.Windows", "pymysql"]
for package in ("piper_tts", "winrt", "_sounddevice_data", "certifi"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hidden += h
hidden += collect_submodules("app")

a = Analysis(["run_sanika.py"], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["pytest", "tkinter", "matplotlib", "PIL", "IPython", "config", "brain", "skills",
                       "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Sanika", console=False, upx=False,
          icon="app/ui/styles/sanika.ico")
COLLECT(exe, a.binaries, a.datas, name="Sanika", upx=False)
