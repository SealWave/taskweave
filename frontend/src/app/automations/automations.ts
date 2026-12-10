import { Component, signal, computed, OnDestroy } from '@angular/core';
import { CommonModule, DatePipe } from '@angular/common';
import { Router, ActivatedRoute } from '@angular/router';
import { ApiService, PermissionReview, SimulationEvent, SimulationRun } from '../api.service';

interface Plan { id: string; pipeline_id: string; status: string; created_at: string; steps?: any[]; name?: string; }

@Component({
  selector: 'app-automations',
  standalone: true,
  imports: [CommonModule, DatePipe],
  templateUrl: './automations.html',
  styleUrls: ['./automations.css']
})
export class AutomationsComponent implements OnDestroy {
  plans = signal<Plan[]>([]);
  pipelines = signal<any[]>([]);
  loading = signal(true);
  loadError = signal('');
  detailError = signal('');
  selected = signal<Plan | null>(null);
  selectedSteps = signal<any[]>([]);
  stepsLoading = signal(false);
  creating = signal(false);
  showPipelineSelector = signal(false);

  // Agent trace cards
  planRuns = signal<any[]>([]);
  planRunsLoading = signal(false);

  // Execution state
  isExecuting = signal(false);
  executionResults = signal<any[]>([]);
  executionError = signal('');
  simulationRuns = signal<SimulationRun[]>([]);
  activeRun = signal<SimulationRun | null>(null);
  permissionReview = signal<PermissionReview | null>(null);
  permissionReviewError = signal('');
  private execEventSource: EventSource | null = null;
  private streamGeneration = 0;

  // Multi-select + delete state
  selectedIds = signal<Set<string>>(new Set());
  confirmingDelete = signal<'single' | 'batch' | null>(null);
  deletingId = signal<string | null>(null);
  deleteError = signal('');

  allSelected = computed(() =>
    this.plans().length > 0 && this.plans().every(p => this.selectedIds().has(p.id))
  );

  constructor(private api: ApiService, private router: Router, private route: ActivatedRoute) {
    this.load();
    this.loadPipelines();
  }

  isSyntheticPlan(plan: Plan): boolean {
    return this.pipelines().some(pipeline =>
      pipeline.id === plan.pipeline_id && pipeline.session_id === 'demo_youtube_session'
    );
  }

  load(): void {
    this.loading.set(true);
    this.loadError.set('');
    this.selectedIds.set(new Set());
    this.api.getAutomations().subscribe({
      next: r => {
        const plans = r.plans ?? [];
        this.plans.set(plans);
        const requestedPlan = this.route.snapshot.queryParamMap.get('plan');
        const requestedPipeline = this.route.snapshot.queryParamMap.get('pipeline');
        const match = requestedPlan
          ? plans.find((p: Plan) => p.id === requestedPlan)
          : requestedPipeline
            ? plans.find((p: Plan) => p.pipeline_id === requestedPipeline)
            : plans.find((p: Plan) => p.id === sessionStorage.getItem('pcos.selectedPlan'))
              ?? plans.find((p: Plan) => p.pipeline_id === sessionStorage.getItem('pcos.selectedPipeline'));
        const previous = plans.find((p: Plan) => p.id === this.selected()?.id);
        if (match || previous || plans.length === 1) this.select(match ?? previous ?? plans[0]);
        this.loading.set(false);
      },
      error: () => { this.plans.set([]); this.loadError.set('Backend offline or plans could not be loaded. Retry when the backend is online.'); this.loading.set(false); },
    });
  }

  loadPipelines(): void {
    this.api.getPipelines().subscribe({
      next: r => this.pipelines.set((r.pipelines ?? []).filter((p: any) => p.status === 'ready')),
    });
  }

