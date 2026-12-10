interface PcosDesktopAction {
  operation: string;
  application?: string;
  x_ratio?: number;
  y_ratio?: number;
  end_x_ratio?: number;
  end_y_ratio?: number;
  duration_ms?: number;
  button?: string;
  delta_x?: number;
  delta_y?: number;
  text?: string;
  key?: string;
  keys?: string[];
}

interface PcosDesktopApprovalRequest {
  id: string;
  workflow_revision_id: string;
  requested_for_identity_id: string;
  expires_at: string;
  status: string;
  access_mode?: 'scoped' | 'unrestricted';
  action?: PcosDesktopAction;
}

interface PcosDesktopRun {
  id: string;
  operation: string;
  status: string;
  created_at: string;
  events: Array<{ type: string; at: string }>;
}

interface PcosAgentDefinition {
  id: string;
  name: string;
  revision: number;
  allowed_tools: string[];
}

interface PcosAgentPermission {
  action_sha256: string;
  action: PcosDesktopAction;
  capability: string;
  application?: string | null;
  decision: 'not_configured' | 'allowed' | 'denied';
  use_count: number;
  last_used_at?: string | null;
}

interface PcosAgentPermissions {
  agent_id: string;
  agent_revision: number;
  workflow_revision_id?: string | null;
  permissions: PcosAgentPermission[];
  unrestricted_session?: { status: 'inactive' | 'active' | 'expired_or_revoked'; expires_at?: string | null };
}

interface PcosDesktopApprovalPayload {
  workflow_revision_id: string;
  identity_id: string;
  action: PcosDesktopAction;
  expires_at: string;
}

interface PcosUnrestrictedApprovalPayload {
  workflow_revision_id: string;
  identity_id: string;
  expires_at: string;
}

interface Window {
  __PCOS_BACKEND_URL__?: string;
  pcos?: {
    startTypedWorkflow(revisionId: string): Promise<PcosWorkflowRun>;
    readTypedWorkflowRun(runId: string): Promise<PcosWorkflowRun>;
    stopTypedWorkflowRun(runId: string): Promise<unknown>;
    listTypedWorkflowBrowserSteps(revisionId: string): Promise<{ revision_id: string; steps: PcosBrowserWorkflowStep[] }>;
    decideTypedWorkflowBrowserStep(revisionId: string, stepId: string, decision: 'approved' | 'denied'): Promise<{
      revision_id: string; step_id: string; decision: 'approved' | 'denied'; grant_id?: string | null; expires_at: string;
    }>;
    emergencyStopAllRuns(): Promise<{ stop_id: string; status: string; counts: {
      agents: number; workflows: number; desktop_runs: number; grants_revoked: number; failures: number;
    } }>;
    getVersion(): Promise<string>;
    setModelProviderCredential(provider: 'gemini', apiKey: string): Promise<{
      provider: 'gemini'; credential_configured: boolean;
    }>;
    getBackendStatus(): Promise<'online' | 'offline'>;
    retryStartup(): Promise<unknown>;
    getDesktopAuthorityStatus(): Promise<'available' | 'unavailable'>;
    listDesktopApprovalRequests(): Promise<{ requests: PcosDesktopApprovalRequest[] }>;
    listDesktopRuns(): Promise<{ runs: PcosDesktopRun[] }>;
    listAgentDefinitions(): Promise<{ agents: PcosAgentDefinition[] }>;
    listAgentPermissions(agentId: string): Promise<PcosAgentPermissions>;
    decideAgentPermission(agentId: string, payload: {
      action_sha256: string;
      decision: 'allowed' | 'denied' | 'not_configured';
      expected_agent_revision: number;
    }): Promise<PcosAgentPermissions>;
    setAgentUnrestrictedSession(agentId: string, payload: {
      enabled: boolean;
      expected_agent_revision: number;
      duration_seconds: number;
    }): Promise<PcosAgentPermissions>;
    decideDesktopApproval(requestId: string, identityId: string, decision: 'approved' | 'denied'): Promise<unknown>;
    executeApprovedDesktopRequest(requestId: string): Promise<{ status: string }>;
    createDesktopApprovalRequest(payload: PcosDesktopApprovalPayload): Promise<unknown>;
    createUnrestrictedDesktopApprovalRequest(payload: PcosUnrestrictedApprovalPayload): Promise<unknown>;
    getDesktopOwner(): Promise<{ id: string }>;
    emergencyStopDesktopRun(runId: string): Promise<unknown>;
    verifyDesktopApplicationRun(runId: string): Promise<unknown>;
  };
}

interface PcosWorkflowRun {
  id: string;
  revision_id: string;
  status: string;
  cancel_requested?: boolean;
  events: Array<{ type: string; step_id?: string; reason?: string }>;
}

interface PcosBrowserWorkflowStep {
  id: string;
  approved: boolean;
  expires_at?: string | null;
  action: {
    operation: 'navigate' | 'click' | 'fill' | 'read' | 'scroll';
    domain: string;
    url?: string | null;
    locator?: string | null;
    value?: string | null;
    delta_x?: number | null;
    delta_y?: number | null;
  };
}
