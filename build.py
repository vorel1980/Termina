"""
Build script for Termina — creates a distributable exe using PyInstaller.

Usage:
    python build.py

Output:
    dist/Termina/Termina.exe
"""
import os
import subprocess
import sys

def build():
    print("Running Nuitka build with explicit excludes...")
    command = [
        sys.executable,
        "-m", "nuitka",
        "--onefile",
        "--windows-console-mode=hide",    # Hide the console
        "--include-data-dir=web=web",     # Include the web directory
        "--include-package=uvicorn",
        "--include-package=keyring.backends.Windows",
        "--include-package=winpty",
        "--include-package=clr",          # Pywebview requires pythonnet/clr to be explicitly included
        "--disable-plugin=pywebview",     # Disable the broken pywebview plugin
        "--include-package=webview",      # Include all of pywebview manually
        # Explicitly tell Nuitka NOT to follow imports into huge GUI frameworks
        # to prevent the compilation from taking 20 minutes
        "--nofollow-import-to=PyQt5",
        "--nofollow-import-to=PyQt6",
        "--nofollow-import-to=PySide2",
        "--nofollow-import-to=PySide6",
        "--nofollow-import-to=cefpython3",
        "--nofollow-import-to=gi",        # GTK
        "--nofollow-import-to=wx",        # wxPython
        "--output-dir=dist",              # Output to the dist folder
        "--windows-icon-from-ico=web/favicon.ico",
        "main.py"
    ]
    
    print(f"Executing: {' '.join(command)}")
    subprocess.run(command, check=True)
    
    # Rename main.exe to Termina.exe
    exe_path = os.path.join("dist", "main.exe")
    new_exe_path = os.path.join("dist", "Termina.exe")
    if os.path.exists(exe_path):
        if os.path.exists(new_exe_path):
            os.remove(new_exe_path)
        os.rename(exe_path, new_exe_path)
    
    print(f"Build complete! Executable is at {new_exe_path}")

if __name__ == "__main__":
    build()
