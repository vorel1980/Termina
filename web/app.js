/**
 * Termina - Frontend Application Logic
 * Manages the UI state, xterm.js terminal instances, and WebSocket connections.
 * All backend communication uses standard fetch() calls to REST endpoints.
 */

const sessions = {};
let activeSessionId = null;

const connectBtn = document.getElementById('connect-btn');
const cmdBtn = document.getElementById('cmd-btn');
const hostInput = document.getElementById('host');
const passwordInput = document.getElementById('password');
const sessionList = document.getElementById('session-list');
const terminalContainer = document.getElementById('terminal-container');
const emptyState = document.querySelector('.empty-state');
const savedSessionList = document.getElementById('saved-session-list');
const importBtn = document.getElementById('import-btn');
const importFile = document.getElementById('import-file');

// Search elements
const searchBar = document.getElementById('search-bar');
const searchInput = document.getElementById('search-input');
const searchPrev = document.getElementById('search-prev');
const searchNext = document.getElementById('search-next');
const searchClose = document.getElementById('search-close');

/**
 * Generates a short, random alphanumeric ID for session tracking.
 */
function generateId() {
    return Math.random().toString(36).substr(2, 9);
}

// ─── Saved Sessions ─────────────────────────────────────────────────────────

/**
 * Renders the saved sessions list in the sidebar.
 */
function renderSavedSessions(savedSessions) {
    savedSessionList.innerHTML = '';
    if (!savedSessions || savedSessions.length === 0) {
        savedSessionList.innerHTML = '<div style="padding: 10px; color: #666; font-size: 0.8rem;">No saved sessions.</div>';
        return;
    }

    savedSessions.forEach(s => {
        const div = document.createElement('div');
        div.className = 'session-item';
        div.style.padding = '6px 10px';

        let portStr = s.port && s.port !== '22' ? ` -p ${s.port}` : '';
        let userStr = s.user ? `${s.user}@` : '';
        let cmd = `ssh -t ${userStr}${s.host}${portStr}`;
        let lockIcon = s.has_password ? ' 🔑' : '';

        div.innerHTML = `
            <span class="session-name-label" style="font-size: 0.85rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1;" title="${cmd}">
                <span style="color: #69f0ae;">&#9654;</span> ${s.name}${lockIcon}
            </span>
            <span class="saved-session-actions" style="display: flex; gap: 2px; margin-left: 4px;">
                <button class="close-btn edit-pwd-btn" title="Set password">✏️</button>
                <button class="close-btn del-saved-btn" title="Delete session">&times;</button>
            </span>
        `;

        // Click the session name → connect
        div.querySelector('.session-name-label').addEventListener('click', () => {
            fetch(`/api/sessions/${encodeURIComponent(s.name)}/password`)
                .then(r => r.json())
                .then(data => {
                    createSession(cmd, s.name, data.password || '');
                })
                .catch(() => {
                    createSession(cmd, s.name, '');
                });
        });

        // Click ✏️ → prompt for password and save it
        div.querySelector('.edit-pwd-btn').addEventListener('click', (e) => {
            e.stopPropagation();
            const pw = prompt(`Set password for "${s.name}":`);
            if (pw !== null) {
                saveSession(s.name, s.host, s.port || '22', s.user || '', pw);
            }
        });

        // Click × → delete saved session
        div.querySelector('.del-saved-btn').addEventListener('click', (e) => {
            e.stopPropagation();
            fetch(`/api/sessions/${encodeURIComponent(s.name)}`, { method: 'DELETE' })
                .then(r => r.json())
                .then(renderSavedSessions)
                .catch(() => {});
        });

        savedSessionList.appendChild(div);
    });
}

/**
 * Fetches saved sessions from the backend and renders them.
 */
function loadSavedSessions() {
    fetch('/api/sessions')
        .then(r => r.json())
        .then(renderSavedSessions)
        .catch(() => {});
}

/**
 * Saves a session to the backend (by name, host, port, user, password).
 */
