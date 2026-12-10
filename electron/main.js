/**
 * PCOS — Electron Main Process
 */

'use strict';

const { app, BrowserWindow, shell, Menu, ipcMain, protocol, net, dialog, Notification, safeStorage } = require('electron');
const path   = require('path');
const { pathToFileURL } = require('url');
const { spawn, execFileSync } = require('child_process');
const crypto = require('crypto');
const http   = require('http');
const nodeNet = require('net');
const fs     = require('fs');

protocol.registerSchemesAsPrivileged([{
  scheme: 'pcos', privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true },
}]);

// ── Constants ────────────────────────────────────────────────────────────────
let BACKEND_PORT   = null;
let BACKEND_HEALTH = '';
const POLL_MS        = 800;
const MAX_WAIT_MS    = 45_000;
const HERE           = __dirname;                                          // .../electron/
const ROOT           = path.join(HERE, '..');
const BACKEND_DIR    = app.isPackaged ? path.join(process.resourcesPath, 'backend') : path.join(ROOT, 'backend');
const GEMINI_CREDENTIAL_PATH = () => path.join(app.getPath('userData'), 'gemini-api-key.enc');
const BACKEND_ENV    = () => ({
  ...process.env,
  PYTHONPATH: BACKEND_DIR,
  PYTHONUNBUFFERED: '1',
  PCOS_ELECTRON_AUTHORITY_TOKEN: DESKTOP_AUTHORITY_TOKEN,
  GEMINI_API_KEY: readStoredGeminiCredential() || process.env.GEMINI_API_KEY || '',
  PCOS_DB_PATH: app.isPackaged ? path.join(app.getPath('userData'), 'pcos_memory.db') : (process.env.PCOS_DB_PATH || path.join(ROOT, 'backend', 'pcos_memory.db')),
});
const ANGULAR_INDEX  = path.join(ROOT, 'frontend', 'dist', 'frontend', 'browser', 'index.html');
const ANGULAR_DIR    = path.dirname(ANGULAR_INDEX);
const LOADING_HTML   = path.join(HERE, 'loading.html');
const ERROR_HTML     = path.join(HERE, 'error.html');
const IS_DEV         = process.env.ELECTRON_DEV === '1';
const DEV_URL        = 'http://localhost:4200';
// Exists only for this Electron-main/backend lifetime. It is never exposed to
// preload or the renderer; a separately launched backend never receives it.
const DESKTOP_AUTHORITY_TOKEN = crypto.randomBytes(32).toString('base64url');

let mainWindow    = null;
let backendProc   = null;
let backendOwned  = false;  // true only if Electron spawned the backend itself
let desktopNotificationTimer = null;
const notifiedDesktopApprovalIds = new Set();

function assertSecureCredentialStorage() {
  if (!safeStorage.isEncryptionAvailable()) {
    throw new Error('OS secure credential storage is unavailable. Configure an OS keyring before saving cloud credentials.');
  }
  const selectedBackend = typeof safeStorage.getSelectedStorageBackend === 'function'
    ? safeStorage.getSelectedStorageBackend() : 'unknown';
  if (process.platform === 'linux' && selectedBackend === 'basic_text') {
    throw new Error('Linux OS keyring is unavailable. Start KWallet or Secret Service before saving cloud credentials.');
  }
}

function readStoredGeminiCredential() {
  try {
    if (!fs.existsSync(GEMINI_CREDENTIAL_PATH())) return '';
    assertSecureCredentialStorage();
    const encrypted = fs.readFileSync(GEMINI_CREDENTIAL_PATH());
    return safeStorage.decryptString(encrypted);
  } catch {
    return '';
  }
}