  select(plan: Plan): void {
    this.stopExecution();
    this.selected.set(plan);
    sessionStorage.setItem('pcos.selectedPlan', plan.id);
    this.detailError.set('');
    this.executionError.set('');
    this.executionResults.set([]);
    this.activeRun.set(null);
    this.simulationRuns.set([]);
    this.permissionReview.set(null);
    this.permissionReviewError.set('');
    this.stepsLoading.set(true);
    this.planRunsLoading.set(true);
    this.planRuns.set([]);
    this.api.getAutomation(plan.id).subscribe({
      next: r => this.selectedSteps.set(r.steps ?? []),
      error: () => { this.selectedSteps.set([]); this.detailError.set('Plan details could not be loaded.'); this.stepsLoading.set(false); },
      complete: () => this.stepsLoading.set(false),
    });
    this.api.getPlanRuns(plan.id).subscribe({
      next: r => this.planRuns.set(r.runs ?? []),
      error: () => { this.planRuns.set([]); this.planRunsLoading.set(false); },
      complete: () => this.planRunsLoading.set(false),
    });
    this.loadSimulationRuns(plan.id);
    this.api.getPermissionReview(plan.id).subscribe({
      next: review => {
        if (this.selected()?.id === plan.id) this.permissionReview.set(review);
      },
      error: () => {
        if (this.selected()?.id === plan.id) this.permissionReviewError.set('Execution readiness could not be loaded.');
      },
    });
  }

  clear(): void { this.stopExecution(); this.selected.set(null); this.selectedSteps.set([]); this.planRuns.set([]); this.simulationRuns.set([]); this.activeRun.set(null); this.permissionReview.set(null); this.permissionReviewError.set(''); }

  private loadSimulationRuns(planId: string): void {
    this.api.getSimulationRuns(planId).subscribe({
      next: r => this.simulationRuns.set(r.runs ?? []),
      error: () => this.executionError.set('Simulation history could not be loaded.'),
    });
  }

  viewRun(run: SimulationRun): void {
    this.activeRun.set(run);
    this.executionResults.set(run.events);
    this.executionError.set('');
  }

  viewPlanningTraces(): void {
    if (this.selected()) this.router.navigate(['/workflows'], { queryParams: { view: 'history', pipeline: this.selected()!.pipeline_id, plan: this.selected()!.id } });
  }

  formatBlockers(values: string[]): string { return values.map(value => value.replaceAll('_', ' ')).join(', '); }

  agentColor(name: string): string {
    const colors: Record<string, string> = {
      pipeline_reader: '#60a5fa',
      bot_planner: '#a78bfa',
      bot_builder: '#34d399',
      bot_builder_writer: '#34d399',
      bot_builder_reviewer: '#10b981',
    };
    return colors[name] ?? '#6b7280';
  }

  agentIcon(name: string): string {
    const icons: Record<string, string> = {
      pipeline_reader: '📖',
      bot_planner: '🗺️',
      bot_builder: '🔧',
      bot_builder_writer: '✍️',
      bot_builder_reviewer: '🔍',
    };
    return icons[name] ?? '◈';
  }

  formatDuration(run: any): string {
    if (!run.finished_at) return 'running…';
    const ms = new Date(run.finished_at).getTime() - new Date(run.started_at).getTime();
    return ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;
  }

  createFor(pipelineId: string): void {
    this.showPipelineSelector.set(false);
    this.router.navigate(['/workflows'], { queryParams: { view: 'history', pipeline: pipelineId } });
  }

  activatePipelineOption(event: KeyboardEvent, pipelineId: string): void {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    this.createFor(pipelineId);
  }

  activatePlanRow(event: KeyboardEvent, plan: Plan): void {
    if (event.target !== event.currentTarget || (event.key !== 'Enter' && event.key !== ' ')) return;
    event.preventDefault();
    this.select(plan);
  }

  stepTypeColor(type: string): string {
    return { 'existing_bot': '#10b981', 'new_bot': '#a78bfa', 'llm_inline': '#60a5fa', 'web_agent': '#f59e0b' }[type] ?? '#6b7280';
  }

  // ── Multi-select ──────────────────────────────────────────────────────────
  toggleSelect(id: string, event: Event): void {
    event.stopPropagation();
    const s = new Set(this.selectedIds());
    s.has(id) ? s.delete(id) : s.add(id);
    this.selectedIds.set(s);
  }

  isSelected(id: string): boolean { return this.selectedIds().has(id); }

  toggleSelectAll(): void {
    this.allSelected()
      ? this.selectedIds.set(new Set())
      : this.selectedIds.set(new Set(this.plans().map(p => p.id)));
  }

