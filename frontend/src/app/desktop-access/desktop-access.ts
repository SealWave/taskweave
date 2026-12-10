import { CommonModule } from '@angular/common';
import { Component, OnDestroy, OnInit, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';

interface DesktopRequest {
  id: string; workflow_revision_id: string; requested_for_identity_id: string;
  expires_at: string; status: string; access_mode?: 'scoped' | 'unrestricted'; action?: {
    operation: string; application?: string; x_ratio?: number; y_ratio?: number;
    end_x_ratio?: number; end_y_ratio?: number; button?: string; duration_ms?: number;
  };
}
interface DesktopRun { id: string; operation: string; status: string; created_at: string; events: Array<{ type: string; at: string }>; }
interface BrowserWorkflowStep {
  id: string; approved: boolean; expires_at?: string | null;
  action: { operation: string; domain: string; url?: string | null; locator?: string | null;
    value?: string | null; delta_x?: number | null; delta_y?: number | null };
}

@Component({
  selector: 'app-desktop-access', standalone: true, imports: [CommonModule],
  template: `<section class="page"><h1>Desktop Access</h1>
    <article *ngIf="workflowRevisionId" class="request">
      <h2>Published workflow</h2>
      <p>Review each browser action and approve it for this workflow revision. Browser grants expire after five minutes. Each action must pass its outcome check.</p>
      <section *ngIf="browserSteps().length" class="browser-review" aria-label="Browser action approvals">
        <h3>Browser permissions</h3>
        <article *ngFor="let step of browserSteps()" class="request">
          <strong>{{ step.action.operation }} · {{ step.action.domain }}</strong>
          <p *ngIf="step.action.url">Destination: {{ step.action.url }}</p>
          <p *ngIf="step.action.locator">Element: {{ step.action.locator }}</p>
          <p *ngIf="step.action.value !== null && step.action.value !== undefined">Text to enter: {{ step.action.value }}</p>
          <p *ngIf="step.action.operation === 'scroll'">Scroll delta: {{ step.action.delta_x || 0 }}, {{ step.action.delta_y || 0 }}</p>
          <p>Status: {{ browserApprovalValid(step) ? 'Approved · expires ' + (step.expires_at | date:'shortTime') : (browserDecision()[step.id] || 'Needs owner approval; prior approval may have expired') }}</p>
          <button [disabled]="browserApprovalValid(step) || browserDecisionBusy()[step.id]" (click)="decideBrowserStep(step, 'approved')">Approve this step</button>
          <button [disabled]="browserApprovalValid(step) || browserDecisionBusy()[step.id]" (click)="decideBrowserStep(step, 'denied')">Deny this step</button>
        </article>
      </section>
      <button [disabled]="workflowBusy() || hasUnapprovedBrowserSteps()" (click)="startWorkflow()">Run approved workflow</button>
      <button class="emergency" *ngIf="workflowRun()" (click)="stopWorkflow()">⏹ Stop workflow and revoke access</button>
      <p *ngIf="workflowRun() as run" role="status">Workflow: {{ run.status }}{{ run.cancel_requested ? ' — stop requested' : '' }}</p>
      <ol *ngIf="workflowRun() as run"><li *ngFor="let event of run.events">{{ event.type }} {{ event.step_id }} {{ event.reason }}</li></ol>
    </article>
    <p class="notice">Desktop control is off until you review each request. Approval opens a native Electron confirmation.</p>
    <p>Authority: <strong>{{ authority() }}</strong></p>
    <button (click)="refresh()">Refresh requests</button>
    <button (click)="requestFirefoxLaunch()">Request Firefox launch</button>
    <button (click)="requestPointerCenterTest()">Request pointer-center test</button>
    <button (click)="requestKeyboardEscapeTest()">Request keyboard Escape test</button>
    <button (click)="requestScreenshotTest()">Request screenshot test</button>
    <button class="unrestricted" (click)="requestUnrestrictedSession()">Request unrestricted desktop session</button>
    <p class="notice">Unrestricted sessions cover all currently supported desktop capabilities for five minutes. They never allow arbitrary scripts, shell commands, filesystem access, or network access.</p>
    <p class="notice">Agent permissions are managed inside each agent in Agent Builder. Decisions there persist for that agent revision until you change them.</p>
    <p *ngIf="error()" class="error">{{ error() }}</p>
    <p *ngIf="!requests().length && !error()">No pending desktop permission requests.</p>
    <article *ngFor="let request of requests()" class="request">
      <h2>{{ request.access_mode === 'unrestricted' ? 'Unrestricted desktop session' : request.action?.operation }}</h2><p>Revision: {{ request.workflow_revision_id }}</p>
      <p *ngIf="request.action?.operation === 'mouse_drag'">{{ request.action?.button }} drag from {{ (request.action?.x_ratio || 0) * 100 | number:'1.0-0' }}%, {{ (request.action?.y_ratio || 0) * 100 | number:'1.0-0' }}% to {{ (request.action?.end_x_ratio || 0) * 100 | number:'1.0-0' }}%, {{ (request.action?.end_y_ratio || 0) * 100 | number:'1.0-0' }}% · {{ request.action?.duration_ms || 250 }} ms</p>
      <p>Expires: {{ request.expires_at }}</p><p>Status: {{ request.status }}</p>
      <button [disabled]="request.status !== 'pending'" (click)="decide(request, 'approved')">Review and approve</button>
      <button [disabled]="request.status !== 'pending'" (click)="decide(request, 'denied')">Deny</button>
      <button *ngIf="request.status === 'approved'" (click)="execute(request)">Run approved action{{ request.action?.operation === 'launch_application' ? ' & verify' : '' }}</button>
    </article><h2>Desktop run history</h2><p *ngIf="!runs().length">No desktop runs recorded.</p>
    <article *ngFor="let run of runs()" class="request"><strong>{{ run.operation }}</strong> — {{ run.status }}
      <p>{{ run.created_at }}</p><button *ngIf="run.operation === 'launch_application' && (run.status === 'running' || run.status === 'pending')" (click)="verifyApplication(run)">Verify application opened</button><button class="emergency" [disabled]="run.status !== 'running' && run.status !== 'pending'" (click)="emergencyStop(run)">⏹ Emergency Stop</button><button (click)="toggleRun(run.id)">{{ selectedRunId() === run.id ? 'Hide' : 'Show' }} audit events</button>
      <ol *ngIf="selectedRunId() === run.id"><li *ngFor="let event of run.events">{{ event.at }} — {{ event.type }}</li></ol></article></section>`,
  styles: [`.page{padding:2rem;max-width:850px}.notice{color:#fbbf24}.request{margin:1rem 0;padding:1rem;border:1px solid #374151;border-radius:8px}.error{color:#f87171}button{margin-right:.7rem}.unrestricted{background:#7c2d12;color:white}.emergency{background:#b91c1c;color:white;font-weight:700}`],
})
export class DesktopAccessComponent implements OnInit, OnDestroy {
  readonly workflowRevisionId: string;
  readonly workflowRun = signal<PcosWorkflowRun | null>(null);
  readonly workflowBusy = signal(false);
  readonly browserSteps = signal<BrowserWorkflowStep[]>([]);
  readonly browserDecision = signal<Record<string, string>>({});
  readonly browserDecisionBusy = signal<Record<string, boolean>>({});
  private workflowTimer?: ReturnType<typeof setTimeout>;
  private destroyed = false;
  constructor(route: ActivatedRoute) {
    this.workflowRevisionId = route.snapshot.queryParamMap.get('revision') ?? '';
  }
  ngOnDestroy(): void { this.destroyed = true; clearTimeout(this.workflowTimer); }
  async startWorkflow(): Promise<void> {
    if (this.workflowBusy()) return;
    if (this.browserSteps().some(step => !step.approved)) {
      this.error.set('Approve every listed browser action before starting this workflow.');
      return;
    }
    this.workflowBusy.set(true); this.error.set('');
    try {
      if (!window.pcos) throw new Error('Open the PCOS desktop app to run a workflow.');
      const run = await window.pcos.startTypedWorkflow(this.workflowRevisionId);
      this.workflowRun.set(run);
      await this.pollWorkflow();
    } catch (e) { this.workflowBusy.set(false); this.error.set(e instanceof Error ? e.message : 'Workflow could not start'); }
  }
  private async pollWorkflow(): Promise<void> {
    const current = this.workflowRun();
    if (this.destroyed || !current || !window.pcos) return;
    try {
      const run = await window.pcos.readTypedWorkflowRun(current.id);
      if (this.destroyed) return;
      this.workflowRun.set(run);
      const active = ['pending', 'running'].includes(run.status);
      this.workflowBusy.set(active);
      if (active) this.workflowTimer = setTimeout(() => { void this.pollWorkflow(); }, 500);
    } catch (e) {
      this.error.set('Run status unavailable. Stop remains available; retrying connection.');
      if (!this.destroyed) this.workflowTimer = setTimeout(() => { void this.pollWorkflow(); }, 2000);
    }
  }
  async stopWorkflow(): Promise<void> {
    const run = this.workflowRun();
    if (!run || !window.pcos) return;
    try {
      await window.pcos.stopTypedWorkflowRun(run.id);
      clearTimeout(this.workflowTimer);
      await this.pollWorkflow();
      await this.refresh();
    } catch (e) { this.error.set(e instanceof Error ? e.message : 'Workflow stop failed'); }
  }
  readonly requests = signal<DesktopRequest[]>([]); readonly runs = signal<DesktopRun[]>([]); readonly selectedRunId = signal(''); readonly authority = signal('checking'); readonly error = signal('');
  ngOnInit(): void { this.refresh(); }
  async refresh(): Promise<void> { try { if (!window.pcos) throw new Error('Desktop access requires the PCOS Electron app'); this.authority.set(await window.pcos.getDesktopAuthorityStatus()); this.requests.set((await window.pcos.listDesktopApprovalRequests()).requests); this.runs.set((await window.pcos.listDesktopRuns()).runs); if (this.workflowRevisionId) await this.loadBrowserSteps(); this.error.set(''); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Could not load requests'); } }
  private async loadBrowserSteps(): Promise<void> { if (!window.pcos) return; const result = await window.pcos.listTypedWorkflowBrowserSteps(this.workflowRevisionId); this.browserSteps.set(result.steps); }
  browserApprovalValid(step: BrowserWorkflowStep): boolean {
    return step.approved && !!step.expires_at && Date.parse(step.expires_at) > Date.now();
  }
  hasUnapprovedBrowserSteps(): boolean { return this.browserSteps().some(step => !this.browserApprovalValid(step)); }
  async decideBrowserStep(step: BrowserWorkflowStep, decision: 'approved' | 'denied'): Promise<void> {
    if (!window.pcos || this.browserDecisionBusy()[step.id]) return;
    this.browserDecisionBusy.update(current => ({ ...current, [step.id]: true })); this.error.set('');
    try {
      await window.pcos.decideTypedWorkflowBrowserStep(this.workflowRevisionId, step.id, decision);
      this.browserDecision.update(current => {
        const updated = { ...current };
        if (decision === 'approved') delete updated[step.id];
        else updated[step.id] = 'Denied';
        return updated;
      });
      await this.loadBrowserSteps();
    } catch (e) { this.error.set(e instanceof Error ? e.message : 'Browser permission decision failed'); }
    finally { this.browserDecisionBusy.update(current => ({ ...current, [step.id]: false })); }
  }
  async decide(request: DesktopRequest, decision: 'approved' | 'denied'): Promise<void> { try { await window.pcos?.decideDesktopApproval(request.id, request.requested_for_identity_id, decision); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Decision failed'); } }
  async execute(request: DesktopRequest): Promise<void> { try { await window.pcos?.executeApprovedDesktopRequest(request.id); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Execution failed'); } }
  async requestFirefoxLaunch(): Promise<void> { try { const owner = await window.pcos?.getDesktopOwner(); if (!owner) throw new Error('Desktop owner unavailable'); await window.pcos?.createDesktopApprovalRequest({ workflow_revision_id: 'manual-firefox-launch-v1', identity_id: owner.id, action: { operation: 'launch_application', application: 'firefox' }, expires_at: new Date(Date.now() + 300_000).toISOString() }); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Could not request Firefox launch'); } }
  async requestPointerCenterTest(): Promise<void> { try { const owner = await window.pcos?.getDesktopOwner(); if (!owner) throw new Error('Desktop owner unavailable'); await window.pcos?.createDesktopApprovalRequest({ workflow_revision_id: 'manual-kde-portal-pointer-center-v2', identity_id: owner.id, action: { operation: 'mouse_move', x_ratio: 0.5, y_ratio: 0.5 }, expires_at: new Date(Date.now() + 300_000).toISOString() }); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Could not request pointer-center test'); } }
  async requestKeyboardEscapeTest(): Promise<void> { try { const owner = await window.pcos?.getDesktopOwner(); if (!owner) throw new Error('Desktop owner unavailable'); await window.pcos?.createDesktopApprovalRequest({ workflow_revision_id: 'manual-kde-portal-keyboard-escape-v1', identity_id: owner.id, action: { operation: 'key_press', key: 'escape' }, expires_at: new Date(Date.now() + 300_000).toISOString() }); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Could not request keyboard Escape test'); } }
  async requestScreenshotTest(): Promise<void> { try { const owner = await window.pcos?.getDesktopOwner(); if (!owner) throw new Error('Desktop owner unavailable'); await window.pcos?.createDesktopApprovalRequest({ workflow_revision_id: 'manual-kde-portal-screenshot-v1', identity_id: owner.id, action: { operation: 'take_screenshot' }, expires_at: new Date(Date.now() + 300_000).toISOString() }); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Could not request screenshot test'); } }
  async requestUnrestrictedSession(): Promise<void> { try { const owner = await window.pcos?.getDesktopOwner(); if (!owner) throw new Error('Desktop owner unavailable'); await window.pcos?.createUnrestrictedDesktopApprovalRequest({ workflow_revision_id: 'manual-unrestricted-desktop-v1', identity_id: owner.id, expires_at: new Date(Date.now() + 300_000).toISOString() }); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Could not request unrestricted desktop session'); } }
  async emergencyStop(run: DesktopRun): Promise<void> { try { await window.pcos?.emergencyStopDesktopRun(run.id); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Emergency stop failed'); } }
  async verifyApplication(run: DesktopRun): Promise<void> { try { await window.pcos?.verifyDesktopApplicationRun(run.id); await this.refresh(); } catch (e) { this.error.set(e instanceof Error ? e.message : 'Application verification failed'); } }
  toggleRun(runId: string): void { this.selectedRunId.set(this.selectedRunId() === runId ? '' : runId); }
}