function writeStoredGeminiCredential(apiKey) {
  assertSecureCredentialStorage();
  const target = GEMINI_CREDENTIAL_PATH();
  if (!apiKey) {
    try { fs.unlinkSync(target); } catch (error) { if (error.code !== 'ENOENT') throw error; }
    return;
  }
  const temporary = `${target}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, safeStorage.encryptString(apiKey), { mode: 0o600 });
  fs.renameSync(temporary, target);
  try { fs.chmodSync(target, 0o600); } catch { /* Windows ACLs are inherited from userData. */ }
}

async function updateGeminiCredentialInBackend(apiKey) {
  const response = await net.fetch(
    `http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/model-provider-credential`,
    { method: 'PUT', headers: { 'content-type': 'application/json',
      'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
      body: JSON.stringify({ provider: 'gemini', api_key: apiKey }) },
  );
  if (!response.ok) throw new Error(`Backend rejected the Gemini credential (${response.status})`);
  return response.json();
}

// ── Logging ──────────────────────────────────────────────────────────────────
function log(msg) {
  const ts = new Date().toISOString().slice(11, 23);
  process.stdout.write(`[${ts}] ${msg}\n`);
  // Forward to loading page if window exists
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.executeJavaScript(
      `window.dispatchEvent(new CustomEvent('pcos-log', { detail: ${JSON.stringify(msg)} }))`
    ).catch(() => {});
  }
}

// ── Python detection ─────────────────────────────────────────────────────────
function findPython() {
  const venvCandidates = [
    path.join(process.resourcesPath, '.venv', 'bin', 'python'),
    path.join(process.resourcesPath, '.venv', 'Scripts', 'python.exe'),
    // Prefer project-root .venv first — this is the one pip installs into
    path.join(ROOT, '.venv',           'bin', 'python'),
    path.join(ROOT, '.venv',           'bin', 'python3'),
    path.join(ROOT, 'backend', 'venv', 'bin', 'python'),
    path.join(ROOT, 'backend', 'venv', 'bin', 'python3'),
  ];

  // Prefer a venv python that actually has uvicorn
  for (const p of venvCandidates) {
    if (!fs.existsSync(p)) continue;
    try {
      execFileSync(p, ['-c', 'import uvicorn'], { stdio: 'ignore', timeout: 5000 });
      log(`Found python with uvicorn: ${p}`);
      return p;
    } catch { /* try next */ }
  }

  // Fall back to system python3 / python (must also have uvicorn)
  for (const p of ['python3', 'python']) {
    try {
      execFileSync(p, ['-c', 'import uvicorn'], { stdio: 'ignore', timeout: 5000 });
      log(`Using system python with uvicorn: ${p}`);
      return p;
    } catch { /* try next */ }
  }

  // Last resort — return whatever exists and let uvicorn error surface clearly
  const fallback = venvCandidates.find(p => fs.existsSync(p)) ?? 'python3';
  log(`WARNING: No python with uvicorn found, trying: ${fallback}`);
  return fallback;
}

// ── Backend already-running check ────────────────────────────────────────────
function isBackendRunning() {
  if (!BACKEND_PORT) return Promise.resolve(false);
  return new Promise(resolve => {
    const req = http.get(`http://127.0.0.1:${BACKEND_PORT}/`, { timeout: 1500 }, res => {
      res.resume();
      resolve(res.statusCode < 500);
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => { req.destroy(); resolve(false); });
  });
}

function chooseBackendPort() {
  return new Promise((resolve, reject) => {
    const probe = nodeNet.createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const address = probe.address();
      probe.close(error => {
        if (error) return reject(error);
        if (!address || typeof address === 'string') return reject(new Error('Could not select a local backend port'));
        BACKEND_PORT = address.port;
        BACKEND_HEALTH = `http://127.0.0.1:${BACKEND_PORT}/api/world_state`;
        resolve(BACKEND_PORT);
      });
    });
  });
}

