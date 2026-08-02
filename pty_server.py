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
    result = []
    for s in sessions:
        entry = {**s}
        # Check Windows Credential Manager for a stored password
        entry["has_password"] = keyring.get_password(KEYRING_SERVICE, s["name"]) is not None
        result.append(entry)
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
        entry["has_password"] = keyring.get_password(KEYRING_SERVICE, s["name"]) is not None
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
        sessions.append({"name": name, "host": host, "port": port, "user": user})

    _save_sessions(sessions)

    # Store password in Windows Credential Manager (encrypted by DPAPI)
    if password:
        keyring.set_password(KEYRING_SERVICE, name, password)

    result = []
    for s in sessions:
        entry = {**s}
        entry["has_password"] = keyring.get_password(KEYRING_SERVICE, s["name"]) is not None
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
                            "user": user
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


@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """
    WebSocket endpoint that bridges the xterm.js frontend with a Windows ConPTY.
    Spawns a process (ssh.exe, cmd.exe, etc.) and streams I/O bidirectionally.
    """
    await websocket.accept()

    # Wait for the initial connection configuration from the frontend
    config_raw = await websocket.receive_text()
    config = json.loads(config_raw)

    cmd = config.get("cmd", "cmd.exe")
    cols = config.get("cols", 80)
    rows = config.get("rows", 24)
    password = config.get("password", "")  # Optional password for auto-type

    # Spawn the native Pseudo-Terminal using winpty
    try:
        proc = PtyProcess.spawn(cmd, dimensions=(rows, cols))
    except Exception as e:
        await websocket.send_text(f"Failed to start: {e}\r\n")
        await websocket.close()
        return

    active_ptys[session_id] = proc

    async def read_from_pty():
        """Reads output from the PTY and sends it over the WebSocket to xterm.js."""
        nonlocal password
        loop = asyncio.get_running_loop()
        output_buffer = ""  # Small buffer to detect password prompts
        while True:
            try:
                # PTY read is blocking, so run in an executor to avoid blocking the event loop
                data = await loop.run_in_executor(None, proc.read, 4096)
                if not data:
                    break
                await websocket.send_text(data)

                # Auto-type password when SSH prompts for it (only once)
                if password:
                    output_buffer += data.lower()
                    # Keep buffer small — only care about recent output
                    output_buffer = output_buffer[-200:]
                    if "password:" in output_buffer or "password for" in output_buffer:
                        proc.write(password + "\n")
                        password = ""  # Clear from memory after use
                        output_buffer = ""

            except EOFError:
                try:
                    await websocket.send_text("\r\n\r\n[Process Exited]\r\n")
                except Exception:
                    pass
                break
            except Exception:
                break

    async def write_to_pty():
        """Reads input from the WebSocket (keystrokes) and writes it to the PTY."""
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
        except Exception:
            pass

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
