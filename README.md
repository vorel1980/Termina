# Termina

Termina is a blazing-fast, lightweight SSH client built with Python and web technologies. It is designed as a minimalist, resource-friendly alternative to heavy applications like MobaXterm.

It leverages the native Windows OpenSSH client and ConPTY (Console Pseudo-Terminal) to render true terminal emulation with zero overhead, all wrapped in a sleek, glassmorphic UI.

## Features
- **Lightweight:** Uses `pywebview` (Edge WebView2) instead of Electron to ensure minimal memory footprint.
- **Native SSH:** Leverages the built-in Windows OpenSSH client. No heavy bundled environments like Cygwin.
- **Tabbed Interface:** Seamlessly manage multiple SSH sessions in one window.
- **MobaXterm Import:** One-click import of your saved `MobaXterm.ini` bookmarks.
- **Security:** Does not save or ask for passwords in plaintext; relies on your SSH config, keys, or standard interactive prompts.

## Prerequisites
- Python 3.10+
- Windows 10/11 (Requires ConPTY support and Edge WebView2)

## Installation

1. Clone this repository.
2. Install the required Python packages:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the application:
   ```bash
   python main.py
   ```

## Building Executable

To build a standalone executable for Windows, this project uses **Nuitka**. Do not use PyInstaller, as its bootloader causes Ctrl+C conflict crashes with the native Windows ConPTY backend.

Run the build script:
```bash
python build.py
```
The compiled executable will be located at `dist\main.dist\Termina.exe`.

## Architecture
- **Backend:** Python + FastAPI (Hosts the WebSockets and static files).
- **PTY Management:** `pywinpty` handles spawning `ssh.exe` and translating terminal dimensions and I/O.
- **Frontend:** Vanilla JavaScript + HTML/CSS for a dependency-free, snappy UI.
- **Terminal Rendering:** `xterm.js` handles the raw ANSI escape code rendering.

## License
This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