// ── Backend launcher ─────────────────────────────────────────────────────────
function launchBackend() {
  const python     = findPython();
  const backendDir = BACKEND_DIR;

  log(`Launching backend: ${python} -m uvicorn app.main:app --host 127.0.0.1 --port ${BACKEND_PORT}`);
  log(`Working dir: ${backendDir}`);

  backendProc = spawn(
    python,
    ['-m', 'uvicorn', 'app.main:app',
     '--host', '127.0.0.1',
     '--port', String(BACKEND_PORT),
     '--log-level', 'warning'],
    {
      cwd: backendDir,
      env: BACKEND_ENV(),
      stdio: ['ignore', 'pipe', 'pipe'],
    }
  );

  backendProc.stdout.on('data', d => log(`[uvicorn] ${d.toString().trim()}`));
  backendProc.stderr.on('data', d => log(`[uvicorn] ${d.toString().trim()}`));

  backendProc.on('exit', (code, signal) => {
    log(`Backend exited — code=${code} signal=${signal}`);
    backendProc  = null;
    backendOwned = false;
  });

  backendProc.on('error', err => {
    log(`Backend spawn error: ${err.message}`);
    backendOwned = false;
  });

  backendOwned = true;
}

// ── Health poller ─────────────────────────────────────────────────────────────
function waitForBackend() {
  return new Promise((resolve, reject) => {
    const started = Date.now();
    let attempt   = 0;

    function check() {
      attempt++;
      const elapsed = Date.now() - started;

      if (elapsed > MAX_WAIT_MS) {
        return reject(new Error(`Backend did not respond within ${MAX_WAIT_MS / 1000}s (${attempt} attempts)`));
      }

      const req = http.get(BACKEND_HEALTH, { timeout: 2000 }, res => {
        if (res.statusCode === 200) {
          log(`Backend ready after ${(elapsed / 1000).toFixed(1)}s`);
          res.resume();
          resolve();
        } else {
          res.resume();
          setTimeout(check, POLL_MS);
        }
      });

      req.on('error', () => setTimeout(check, POLL_MS));
      req.on('timeout', () => { req.destroy(); setTimeout(check, POLL_MS); });
    }

    // Small initial delay — let uvicorn boot before first check
    setTimeout(check, 1500);
  });
}

// ── Window factory ────────────────────────────────────────────────────────────
function createWindow() {
  mainWindow = new BrowserWindow({
    width:     1440,
    height:    900,
    minWidth:  1100,
    minHeight: 700,
    title:     'PCOS — Personal Cognitive Operating System',
    backgroundColor: '#0d1117',
    frame:     true,
    webPreferences: {
      preload:          path.join(HERE, 'preload.js'),
      contextIsolation: true,
      nodeIntegration:  false,
      sandbox:          true,
      // Keep Chromium's same-origin and mixed-content protections enabled in
      // development too; loopback backend access is explicitly allowed by CORS.
      webSecurity:      true,
    },
  });

  // Intercept navigation away from the app
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('http')) shell.openExternal(url);
    return { action: 'deny' };
  });

  mainWindow.on('closed', () => { mainWindow = null; });

  return mainWindow;
}

