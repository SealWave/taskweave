import { convertToParamMap } from '@angular/router';
import { BehaviorSubject, of, throwError, Subject } from 'rxjs';
import { AgentBuilderComponent } from './agent-builder/agent-builder';
import { AutomationsComponent } from './automations/automations';
import { CapturesComponent } from './captures/captures';
import { PipelinesComponent } from './pipelines/pipelines';

describe('demo navigation and offline states', () => {
  const pipeline = { id: 'pipeline-1', session_id: 'demo_youtube_session', status: 'ready' };
  const plan = { id: 'plan-1', pipeline_id: 'pipeline-1', status: 'ready', created_at: '2026-10-27T00:00:00Z' };
  const route = { snapshot: { queryParamMap: { get: () => null } } } as any;

  beforeEach(() => sessionStorage.clear());

  it('keeps task bots nested under only the matching task-scoped agent', () => {
    const component = new AgentBuilderComponent({} as any, {} as any, {} as any);
    component.taskBots.set([
      { id: 'bot-task', version: 1, definition: { name: 'Open Firefox' }, source_pipeline_id: 'pipeline-1', source_task_node_id: 'task-firefox' },
      { id: 'bot-other', version: 1, definition: { name: 'Other task' }, source_pipeline_id: 'pipeline-1', source_task_node_id: 'task-other' },
      { id: 'bot-pipeline', version: 1, definition: { name: 'Pipeline bot' }, source_pipeline_id: 'pipeline-1', source_task_node_id: null },
    ]);
    const agent = { id: 'agent-firefox', name: 'Firefox agent', revision: 1, model_profile_id: 'profile',
      allowed_tools: ['desktop_control'], source_pipeline_id: 'pipeline-1', source_task_node_id: 'task-firefox' };

    expect(component.botsForAgent(agent).map(bot => bot.id)).toEqual(['bot-task']);
    expect(component.taskLabel(agent)).toBe('Task details unavailable');
    component.taskLabels.set({ 'pipeline-1:task-firefox': 'Open Firefox' });
    expect(component.taskLabel(agent)).toBe('Open Firefox');
  });

  it('continues a processed capture directly to its trusted pipeline agent builder', () => {
    const navigate = vi.fn();
    const component = new CapturesComponent({} as any, { navigate } as any);

    component.continueToAgent({
      capture_id: 'capture-1', session_id: 'session-1', db_path: '/capture/recording.db',
      event_count: 2, start_time: null, status: 'processed', pipeline_id: pipeline.id,
    });

    expect(navigate).toHaveBeenCalledWith(['/agent-builder'], {
      queryParams: { pipeline: pipeline.id },
    });
  });

  it('processes an unlinked capture and continues when one pipeline is created', () => {
    const navigate = vi.fn();
    const api = { processSession: () => of({
      status: 'success', session_id: 'session-1', pipelines_created: 1,
      pipeline_ids: [pipeline.id],
    }) } as any;
    const component = new CapturesComponent(api, { navigate } as any);

    component.continueToAgent({
      capture_id: 'capture-1', session_id: 'session-1', db_path: '/capture/recording.db',
      event_count: 2, start_time: null, status: 'unprocessed', pipeline_id: null,
    });

    expect(navigate).toHaveBeenCalledWith(['/agent-builder'], {
      queryParams: { pipeline: pipeline.id },
    });
    expect(component.isProcessing('session-1')).toBe(false);
  });

  it('keeps the selected pipeline and opens the permissioned agent builder without starting an agent', () => {
    const navigate = vi.fn();
    const api = { getPipelines: () => of({ pipelines: [pipeline] }), getPipelineSubtasks: () => of({ subtasks: [] }) } as any;
    const component = new PipelinesComponent(api, { navigate } as any, route);
    component.select(pipeline as any);
    component.buildAgent(pipeline.id);
    expect(sessionStorage.getItem('pcos.selectedPipeline')).toBe(pipeline.id);
    expect(navigate).toHaveBeenCalledWith(['/agent-builder'], { queryParams: { pipeline: pipeline.id } });
  });

  it('updates the agent builder when only the pipeline query parameter changes', () => {
    const secondPipeline = { ...pipeline, id: 'pipeline-2' };
    const queryParamMap = new BehaviorSubject(convertToParamMap({ pipeline: pipeline.id }));
    const workflowDraft = { id: 'draft-1', version: 1, document: { name: 'Reviewed capture', steps: [] } };
    const compilePipelineWorkflow = vi.fn(() => of(workflowDraft as any));
    const api = {
      getPipelines: () => of({ pipelines: [pipeline, secondPipeline] }),
      getPipelineSubtasks: () => of({ subtasks: [] }),
      getModelProfiles: () => of({ profiles: [] }),
      getAgentDefinitions: () => of({ agents: [] }),
      getTypedBotDrafts: () => of({ data: [] }),
      compilePipelineWorkflow,
    } as any;
    const component = new AgentBuilderComponent(
      api,
      { queryParamMap } as any,
      { navigate: vi.fn() } as any,
    );

    component.ngOnInit();
    expect(component.selectedPipelineId).toBe(pipeline.id);
    expect(compilePipelineWorkflow).toHaveBeenNthCalledWith(1, pipeline.id, undefined, undefined, undefined);
    expect(component.workflowDraft()).toEqual(workflowDraft);

    queryParamMap.next(convertToParamMap({ pipeline: secondPipeline.id }));
    expect(component.selectedPipelineId).toBe(secondPipeline.id);
    expect(compilePipelineWorkflow).toHaveBeenNthCalledWith(2, secondPipeline.id, undefined, undefined, undefined);
    component.ngOnDestroy();
  });

  it('retains the planning conversation and plan IDs from the build-agent handoff', () => {
    const queryParamMap = new BehaviorSubject(convertToParamMap({
      pipeline: pipeline.id, conversation: 'conversation-1', plan: 'plan-1',
    }));
    const api = {
      getPipelines: () => of({ pipelines: [pipeline] }),
      getPipelineSubtasks: () => of({ subtasks: [] }),
      getModelProfiles: () => of({ profiles: [] }),
      getAgentDefinitions: () => of({ agents: [] }),
      getTypedBotDrafts: () => of({ data: [] }),
      getAutomation: () => of({ id: 'plan-1', pipeline_id: pipeline.id, status: 'ready', steps: [] }),
      compilePipelineWorkflow: () => of({ id: 'draft-1', version: 1, document: { steps: [] } }),
    } as any;
    const component = new AgentBuilderComponent(
      api, { queryParamMap } as any, { navigate: vi.fn() } as any,
    );

    component.ngOnInit();
    expect((component as any).requestedConversationId).toBe('conversation-1');
    expect((component as any).requestedPlanId).toBe('plan-1');
    expect(component.selectedPipelineId).toBe(pipeline.id);
    expect(component.sourcePlan()?.id).toBe('plan-1');
    component.ngOnDestroy();
  });

  it('labels action evidence without implying an unverified desktop goal succeeded', () => {
    const component = new AgentBuilderComponent({} as any, {} as any, {} as any);
    component.lastRun.set({
      run_id: 'run-1', status: 'unknown_outcome', result: { message: 'Done' },
      desktop_actions: [{ status: 'executed' }],
    });

    expect(component.formatRunStatus(component.lastRun()!.status))
      .toBe('Actions recorded · outcome unverified');
    expect(component.lastRun()?.desktop_actions).toEqual([{ status: 'executed' }]);
  });

  it('restores the selected plan and labels backend failures separately from empty data', () => {
    sessionStorage.setItem('pcos.selectedPlan', plan.id);
    const api = {
      getAutomations: () => of({ plans: [plan] }), getPipelines: () => of({ pipelines: [pipeline] }),
      getAutomation: () => of({ steps: [] }), getPlanRuns: () => of({ runs: [] }),
      getSimulationRuns: () => of({ runs: [] }), getPermissionReview: () => of({ status: 'blocked', steps: [] }),
    } as any;
    const component = new AutomationsComponent(api, { navigate: vi.fn() } as any, route);
    expect(component.selected()?.id).toBe(plan.id);
    const offline = new AutomationsComponent({ ...api, getAutomations: () => throwError(() => new Error('offline')) }, { navigate: vi.fn() } as any, route);
    expect(offline.loading()).toBe(false);
    expect(offline.loadError()).toContain('Backend offline');
  });

  it('explicit pipeline navigation takes precedence over a previously selected plan', () => {
    sessionStorage.setItem('pcos.selectedPlan', 'old-plan');
    const api = {
      getAutomations: () => of({ plans: [{ id: 'old-plan', pipeline_id: 'old-pipeline' }, plan] }),
      getPipelines: () => of({ pipelines: [pipeline] }), getAutomation: () => of({ steps: [] }),
      getPlanRuns: () => of({ runs: [] }), getSimulationRuns: () => of({ runs: [] }),
      getPermissionReview: () => of({ status: 'blocked', steps: [] }),
    } as any;
    const explicitRoute = { snapshot: { queryParamMap: { get: (key: string) => key === 'pipeline' ? pipeline.id : null } } } as any;
    const component = new AutomationsComponent(api, { navigate: vi.fn() } as any, explicitRoute);
    expect(component.selected()?.id).toBe(plan.id);
  });

  it('closing the view while POST is pending does not start a late event stream', () => {
    const response = new Subject<any>();
    const api = {
      getAutomations: () => of({ plans: [plan] }), getPipelines: () => of({ pipelines: [pipeline] }),
      getAutomation: () => of({ steps: [] }), getPlanRuns: () => of({ runs: [] }),
      getSimulationRuns: () => of({ runs: [] }), getPermissionReview: () => of({ status: 'blocked', steps: [] }),
      simulatePlan: () => response,
    } as any;
    const component = new AutomationsComponent(api, { navigate: vi.fn() } as any, route);
    component.select(plan);
    component.executeSelected();
    component.stopExecution();
    response.next({ run_id: 'saved-run', mode: 'simulation', status: 'simulated' });
    expect(component.isExecuting()).toBe(false);
    expect(component.executionResults()).toEqual([]);
  });

  it('does not show a previous plan permission review after switching plans', () => {
    const oldReview = new Subject<any>();
    const nextPlan = { ...plan, id: 'plan-2' };
    const api = {
      getAutomations: () => of({ plans: [plan, nextPlan] }), getPipelines: () => of({ pipelines: [pipeline] }),
      getAutomation: () => of({ steps: [] }), getPlanRuns: () => of({ runs: [] }),
      getSimulationRuns: () => of({ runs: [] }),
      getPermissionReview: (id: string) => id === plan.id ? oldReview : of({ plan_id: nextPlan.id, status: 'blocked', steps: [] }),
    } as any;
    const component = new AutomationsComponent(api, { navigate: vi.fn() } as any, route);
    component.select(plan);
    component.select(nextPlan);
    oldReview.next({ plan_id: plan.id, status: 'blocked', steps: [] });
    expect(component.permissionReview()?.plan_id).toBe(nextPlan.id);
    component.clear();
    expect(component.permissionReview()).toBeNull();
  });
});
