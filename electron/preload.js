/**
 * PCOS — Electron Preload Script
 *
 * Exposes a minimal, safe API surface to the renderer process via contextBridge.
 * No Node/Electron internals are directly accessible in the renderer.
 */

'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('pcos', {
  /** Returns the Electron app version string */
  getVersion: () => ipcRenderer.invoke('app:version'),
  setModelProviderCredential: (provider, apiKey) =>
    ipcRenderer.invoke('model-provider:set-credential', provider, apiKey),
  startTypedWorkflow: revisionId => ipcRenderer.invoke('workflow:start', revisionId),
  readTypedWorkflowRun: runId => ipcRenderer.invoke('workflow:read', runId),
  stopTypedWorkflowRun: runId => ipcRenderer.invoke('workflow:stop', runId),
  listTypedWorkflowBrowserSteps: revisionId => ipcRenderer.invoke('workflow:list-browser-steps', revisionId),
  decideTypedWorkflowBrowserStep: (revisionId, stepId, decision) =>
    ipcRenderer.invoke('workflow:decide-browser-step', revisionId, stepId, decision),
  emergencyStopAllRuns: () => ipcRenderer.invoke('desktop:emergency-stop-all'),

  /** Polls the backend health endpoint and returns 'online' | 'offline' */
  getBackendStatus: () => ipcRenderer.invoke('backend:status'),
  retryStartup: () => ipcRenderer.invoke('app:retry-startup'),
  getDesktopAuthorityStatus: () => ipcRenderer.invoke('desktop:authority-status'),
  listDesktopApprovalRequests: () => ipcRenderer.invoke('desktop:list-approval-requests'),
  listDesktopRuns: () => ipcRenderer.invoke('desktop:list-runs'),
  listAgentDefinitions: () => ipcRenderer.invoke('desktop:list-agent-definitions'),
  listAgentPermissions: agentId => ipcRenderer.invoke('desktop:list-agent-permissions', agentId),
  decideAgentPermission: (agentId, payload) => ipcRenderer.invoke('desktop:decide-agent-permission', agentId, payload),
  setAgentUnrestrictedSession: (agentId, payload) => ipcRenderer.invoke('desktop:set-agent-unrestricted-session', agentId, payload),
  createDesktopApprovalRequest: payload => ipcRenderer.invoke('desktop:create-approval-request', payload),
  createUnrestrictedDesktopApprovalRequest: payload => ipcRenderer.invoke('desktop:create-unrestricted-approval-request', payload),
  getDesktopOwner: () => ipcRenderer.invoke('desktop:owner'),
  executeApprovedDesktopRequest: requestId => ipcRenderer.invoke('desktop:execute-approved-request', requestId),
  emergencyStopDesktopRun: runId => ipcRenderer.invoke('desktop:emergency-stop-run', runId),
  verifyDesktopApplicationRun: runId => ipcRenderer.invoke('desktop:verify-application-run', runId),
  decideDesktopApproval: (requestId, identityId, decision) =>
    ipcRenderer.invoke('desktop:decide-approval', requestId, identityId, decision),
});