// ── App menu ──────────────────────────────────────────────────────────────────
function buildMenu() {
  const tpl = [
    {
      label: 'PCOS',
      submenu: [
        { label: 'About PCOS', role: 'about' },
        { type: 'separator' },
        { label: 'Quit', accelerator: 'CmdOrCtrl+Q', click: () => app.quit() },
      ],
    },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'forceReload' },
        { role: 'toggleDevTools' },
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    {
      label: 'Edit',
      submenu: [
        { role: 'undo' }, { role: 'redo' }, { type: 'separator' },
        { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(tpl));
}

// ── IPC ───────────────────────────────────────────────────────────────────────
function isTrustedRenderer(event) {
  const frame = event.senderFrame;
  if (!mainWindow || event.sender !== mainWindow.webContents) return false;
  // senderFrame.isMainFrame is not consistently populated for every Electron
  // IPC invocation. Compare against this window's actual main frame instead,
  // while still rejecting a known child frame.
  if (frame && mainWindow.webContents.mainFrame && frame !== mainWindow.webContents.mainFrame) return false;
  const senderUrl = frame?.url || event.sender.getURL();
  return IS_DEV ? senderUrl.startsWith(DEV_URL) : senderUrl.startsWith('pcos://app');
}

function requireTrustedRenderer(event) {
  if (!isTrustedRenderer(event)) throw new Error('Untrusted IPC sender');
}

async function relayDesktopDecision(requestId, identityId, requestedDecision) {
  if (!/^[0-9a-f-]{36}$/i.test(requestId) || !/^[0-9a-f-]{36}$/i.test(identityId)) {
    throw new Error('Invalid desktop approval identifiers');
  }
  if (!['approved', 'denied'].includes(requestedDecision)) {
    throw new Error('Invalid desktop approval decision');
  }
  let decision = requestedDecision;
  if (requestedDecision === 'approved') {
    const { requests } = await listDesktopApprovalRequests();
    const agentRequest = !!requests.find(request => request.id === requestId)?.requested_by_agent_id;
    const response = await dialog.showMessageBox(mainWindow, {
      type: 'warning', buttons: ['Cancel', agentRequest ? 'Allow for this agent' : 'Approve once'], defaultId: 0, cancelId: 0,
      title: 'Approve desktop access?',
      message: 'Allow the requested PCOS desktop capability?',
      detail: agentRequest
        ? 'This exact published action will be allowed for this agent revision until you revoke it in the agent permissions panel. PCOS cannot run arbitrary scripts.'
        : 'Approval is limited to this request and expires automatically. PCOS cannot run arbitrary scripts.',
    });
    decision = response.response === 1 ? 'approved' : 'denied';
  }
  const response = await net.fetch(
    `http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/approval-requests/${requestId}/decision`,
    { method: 'POST', headers: { 'content-type': 'application/json', 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
      body: JSON.stringify({ identity_id: identityId, decision }) },
  );
  if (!response.ok) throw new Error(`Desktop approval rejected: ${response.status}`);
  return response.json();
}

async function listDesktopApprovalRequests() {
  const response = await net.fetch(
    `http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/approval-requests`,
    { headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } },
  );
  if (!response.ok) throw new Error(`Desktop approval requests unavailable: ${response.status}`);
  return response.json();
}

async function notifyPendingDesktopApprovals() {
  if (!backendOwned) return;
  try {
    const { requests } = await listDesktopApprovalRequests();
    for (const request of requests) {
      if (request.status !== 'pending' || notifiedDesktopApprovalIds.has(request.id)) continue;
      notifiedDesktopApprovalIds.add(request.id);
      const operation = request.access_mode === 'unrestricted'
        ? 'an unrestricted desktop session' : (request.action?.operation || 'a desktop action');
      if (!Notification.isSupported()) continue;
      const notice = new Notification({
        title: 'PCOS permission needed',
        body: request.requested_by_agent_id
          ? `AI agent requests ${operation}. Review before PCOS can continue.`
          : `PCOS requests ${operation}. Review the Desktop Access screen.`,
      });
      notice.on('click', () => {
        if (mainWindow && !mainWindow.isDestroyed()) { mainWindow.show(); mainWindow.focus(); }
      });
      notice.show();
    }
  } catch (_) { /* Backend may be restarting; the next poll will retry. */ }
}

function startDesktopApprovalNotifications() {
  if (desktopNotificationTimer) return;
  void notifyPendingDesktopApprovals();
  desktopNotificationTimer = setInterval(() => { void notifyPendingDesktopApprovals(); }, 2_000);
}

async function listDesktopRuns() {
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/runs`,
    { headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } });
  if (!response.ok) throw new Error(`Desktop run history unavailable: ${response.status}`);
  return response.json();
}

async function listAgentDefinitions() {
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/agent_definitions`);
  if (!response.ok) throw new Error(`Agent definitions unavailable: ${response.status}`);
  return response.json();
}

async function listAgentPermissions(agentId) {
  if (!/^[0-9a-f-]{36}$/i.test(agentId)) throw new Error('Invalid agent identifier');
  const response = await net.fetch(
    `http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/agents/${agentId}/permissions`,
    { headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } },
  );
  if (!response.ok) throw new Error(`Agent permissions unavailable: ${response.status}`);
  return response.json();
}

