"""
Build script for Termina — creates a single-file .exe using PyInstaller.

Usage:
    python build.py

Output:
    dist/Termina.exe
"""
import PyInstaller.__main__
import os

# Paths
here = os.path.dirname(os.path.abspath(__file__))
icon = os.path.join(here, "web", "favicon.ico")
web_dir = os.path.join(here, "web")

PyInstaller.__main__.run([
    "main.py",
    "--name=Termina",
    "--onefile",
    "--windowed",                       # No console window
    f"--icon={icon}",                   # .exe icon
    f"--add-data=web{os.pathsep}web",   # Bundle the entire web/ folder
    "--hidden-import=keyring.backends.Windows",
    "--hidden-import=uvicorn.logging",
    "--hidden-import=uvicorn.loops",
    "--hidden-import=uvicorn.loops.auto",
    "--hidden-import=uvicorn.protocols",
    "--hidden-import=uvicorn.protocols.http",
    "--hidden-import=uvicorn.protocols.http.auto",
    "--hidden-import=uvicorn.protocols.websockets",
    "--hidden-import=uvicorn.protocols.websockets.auto",
    "--hidden-import=uvicorn.lifespan",
    "--hidden-import=uvicorn.lifespan.on",
    "--hidden-import=uvicorn.lifespan.off",
    "--noconfirm",
    "--clean",
])