function saveSession(name, host, port, user, password) {
    fetch('/api/sessions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, host, port, user, password })
    })
        .then(r => r.json())
        .then(renderSavedSessions)
        .catch(() => {});
}

// Load saved sessions on page load
loadSavedSessions();

// ─── Terminal Session Management ─────────────────────────────────────────────

/**
 * Spawns a new terminal session.
 * @param {string} cmdString - The command to run in the PTY.
 * @param {string} name - The human-readable name for the session tab.
 * @param {string} password - Optional password to auto-type on SSH prompt.
 */
function createSession(cmdString, name, password) {
    const sessionId = generateId();

    // Create sidebar tab element
    const sessionItem = document.createElement('div');
    sessionItem.className = 'session-item';
    sessionItem.innerHTML = `
        <span class="session-name">${name}</span>
        <button class="close-btn">&times;</button>
    `;

    // Create terminal wrapper
    const termWrapper = document.createElement('div');
    termWrapper.className = 'terminal-wrapper';
    termWrapper.id = `term-${sessionId}`;

    sessionList.appendChild(sessionItem);
    terminalContainer.appendChild(termWrapper);

    // Initialize xterm.js
    const term = new Terminal({
        cursorBlink: true,
        rightClickSelectsWord: true,
        theme: {
            background: '#121212',
            foreground: '#e0e0e0',
            cursor: '#5c6bc0',
            black: '#121212',
            red: '#ff5252',
            green: '#69f0ae',
            yellow: '#ffd740',
            blue: '#448aff',
            magenta: '#e040fb',
            cyan: '#18ffff',
            white: '#ffffff'
        },
        fontFamily: 'Consolas, "Courier New", monospace',
        fontSize: 14
    });

    const fitAddon = new FitAddon.FitAddon();
    term.loadAddon(fitAddon);
    const searchAddon = new SearchAddon.SearchAddon();
    term.loadAddon(searchAddon);
    term.open(termWrapper);

    // Connect WebSocket to backend PTY
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/${sessionId}`;
    const socket = new WebSocket(wsUrl);

    // Send resize to backend whenever xterm's cols/rows change
    term.onResize((size) => {
        if (socket.readyState === WebSocket.OPEN) {
            socket.send(`RESIZE:${size.cols}:${size.rows}`);
        }
    });

    socket.onopen = () => {
        termWrapper.style.visibility = 'visible';
        fitAddon.fit();

        const config = {
            cmd: cmdString,
            cols: term.cols,
            rows: term.rows,
            password: password || ''
        };
        socket.send(JSON.stringify(config));
        termWrapper.style.visibility = '';
        term.focus();
    };

    const attachAddon = new AttachAddon.AttachAddon(socket);
    term.loadAddon(attachAddon);

    // Handle window resize
    window.addEventListener('resize', () => {
        if (activeSessionId === sessionId) {
            sessions[sessionId].fit.fit();
        }
    });

    const sessionData = {
        id: sessionId,
        item: sessionItem,
        wrapper: termWrapper,
        term: term,
        fit: fitAddon,
        search: searchAddon,
        socket: socket
    };

    sessions[sessionId] = sessionData;

    // Click to switch tab
    sessionItem.addEventListener('click', (e) => {
        if (!e.target.classList.contains('close-btn')) {
            switchToSession(sessionId);
        }
    });

    // Click X to close tab
    sessionItem.querySelector('.close-btn').addEventListener('click', () => {
        closeSession(sessionId);
    });

    switchToSession(sessionId);
}

/**
 * Switches the active UI tab to the specified session ID.
 */
function switchToSession(sessionId) {
    if (activeSessionId && sessions[activeSessionId]) {
        sessions[activeSessionId].item.classList.remove('active');
        sessions[activeSessionId].wrapper.classList.remove('active');
    }

    activeSessionId = sessionId;

    if (sessionId && sessions[sessionId]) {
        emptyState.style.display = 'none';
        sessions[sessionId].item.classList.add('active');
        sessions[sessionId].wrapper.classList.add('active');
        sessions[sessionId].fit.fit();
        sessions[sessionId].term.focus();
    } else {
        emptyState.style.display = 'block';
    }
}

/**
 * Closes an active session, terminates its WebSocket, and removes UI elements.
 */
function closeSession(sessionId) {
    const session = sessions[sessionId];
    if (session) {
        if (session.socket.readyState === WebSocket.OPEN) {
            session.socket.close();
        }
        session.term.dispose();
        session.item.remove();
        session.wrapper.remove();
        delete sessions[sessionId];

        if (activeSessionId === sessionId) {
            const remaining = Object.keys(sessions);
            if (remaining.length > 0) {
                switchToSession(remaining[remaining.length - 1]);
            } else {
                switchToSession(null);
            }
        }
    }
}

// ─── Copy / Paste Support ────────────────────────────────────────────────────

/**
 * Shows a custom right-click context menu on the terminal area.
 */
function showContextMenu(x, y) {
    // Remove any existing menu
    removeContextMenu();

    const menu = document.createElement('div');
    menu.className = 'ctx-menu';
    menu.style.left = x + 'px';
    menu.style.top = y + 'px';

    const session = sessions[activeSessionId];
    const hasSelection = session && session.term.hasSelection();

    // Copy selection
    const copyItem = document.createElement('div');
    copyItem.className = 'ctx-menu-item';
    copyItem.innerHTML = `Copy selection <span class="shortcut">Ctrl+Shift+C</span>`;
    copyItem.style.opacity = hasSelection ? '1' : '0.4';
    copyItem.addEventListener('click', () => {
        if (hasSelection) {
            navigator.clipboard.writeText(session.term.getSelection());
        }
        removeContextMenu();
    });

    // Copy all buffer
    const copyAllItem = document.createElement('div');
    copyAllItem.className = 'ctx-menu-item';
    copyAllItem.innerHTML = 'Copy all output';
    copyAllItem.addEventListener('click', () => {
        if (session) {
            const buffer = session.term.buffer.active;
            let text = '';
            for (let i = 0; i < buffer.length; i++) {
                const line = buffer.getLine(i);
                if (line) text += line.translateToString(true) + '\n';
            }
            navigator.clipboard.writeText(text.trimEnd());
        }
        removeContextMenu();
    });

    // Paste
    const pasteItem = document.createElement('div');
    pasteItem.className = 'ctx-menu-item';
    pasteItem.innerHTML = `Paste <span class="shortcut">Ctrl+Shift+V</span>`;
    pasteItem.addEventListener('click', () => {
        navigator.clipboard.readText().then(text => {
            if (session && session.socket.readyState === WebSocket.OPEN) {
                session.socket.send(text);
            }
        });
        removeContextMenu();
    });

    // Separator
    const sep = document.createElement('div');
    sep.className = 'ctx-menu-separator';

    menu.appendChild(copyItem);
    menu.appendChild(copyAllItem);
    menu.appendChild(sep);
    menu.appendChild(pasteItem);

    document.body.appendChild(menu);

    // Ensure menu stays within viewport
    const rect = menu.getBoundingClientRect();
    if (rect.right > window.innerWidth) menu.style.left = (window.innerWidth - rect.width - 5) + 'px';
    if (rect.bottom > window.innerHeight) menu.style.top = (window.innerHeight - rect.height - 5) + 'px';
}

function removeContextMenu() {
    document.querySelectorAll('.ctx-menu').forEach(el => el.remove());
}

// Right-click on terminal container
terminalContainer.addEventListener('contextmenu', (e) => {
    e.preventDefault();
    if (activeSessionId) {
        showContextMenu(e.clientX, e.clientY);
    }
});

// Click anywhere to dismiss context menu
document.addEventListener('click', (e) => {
    if (!e.target.closest('.ctx-menu')) {
        removeContextMenu();
    }
});

// Keyboard shortcuts: Ctrl+Shift+C = copy, Ctrl+Shift+V = paste, Ctrl+Shift+F = search
document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.shiftKey) {
        if (e.key === 'F' || e.key === 'f') {
            e.preventDefault();
            showSearchBar();
        } else if (activeSessionId) {
            const session = sessions[activeSessionId];
            if (e.key === 'C' || e.key === 'c') {
                e.preventDefault();
                if (session && session.term.hasSelection()) {
                    navigator.clipboard.writeText(session.term.getSelection());
                }
            }
            if (e.key === 'V' || e.key === 'v') {
                e.preventDefault();
                navigator.clipboard.readText().then(text => {
                    if (session && session.socket.readyState === WebSocket.OPEN) {
                        session.socket.send(text);
                    }
                });
            }
        }
    }
});

// ─── Event Listeners ─────────────────────────────────────────────────────────

// Connect SSH button
connectBtn.addEventListener('click', () => {
    const host = hostInput.value.trim();
    const password = passwordInput.value;
    if (host) {
        createSession(`ssh -t ${host}`, host, password);

        // Auto-save the manually connected session
        let h = host, u = "";
        if (host.includes("@")) {
            const parts = host.split("@");
            u = parts[0];
            h = parts[1];
        }
        saveSession(host, h, "22", u, password);

        hostInput.value = '';
        passwordInput.value = '';
    }
});

// Enter key in host input or password input
hostInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') connectBtn.click();
});
passwordInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') connectBtn.click();
});

// Open local CMD button
cmdBtn.addEventListener('click', () => {
    createSession('cmd.exe', 'Local CMD', '');
});

// Import MobaXterm button — triggers hidden file input
importBtn.addEventListener('click', () => {
    importFile.click();
});

// Handle MobaXterm .ini file upload
importFile.addEventListener('change', (e) => {
    const file = e.target.files[0];
    if (!file) return;

    const formData = new FormData();
    formData.append('file', file);

    importBtn.textContent = 'Importing...';
    fetch('/api/import-moba', { method: 'POST', body: formData })
        .then(r => r.json())
        .then(data => {
            renderSavedSessions(data);
            importBtn.textContent = 'Import Moba';
        })
        .catch(() => {
            importBtn.textContent = 'Import Moba';
        });

    importFile.value = '';
});

// ─── Search & Zoom Features ──────────────────────────────────────────────────

// Zoom terminal on Ctrl+MouseWheel
terminalContainer.addEventListener('wheel', (e) => {
    if (e.ctrlKey && activeSessionId) {
        e.preventDefault();
        e.stopPropagation();
        
        const session = sessions[activeSessionId];
        let currentSize = session.term.options.fontSize;
        if (e.deltaY < 0) {
            currentSize += 1;
        } else {
            currentSize -= 1;
        }
        
        if (currentSize < 6) currentSize = 6;
        if (currentSize > 60) currentSize = 60;
        
        session.term.options.fontSize = currentSize;
        
        // Let the browser paint the new font size before fitting
        requestAnimationFrame(() => {
            requestAnimationFrame(() => {
                session.fit.fit();
            });
        });
    }
}, { capture: true, passive: false });

// Search UI logic
function showSearchBar() {
    searchBar.classList.remove('hidden');
    searchInput.focus();
    searchInput.select();
}

function hideSearchBar() {
    searchBar.classList.add('hidden');
    if (activeSessionId && sessions[activeSessionId]) {
        sessions[activeSessionId].term.focus();
    }
}

function doSearch(next = true) {
    if (!activeSessionId || !sessions[activeSessionId]) return;
    const searchAddon = sessions[activeSessionId].search;
    const val = searchInput.value;
    if (!val) return;
    
    if (next) {
        searchAddon.findNext(val);
    } else {
        searchAddon.findPrevious(val);
    }
}

searchClose.addEventListener('click', hideSearchBar);
searchNext.addEventListener('click', () => doSearch(true));
searchPrev.addEventListener('click', () => doSearch(false));

searchInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
        doSearch(!e.shiftKey);
    } else if (e.key === 'Escape') {
        hideSearchBar();
    }
});