async function decideAgentPermission(agentId, payload) {
  if (!/^[0-9a-f-]{36}$/i.test(agentId) || !payload ||
      !/^[0-9a-f]{64}$/.test(payload.action_sha256) ||
      !['allowed', 'denied', 'not_configured'].includes(payload.decision) ||
      !Number.isInteger(payload.expected_agent_revision)) {
    throw new Error('Invalid agent permission decision');
  }
  const response = await net.fetch(
    `http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/agents/${agentId}/permissions`,
    { method: 'PUT', headers: { 'content-type': 'application/json', 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
      body: JSON.stringify(payload) },
  );
  if (!response.ok) throw new Error(`Agent permission decision rejected: ${response.status}`);
  return response.json();
}

async function setAgentUnrestrictedSession(agentId, payload) {
  if (!/^[0-9a-f-]{36}$/i.test(agentId) || !payload ||
      typeof payload.enabled !== 'boolean' || !Number.isInteger(payload.expected_agent_revision) ||
      !Number.isInteger(payload.duration_seconds) || payload.duration_seconds < 60 || payload.duration_seconds > 1800) {
    throw new Error('Invalid agent session request');
  }
  if (payload.enabled) {
    const seconds = payload.duration_seconds;
    const confirmation = await dialog.showMessageBox(mainWindow, {
      type: 'warning', buttons: ['Cancel', `Allow ${Math.ceil(seconds / 60)} minutes`], defaultId: 0, cancelId: 0,
      title: 'Enable unrestricted access for this agent?',
      message: 'Allow all supported desktop capabilities for this agent revision?',
      detail: 'This access expires automatically and can be stopped early. Workflow action checks still apply. Shell, arbitrary scripts, filesystem access, and unrestricted network access remain unavailable.',
    });
    if (confirmation.response !== 1) return { status: 'cancelled_before_request' };
  }
  const response = await net.fetch(
    `http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/agents/${agentId}/access-session`,
    { method: 'PUT', headers: { 'content-type': 'application/json', 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
      body: JSON.stringify(payload) },
  );
  if (!response.ok) throw new Error(`Agent session update rejected: ${response.status}`);
  return response.json();
}

async function createDesktopApprovalRequest(payload) {
  if (!payload || typeof payload !== 'object') throw new Error('Invalid desktop approval request');
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/approval-requests`, {
    method: 'POST', headers: { 'content-type': 'application/json', 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(`Desktop approval request rejected: ${response.status}`);
  return response.json();
}

async function createUnrestrictedDesktopApprovalRequest(payload) {
  if (!payload || typeof payload !== 'object') throw new Error('Invalid unrestricted desktop request');
  const confirmation = await dialog.showMessageBox(mainWindow, {
    type: 'warning', buttons: ['Cancel', 'Request unrestricted session'], defaultId: 0, cancelId: 0,
    title: 'Request unrestricted desktop session?',
    message: 'Allow an agent to use every currently supported desktop capability?',
    detail: 'This still does not allow shell commands, arbitrary scripts, filesystem access, or network access. Approval creates a short-lived session and the Emergency Stop revokes it immediately.',
  });
  if (confirmation.response !== 1) return { status: 'cancelled_before_request' };
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/unrestricted-approval-requests`, {
    method: 'POST', headers: { 'content-type': 'application/json', 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(`Unrestricted desktop request rejected: ${response.status}`);
  return response.json();
}

async function getDesktopOwner() {
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/owner`,
    { method: 'POST', headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } });
  if (!response.ok) throw new Error(`Desktop owner unavailable: ${response.status}`);
  return response.json();
}

async function executeApprovedDesktopRequest(requestId) {
  if (!/^[0-9a-f-]{36}$/i.test(requestId)) throw new Error('Invalid desktop approval request identifier');
  const confirmation = await dialog.showMessageBox(mainWindow, {
    type: 'warning', buttons: ['Cancel', 'Run approved action'], defaultId: 0, cancelId: 0,
    title: 'Run approved desktop action?',
    message: 'Run the already approved PCOS desktop action now?',
    detail: 'This may open Firefox, read the screen, or control mouse or keyboard as specified in the reviewed request.',
  });
  if (confirmation.response !== 1) return { status: 'cancelled_before_execution' };
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/approval-requests/${requestId}/execute`,
    { method: 'POST', headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } });
  if (!response.ok) throw new Error(`Desktop execution rejected: ${response.status}`);
  const execution = await response.json();
  if (execution.operation === 'launch_application' && execution.status === 'started') {
    // Give the fixed application launcher a brief startup window, then ask the
    // backend's independent observer for bounded process evidence.
    await new Promise(resolve => setTimeout(resolve, 750));
    const verification = await net.fetch(
      `http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/runs/${execution.run_id}/verify-application`,
      { method: 'POST', headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } },
    );
    if (!verification.ok) throw new Error(`Desktop verification rejected: ${verification.status}`);
    return { ...execution, verification: await verification.json() };
  }
  return execution;
}

async function emergencyStopDesktopRun(runId) {
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new Error('Invalid desktop run identifier');
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/runs/${runId}/emergency-stop`,
    { method: 'POST', headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } });
  if (!response.ok) throw new Error(`Emergency stop rejected: ${response.status}`);
  return response.json();
}

async function emergencyStopAllRuns() {
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/emergency-stop-all`,
    { method: 'POST', headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } });
  if (!response.ok) throw new Error(`Global emergency stop rejected: ${response.status}`);
  return response.json();
}