  // ── Deletion ──────────────────────────────────────────────────────────────
  askDeleteSingle(id: string, event: Event): void {
    event.stopPropagation();
    this.deletingId.set(id);
    this.confirmingDelete.set('single');
    this.deleteError.set('');
  }

  askDeleteBatch(): void {
    this.confirmingDelete.set('batch');
    this.deleteError.set('');
  }

  cancelDelete(): void {
    this.confirmingDelete.set(null);
    this.deletingId.set(null);
  }

  confirmDelete(): void {
    const mode = this.confirmingDelete();
    if (mode === 'single') {
      const id = this.deletingId()!;
      this.api.deleteAutomation(id).subscribe({
        next: () => {
          if (this.selected()?.id === id) this.clear();
          this.cancelDelete();
          this.load();
        },
        error: e => this.deleteError.set(e.error?.detail ?? 'Delete failed'),
      });
    } else if (mode === 'batch') {
      const ids = Array.from(this.selectedIds());
      this.api.deleteAutomationsBatch(ids).subscribe({
        next: () => {
          if (this.selected() && ids.includes(this.selected()!.id)) this.clear();
          this.cancelDelete();
          this.load();
        },
        error: e => this.deleteError.set(e.error?.detail ?? 'Delete failed'),
      });
    }
  }

  selectedCount(): number { return this.selectedIds().size; }

  clearSelected(): void { this.selectedIds.set(new Set()); }

  // ── Inline rename ─────────────────────────────────────────────────────────
  editingNameId = signal<string | null>(null);
  editingNameValue = '';

  startEditName(p: Plan, event: Event): void {
    event.stopPropagation();
    this.editingNameId.set(p.id);
    this.editingNameValue = p.name || `Plan ${p.id.slice(0, 8)}`;
  }

  saveEditName(id: string): void {
    if (!this.editingNameValue.trim()) { this.cancelEditName(); return; }
    this.api.renameAutomation(id, this.editingNameValue.trim()).subscribe({
      next: () => { this.editingNameId.set(null); this.load(); },
      error: () => this.editingNameId.set(null),
    });
  }

  cancelEditName(): void { this.editingNameId.set(null); }

  // ── Safe simulation preview ──────────────────────────────────────────────
  executeSelected(): void {
    const plan = this.selected();
    if (!plan || this.isExecuting()) return;
    this.isExecuting.set(true);
    this.executionResults.set([]);
    this.executionError.set('');
    this.activeRun.set(null);
    const generation = ++this.streamGeneration;
    this.api.simulatePlan(plan.id).subscribe({
      next: result => {
        if (generation !== this.streamGeneration) { this.loadSimulationRuns(plan.id); return; }
        this.loadSimulationRuns(plan.id);
        this.execEventSource = new EventSource(this.api.simulationEventsUrl(result.run_id));
        this.execEventSource.onmessage = ev => {
          if (ev.data === '[DONE]') {
            this.stopExecution();
            this.api.getSimulationRun(result.run_id).subscribe({ next: run => this.viewRun(run) });
            return;
          }
          try { this.executionResults.update(events => [...events, JSON.parse(ev.data) as SimulationEvent]); }
          catch { this.executionError.set('Malformed event in simulation stream.'); }
        };
        this.execEventSource.onerror = () => {
          this.stopExecution();
          this.executionError.set('Live event view disconnected. The simulation result was saved; select it in history to replay.');
          this.loadSimulationRuns(plan.id);
        };
      },
      error: e => {
        if (generation !== this.streamGeneration) return;
        this.isExecuting.set(false);
        this.executionError.set(e.error?.detail ?? 'Simulation could not start. Check the plan and backend connection.');
      },
    });
  }

  stopExecution(): void {
    this.streamGeneration++;
    this.execEventSource?.close();
    this.execEventSource = null;
    this.isExecuting.set(false);
  }

  ngOnDestroy(): void { this.stopExecution(); }

  execEventIcon(evt: any): string {
    switch (evt.event) {
      case 'step_done': return '✓';
      case 'step_failed': return '✗';
      case 'run_complete': return '◇';
      case 'run_start': return '▶';
      case 'step_skipped': return '↷';
      case 'step_start': return '◈';
      case 'error': return '⚠';
      default: return '·';
    }
  }
}
