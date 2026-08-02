"""
Termina - Main Entry Point
Launches the FastAPI backend server and opens the pywebview native window.
"""
import ctypes
import webview
import threading
import uvicorn
import socket
import os
import sys
from pty_server import app

# Debug mode: set TERMINA_DEBUG=1 env var or pass --debug flag to keep console visible
DEBUG = os.environ.get("TERMINA_DEBUG") == "1" or "--debug" in sys.argv

# Hide the console window unless in debug mode
if getattr(sys, 'frozen', False):
    # If we are a PyInstaller windowed app, we have NO console.
    # ConPTY requires a host console. We allocate a fresh one that doesn't have the bootloader issues.
    ctypes.windll.kernel32.AllocConsole()

if not DEBUG:
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass

if DEBUG:
    print(f"[TERMINA] Debug mode ON")
    print(f"[TERMINA] Python: {sys.executable}")
    print(f"[TERMINA] Frozen: {getattr(sys, 'frozen', False)}")
    print(f"[TERMINA] _MEIPASS: {getattr(sys, '_MEIPASS', 'N/A')}")


def get_free_port():
    """
    Finds a dynamically available port on the system to run the local FastAPI server.
    This prevents conflicts if port 8000 is already in use by another application.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("", 0))
    s.listen(1)
    port = s.getsockname()[1]
    s.close()
    return port


def start_server(port):
    """
    Runs the FastAPI Uvicorn server in a background thread.
    This server hosts the static web files and the WebSocket endpoints.
    """
    log_level = "info" if DEBUG else "error"
    if DEBUG:
        print(f"[TERMINA] Starting uvicorn on port {port} (log_level={log_level})")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level=log_level)


if __name__ == '__main__':
    # 1. Grab a free port and start the backend server
    port = get_free_port()
    t = threading.Thread(target=start_server, args=(port,), daemon=True)
    t.start()

    # 2. Give the server a brief moment to initialize
    import time
    time.sleep(0.5)

    # 3. Launch the native window — NO js_api to avoid blocking the GUI thread
    base_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    ICON_PATH = os.path.join(base_dir, "web", "favicon.ico")

    if DEBUG:
        print(f"[TERMINA] Base dir: {base_dir}")
        print(f"[TERMINA] Icon path: {ICON_PATH}")
        print(f"[TERMINA] Opening window at http://127.0.0.1:{port}/")

    window = webview.create_window(
        'Termina - Lightweight SSH',
        f'http://127.0.0.1:{port}/',
        width=1024,
        height=768,
        background_color='#1e1e1e'
    )

    def set_icon():
        """Sets the native Windows title bar icon after the window has loaded."""
        try:
            # Access the underlying WinForms Form object
            form = window.gui.BrowserView.instances[window.uid]
            import clr
            clr.AddReference('System.Drawing')
            from System.Drawing import Icon
            form.Icon = Icon(ICON_PATH)
        except Exception as e:
            print(f"Could not set icon: {e}")

    window.events.loaded += set_icon

    # Disable debug mode to prevent the F12 developer console from popping up
    webview.start(debug=DEBUG)

    # 4. Force-exit when the window closes so the daemon server thread dies immediately
    os._exit(0)