async function verifyDesktopApplicationRun(runId) {
  if (!/^[0-9a-f-]{36}$/i.test(runId)) throw new Error('Invalid desktop run identifier');
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/runs/${runId}/verify-application`,
    { method: 'POST', headers: { 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN } });
  if (!response.ok) throw new Error(`Desktop verification rejected: ${response.status}`);
  return response.json();
}

ipcMain.handle('app:version', event => { requireTrustedRenderer(event); return app.getVersion(); });
ipcMain.handle('model-provider:set-credential', async (event, provider, apiKey) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Cloud provider credentials require the PCOS-managed backend');
  if (provider !== 'gemini' || typeof apiKey !== 'string' || apiKey.length > 1000) {
    throw new Error('Invalid cloud provider credential request');
  }
  const normalizedKey = apiKey.trim();
  const previous = readStoredGeminiCredential();
  await updateGeminiCredentialInBackend(normalizedKey);
  try {
    writeStoredGeminiCredential(normalizedKey);
  } catch (error) {
    await updateGeminiCredentialInBackend(previous).catch(() => {});
    throw error;
  }
  return { provider: 'gemini', credential_configured: !!normalizedKey };
});
async function workflowRunRequest(suffix, method = 'GET', body) {
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/workflow-runs${suffix}`, {
    method,
    headers: { 'content-type': 'application/json', 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(typeof problem.detail === 'string' ? problem.detail : `Workflow request failed: ${response.status}`);
  }
  return response.json();
}

for (const operation of ['start', 'read', 'stop']) {
  ipcMain.handle(`workflow:${operation}`, async (event, id) => {
    requireTrustedRenderer(event);
    if (!backendOwned) throw new Error('Desktop authority is unavailable');
    if (typeof id !== 'string' || !/^[0-9a-f-]{36}$/i.test(id)) throw new Error('Invalid workflow identifier');
    if (operation === 'start') return workflowRunRequest('', 'POST', { revision_id: id });
    if (operation === 'stop') return workflowRunRequest(`/${id}/emergency-stop`, 'POST');
    return workflowRunRequest(`/${id}`);
  });
}
ipcMain.handle('workflow:list-browser-steps', async (event, revisionId) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop authority is unavailable');
  if (typeof revisionId !== 'string' || !/^[0-9a-f-]{36}$/i.test(revisionId)) throw new Error('Invalid workflow identifier');
  return workflowRunRequest(`/${revisionId}/browser-steps`);
});
ipcMain.handle('workflow:decide-browser-step', async (event, revisionId, stepId, decision) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop authority is unavailable');
  if (typeof revisionId !== 'string' || !/^[0-9a-f-]{36}$/i.test(revisionId) ||
      typeof stepId !== 'string' || !/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(stepId) ||
      !['approved', 'denied'].includes(decision)) throw new Error('Invalid browser approval decision');
  const response = await net.fetch(`http://127.0.0.1:${BACKEND_PORT}/api/internal/electron/desktop/browser-approval-decisions`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', 'x-pcos-electron-authority': DESKTOP_AUTHORITY_TOKEN },
    body: JSON.stringify({ revision_id: revisionId, step_id: stepId, decision }),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(typeof problem.detail === 'string' ? problem.detail : `Browser approval failed: ${response.status}`);
  }
  return response.json();
});
ipcMain.handle('backend:status', async event => {
  requireTrustedRenderer(event);
  return (await isBackendRunning()) ? 'online' : 'offline';
});
ipcMain.handle('desktop:authority-status', event => {
  requireTrustedRenderer(event);
  // This indicates whether Electron owns the backend authority, never reveals it.
  return backendOwned ? 'available' : 'unavailable';
});
ipcMain.handle('desktop:list-approval-requests', async event => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return listDesktopApprovalRequests();
});
ipcMain.handle('desktop:list-runs', async event => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return listDesktopRuns();
});
ipcMain.handle('desktop:list-agent-definitions', async event => {
  requireTrustedRenderer(event);
  return listAgentDefinitions();
});
ipcMain.handle('desktop:list-agent-permissions', async (event, agentId) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return listAgentPermissions(agentId);
});
ipcMain.handle('desktop:decide-agent-permission', async (event, agentId, payload) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return decideAgentPermission(agentId, payload);
});
ipcMain.handle('desktop:set-agent-unrestricted-session', async (event, agentId, payload) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return setAgentUnrestrictedSession(agentId, payload);
});
ipcMain.handle('desktop:create-approval-request', async (event, payload) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return createDesktopApprovalRequest(payload);
});
ipcMain.handle('desktop:create-unrestricted-approval-request', async (event, payload) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return createUnrestrictedDesktopApprovalRequest(payload);
});
ipcMain.handle('desktop:owner', async event => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return getDesktopOwner();
});
ipcMain.handle('desktop:execute-approved-request', async (event, requestId) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return executeApprovedDesktopRequest(requestId);
});
ipcMain.handle('desktop:emergency-stop-run', async (event, runId) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return emergencyStopDesktopRun(runId);
});
ipcMain.handle('desktop:emergency-stop-all', async event => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return emergencyStopAllRuns();
});
ipcMain.handle('desktop:verify-application-run', async (event, runId) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return verifyDesktopApplicationRun(runId);
});
ipcMain.handle('desktop:decide-approval', async (event, requestId, identityId, decision) => {
  requireTrustedRenderer(event);
  if (!backendOwned) throw new Error('Desktop approval authority is unavailable');
  return relayDesktopDecision(requestId, identityId, decision);
});
ipcMain.handle('app:retry-startup', event => {
  const { isTrustedStartupError } = require('./startup-trust');
  if (!isTrustedRenderer(event) && !isTrustedStartupError(event, mainWindow, ERROR_HTML)) {
    throw new Error('Untrusted IPC sender');
  }
  setImmediate(() => startMainWindow());
  return true;
});
ipcMain.handle('backend:restart', async event => {
  requireTrustedRenderer(event);
  if (backendProc && backendOwned) {
    const stopping = backendProc;
    backendProc = null;
    backendOwned = false;
    await new Promise(resolve => {
      stopping.once('exit', resolve);
      stopping.kill('SIGTERM');
      setTimeout(resolve, 3000).unref();
    });
  }
  launchBackend();
  try {
    await waitForBackend();
    return 'ok';
  } catch (e) {
    return `error: ${e.message}`;
  }
});

