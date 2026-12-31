"""Build for the current host; Windows must be built on Windows."""
import platform
import os
import subprocess
import sys
from pathlib import Path

base = Path(__file__).resolve().parent
desktop = base.parent
arch = {"arm64": "aarch64", "aarch64": "aarch64", "amd64": "x86_64", "x86_64": "x86_64"}[platform.machine().lower()]
system = platform.system()
suffix = {"Darwin": "apple-darwin", "Windows": "pc-windows-msvc", "Linux": "unknown-linux-gnu"}[system]
name = f"desktop-service-{arch}-{suffix}"
extra = []
if system == "Windows":
    dll_dir = Path(os.environ["POC_WEASYPRINT_DLL_DIR"])
    dlls = sorted(dll_dir.glob("*.dll"))
    if not dlls:
        raise RuntimeError("No PDF runtime DLLs found in POC_WEASYPRINT_DLL_DIR")
    for dll in dlls:
        extra += ["--add-binary", f"{dll}{os.pathsep}."]
subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--name", name, "--collect-all", "weasyprint", "--collect-all", "uvicorn", *extra, "--distpath", str(desktop / "src-tauri/binaries"), "--workpath", str(desktop / "build/sidecar"), "--specpath", str(desktop / "build"), str(base / "main.py")], check=True)
