"""
Termina - Backend Server
FastAPI application that:
  1. Serves the frontend static files (HTML/CSS/JS)
  2. Provides REST endpoints for session management (save/load/import)
  3. Provides WebSocket endpoints that bridge xterm.js to Windows ConPTY

Passwords are stored securely in Windows Credential Manager via the `keyring` library,
never in sessions.json or anywhere on disk in readable form.
"""
import asyncio
import keyring
import keyring.backends.Windows
keyring.set_keyring(keyring.backends.Windows.WinVaultKeyring())
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from winpty import PtyProcess
import os
import json

# Initialize FastAPI application
app = FastAPI()

# User data directory — stored in %APPDATA%/Termina so the app folder stays clean for distribution
DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Termina")
os.makedirs(DATA_DIR, exist_ok=True)
SESSIONS_FILE = os.path.join(DATA_DIR, "sessions.json")

# Service name used to namespace our passwords in Windows Credential Manager
KEYRING_SERVICE = "termina-ssh"

# ─── Session Management REST Endpoints ───────────────────────────────────────

def _load_sessions():
    """Reads saved sessions from the JSON file on disk (no passwords here)."""
    if os.path.exists(SESSIONS_FILE):
        try:
            with open(SESSIONS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []


def _save_sessions(sessions):
    """Writes the sessions list to the JSON file on disk (no passwords here)."""
    with open(SESSIONS_FILE, "w", encoding="utf-8") as f:
        json.dump(sessions, f, indent=4)


@app.get("/api/sessions")
async def get_sessions():
    """Returns all saved SSH sessions with a flag indicating if a password exists."""
    sessions = _load_sessions()
    needs_save = False
    result = []
    for s in sessions:
        entry = {**s}
        if "has_password" not in s:
            # Check Windows Credential Manager for a stored password and cache it
            s["has_password"] = keyring.get_password(KEYRING_SERVICE, s["name"]) is not None
            needs_save = True
        entry["has_password"] = s["has_password"]
        result.append(entry)
        
    if needs_save:
        _save_sessions(sessions)
        
    return JSONResponse(result)


@app.get("/api/sessions/{name}/password")
async def get_session_password(name: str):
    """Retrieves the password from Windows Credential Manager at connect time."""
    password = keyring.get_password(KEYRING_SERVICE, name)
    return JSONResponse({"password": password or ""})


@app.delete("/api/sessions/{name}")
async def delete_session_endpoint(name: str):
    """Deletes a saved session and its password from Windows Credential Manager."""
    sessions = _load_sessions()
    sessions = [s for s in sessions if s["name"] != name]
    _save_sessions(sessions)
    # Remove password from credential store
    try:
        keyring.delete_password(KEYRING_SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass  # No password was stored — that's fine
        
    result = []
    for s in sessions:
        entry = {**s}
        entry["has_password"] = s.get("has_password", False)
        result.append(entry)
    return JSONResponse(result)


@app.post("/api/sessions")
async def save_session_endpoint(data: dict):
    """Saves a new session or updates an existing one. Password goes to Windows Credential Manager."""
    name = data.get("name", "")
    host = data.get("host", "")
    port = data.get("port", "22")
    user = data.get("user", "")
    password = data.get("password", "")

    sessions = _load_sessions()
    found = False
    for s in sessions:
        if s["name"] == name:
            s["host"] = host
            s["port"] = port
            s["user"] = user
            found = True
            break

    if not found:
        sessions.append({"name": name, "host": host, "port": port, "user": user, "has_password": bool(password)})

    # Store password in Windows Credential Manager (encrypted by DPAPI)
    if password:
        keyring.set_password(KEYRING_SERVICE, name, password)
        for s in sessions:
            if s["name"] == name:
                s["has_password"] = True

    _save_sessions(sessions)

    result = []
    for s in sessions:
        entry = {**s}
        entry["has_password"] = s.get("has_password", False)
        result.append(entry)
    return JSONResponse(result)


@app.post("/api/import-moba")
async def import_moba_endpoint(file: UploadFile = File(...)):
    """
    Accepts a MobaXterm .ini file upload, parses the [Bookmarks] section,
    and merges imported sessions into the local sessions.json.
    """
    content = await file.read()
    text = content.decode("utf-8", errors="ignore")

    imported = []
    in_bookmarks = False
    for line in text.splitlines():
        line = line.strip()
        if line == "[Bookmarks]":
            in_bookmarks = True
            continue
        if in_bookmarks and line.startswith("["):
            break

        if in_bookmarks and "=" in line:
            key, val = line.split("=", 1)
            if val == "Folder" or key == "SubRep":
                continue

            # MobaXterm bookmark format: #109#0%Host%Port%Username%...
            if "%" in val:
                parts = val.split("%")
                if len(parts) >= 4:
                    host = parts[1]
                    port = parts[2]
                    user = parts[3]
                    if host:
                        imported.append({
                            "name": key,
                            "host": host,
                            "port": port,
                            "user": user,
                            "has_password": False
                        })

    # Merge with existing sessions, avoiding duplicates by name
    current = _load_sessions()
    existing_names = {s["name"] for s in current}
    for s in imported:
        if s["name"] not in existing_names:
            current.append(s)

    _save_sessions(current)
    return JSONResponse(current)


# ─── Static Files & Index ────────────────────────────────────────────────────

# When running from a PyInstaller bundle, files are extracted to a temp dir (_MEIPASS)
import sys
BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(BASE_DIR, "web")

# Mount AFTER the API routes so /api/* doesn't get caught by the static handler
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
async def read_index():
    """Serves the main frontend application entrypoint."""
    return FileResponse(os.path.join(WEB_DIR, "index.html"))


# ─── WebSocket PTY Bridge ────────────────────────────────────────────────────

# Global dictionary to track active pseudo-terminal sessions
active_ptys = {}

# Debug flag — mirrors main.py
import sys as _sys
_DEBUG = os.environ.get("TERMINA_DEBUG") == "1" or "--debug" in _sys.argv

def _log(msg):
    """Print debug message to console if debug mode is enabled."""
    if _DEBUG:
        print(f"[PTY] {msg}", flush=True)


@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """
    WebSocket endpoint that bridges the xterm.js frontend with a Windows ConPTY.
    Spawns a process (ssh.exe, cmd.exe, etc.) and streams I/O bidirectionally.
    """
    await websocket.accept()
    _log(f"WebSocket accepted: session={session_id}")

    # Wait for the initial connection configuration from the frontend
    config_raw = await websocket.receive_text()
    config = json.loads(config_raw)
    _log(f"Config received: cmd={config.get('cmd')}, cols={config.get('cols')}, rows={config.get('rows')}, has_password={bool(config.get('password'))}")

    cmd = config.get("cmd", "cmd.exe")
    cols = config.get("cols", 80)
    rows = config.get("rows", 24)
    password = config.get("password", "")  # Optional password for auto-type

    # When running from a frozen PyInstaller exe, CWD is the _MEIPASS temp dir.
    # SSH needs a sane working directory and HOME to find ~/.ssh/known_hosts.
    home_dir = os.path.expanduser("~")
    spawn_env = os.environ.copy()
    spawn_env["HOME"] = home_dir
    spawn_env["USERPROFILE"] = home_dir

    # Spawn the native Pseudo-Terminal using winpty
    try:
        import shutil, ctypes
        # Split into executable + args
        cmd_parts = cmd.split()
        exe = shutil.which(cmd_parts[0])
        if not exe:
            exe = cmd_parts[0]
        cmdline = " " + " ".join(cmd_parts[1:]) if len(cmd_parts) > 1 else ""

        # Prevent PyInstaller's console Ctrl handler from killing child processes
        # SetConsoleCtrlHandler(NULL, TRUE) causes the process to ignore Ctrl+C
        # which prevents STATUS_CONTROL_C_EXIT (0xC000013A) in child processes
        try:
            ctypes.windll.kernel32.SetConsoleCtrlHandler(None, True)
            _log("Disabled console Ctrl handler")
        except Exception as e:
            _log(f"Could not disable Ctrl handler: {e}")

        # Use low-level PTY directly to avoid PtyProcess quoting issues
        from winpty._winpty import PTY as _PTY
        # Use ConPTY backend (2) — much faster, native, and avoids keyboard mapping issues.
        backend = int(os.environ.get("PYWINPTY_BACKEND", 2))

        # Windows ssh.exe has severe bugs ignoring ConPTY resize and mouse events 
        # if spawned directly or via 'cmd.exe /c'. 
        # The ultimate workaround is to spawn a pure interactive cmd.exe and "type" the command.
        exe = shutil.which("cmd.exe") or "cmd.exe"
            
        _log(f"Spawning PTY: exe={exe}, backend={backend}, ({rows}x{cols}), cwd={home_dir}")

        raw_pty = _PTY(cols, rows, backend=backend)

        # Build environment string (null-separated key=value pairs)
        env_str = "\0".join(f"{k}={v}" for k, v in spawn_env.items()) + "\0"

        raw_pty.spawn(exe, cwd=home_dir, env=env_str)

        proc = PtyProcess(raw_pty)
        proc.argv = ["cmd.exe"]
        proc._winsize = (rows, cols)
        
        # Inject the command into the interactive shell buffer
        if cmd and cmd != "cmd.exe":
            if cmd.startswith("ssh"):
                # Append exit so the terminal tab closes when the SSH session ends
                proc.write(f"{cmd} && exit\r")
            else:
                proc.write(f"{cmd}\r")
        _log(f"PTY spawned OK, pid={proc.pid}")
    except Exception as e:
        _log(f"PTY spawn FAILED: {e}")
        await websocket.send_text(f"Failed to start: {e}\r\n")
        await websocket.close()
        return

    active_ptys[session_id] = proc

    async def read_from_pty():
        """Reads output from the PTY and sends it over the WebSocket to xterm.js."""
        nonlocal password
        loop = asyncio.get_running_loop()
        output_buffer = ""  # Small buffer to detect password prompts
        _log("read_from_pty started")
        while True:
            try:
                # PTY read is blocking, so run in an executor to avoid blocking the event loop
                data = await loop.run_in_executor(None, proc.read, 4096)
                if not data:
                    _log("read_from_pty: got empty data, breaking")
                    break
                await websocket.send_text(data)

                # Auto-type password when SSH prompts for it (only once)
                if password:
                    output_buffer += data.lower()
                    # Keep buffer small — only care about recent output
                    output_buffer = output_buffer[-200:]
                    if "password:" in output_buffer or "password for" in output_buffer:
                        _log("Password prompt detected! Auto-typing...")
                        # Small delay to let the prompt fully render
                        await asyncio.sleep(0.3)
                        proc.write(password + "\r")
                        password = ""  # Clear from memory after use
                        output_buffer = ""
                        _log("Password sent and cleared")

            except EOFError:
                # Log the exit code to understand why the process died
                try:
                    exit_code = proc.wait()
                    _log(f"read_from_pty: EOFError, exit_code={exit_code}")
                except Exception:
                    _log("read_from_pty: EOFError (could not get exit code)")
                try:
                    await websocket.send_text("\r\n\r\n[Process Exited]\r\n")
                except Exception:
                    pass
                break
            except Exception as e:
                _log(f"read_from_pty: exception: {e}")
                break

    async def write_to_pty():
        """Reads input from the WebSocket (keystrokes) and writes it to the PTY."""
        _log("write_to_pty started")
        try:
            while True:
                data = await websocket.receive_text()

                # Check for special resize commands sent by the frontend
                if data.startswith("RESIZE:"):
                    parts = data.split(":")
                    if len(parts) == 3:
                        c, r = int(parts[1]), int(parts[2])
                        proc.setwinsize(r, c)
                else:
                    proc.write(data)
        except WebSocketDisconnect:
            pass
        except Exception as e:
            _log(f"write_to_pty: exception: {e}")

    # Run read and write concurrently; stop when either finishes
    task1 = asyncio.create_task(read_from_pty())
    task2 = asyncio.create_task(write_to_pty())

    done, pending = await asyncio.wait(
        [task1, task2],
        return_when=asyncio.FIRST_COMPLETED
    )

    for task in pending:
        task.cancel()

    # Cleanup
    if proc.isalive():
        proc.terminate()
    active_ptys.pop(session_id, None)
    _log(f"Session {session_id} cleaned up")