// ── Lifecycle ─────────────────────────────────────────────────────────────────
async function seedPackagedDemo() {
  if (!app.isPackaged) return;
  const python = findPython();
  const script = path.join(BACKEND_DIR, 'scripts', 'seed_youtube_demo.py');
  try {
    const output = execFileSync(python, [script], { cwd: BACKEND_DIR, env: BACKEND_ENV(), timeout: 15_000, encoding: 'utf8' });
    log(output.trim());
  } catch (err) {
    throw new Error(`Demo seed failed: ${err.message}`);
  }
}

async function startMainWindow() {
  const win = mainWindow && !mainWindow.isDestroyed() ? mainWindow : createWindow();

  // Show the proper DOCTYPE loading page (no Quirks Mode)
  await win.loadFile(LOADING_HTML);
  log('Loading screen shown');

  // Every Electron instance owns a backend on its own selected port. Never
  // attach desktop authority to an unrelated process already on localhost.
  if (!backendProc) launchBackend();

  try {
    await waitForBackend();
    await seedPackagedDemo();

    // Angular dist must exist
    if (!fs.existsSync(ANGULAR_INDEX)) {
      throw new Error(`Angular dist not found at ${ANGULAR_INDEX} — run: cd frontend && npm run build`);
    }

    // Dev mode: load from ng serve; prod mode: load built files
    if (IS_DEV) {
      log(`DEV MODE — loading from ${DEV_URL}`);
      await win.loadURL(`${DEV_URL}/?backend_port=${BACKEND_PORT}`);
      win.webContents.openDevTools();
    } else {
      if (!fs.existsSync(ANGULAR_INDEX)) {
        throw new Error(`Angular dist not found at ${ANGULAR_INDEX} — run: npm run build`);
      }
      log(`Loading Angular from app protocol: ${ANGULAR_INDEX}`);
      await win.loadURL(`pcos://app/index.html?backend_port=${BACKEND_PORT}`);
    }
    log('Angular app loaded');
    startDesktopApprovalNotifications();
  } catch (err) {
    log(`STARTUP FAILED: ${err.message}`);
    await win.loadFile(ERROR_HTML, { query: { msg: err.message } });
  }
}

