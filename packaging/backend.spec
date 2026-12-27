# PyInstaller: сервер Story Studio одной папкой (storystudio-backend/storystudio-backend.exe + _internal).
# Сборка — packaging/build.py, не вручную.
from PyInstaller.utils.hooks import collect_submodules

hidden = (collect_submodules("storystudio") + collect_submodules("uvicorn") + collect_submodules("keyring.backends")
          + ["tkinter", "tkinter.filedialog", "win32ctypes.core"])

a = Analysis([SPECPATH + "/entry.py"], pathex=[SPECPATH + "/../backend/src"], hiddenimports=hidden,
             excludes=["pytest", "matplotlib", "IPython"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="storystudio-backend", console=True,
          icon=SPECPATH + "/../app/src-tauri/icons/icon.ico", upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="storystudio-backend", upx=False)