app.whenReady().then(async () => {
  try {
    await chooseBackendPort();
  } catch (error) {
    log(`Could not reserve an isolated backend port: ${error.message}`);
    throw error;
  }
  protocol.handle('pcos', request => {
    const url = new URL(request.url);
    if (url.host !== 'app') return new Response('Not found', { status: 404 });
    const relative = decodeURIComponent(url.pathname).replace(/^\/+/, '') || 'index.html';
    if (relative === 'backend-config.js') {
      const config = `window.__PCOS_BACKEND_URL__ = ${JSON.stringify(`http://127.0.0.1:${BACKEND_PORT}/api`)};`;
      return new Response(config, { headers: { 'content-type': 'text/javascript; charset=utf-8', 'cache-control': 'no-store' } });
    }
    const target = path.resolve(ANGULAR_DIR, relative);
    if (path.relative(ANGULAR_DIR, target).startsWith('..')) return new Response('Forbidden', { status: 403 });
    if (!fs.existsSync(target) && path.extname(target)) return new Response('Not found', { status: 404 });
    return net.fetch(pathToFileURL(fs.existsSync(target) ? target : ANGULAR_INDEX).toString());
  });
  buildMenu();
  await startMainWindow();
});

app.on('window-all-closed', () => {
  // Keep backend running — don't quit the app
  // The user may want to re-open the window later
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) startMainWindow();
});

app.on('before-quit', () => {
  // Only kill the backend if Electron spawned it — don't kill externally managed backends
  if (backendProc && backendOwned) {
    backendProc.kill('SIGTERM');
    backendProc  = null;
    backendOwned = false;
  }
});
