import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { of } from 'rxjs';
import { switchMap } from 'rxjs/operators';
import { SettingsService } from './settings.service';

export interface SimulationEvent { event: string; run_id: string; step_id: string | null; step_name: string | null; status: string; message: string; timestamp: string; mode: 'simulation'; }
export interface SimulationRun { id: string; plan_id: string; mode: 'simulation'; status: string; started_at: string; finished_at: string; events: SimulationEvent[]; summary: Record<string, string | number>; }
export interface PermissionReview {
  plan_id: string; status: 'blocked'; execution_enabled: false; metadata_trusted: false;
  reason: string; plan_blockers: string[];
  steps: Array<{ step_id: string; step_name: string; declared_capabilities: string[];
    target_app: string | null; target_domain: string | null; approval_required: boolean;
    capture_consent_required: boolean; blockers: string[]; allowed: false }>;
}
export interface CaptureSession {
  capture_id: string; session_id: string; db_path: string; event_count: number;
  start_time: number | null; modified_at?: number; status: string; task_description?: string;
  pipeline_id: string | null;
  ingestion_status?: { status: 'retrying'; error_code: string; message: string; attempts: number; updated_at: string } | null;
}
export interface CaptureListResponse { captures: CaptureSession[]; }
export interface ProcessSessionResponse {
  status: 'success'; session_id: string; pipelines_created: number; pipeline_ids: string[];
}
export interface CaptureTrashResponse { capture_id: string; trash_id: string; status: 'trashed'; }
export interface CaptureRestoreResponse { capture_id: string; trash_id: string; status: 'restored'; session_id: string; }
export interface TokenUsage {
  input_tokens: number | null; output_tokens: number | null; total_tokens: number | null;
  availability: 'available' | 'partial' | 'unavailable'; model_calls: number;
}
export interface PipelineConversation {
  id: string; pipeline_id: string; status: string; goal: string | null; plan_id: string | null;
  error?: string | null; created_at: string; updated_at: string; token_usage: TokenUsage;
}
export interface ConversationEvent {
  seq: number; actor: string; event_type: string; payload: Record<string, unknown>; created_at: string;
}
export interface CursorPage<T> { data: T[]; pagination: { next_cursor: string | null; has_more: boolean }; }
export interface StartConversationResponse { conversation_id: string; pipeline_id: string; status: 'running'; stream_url: string; }
export interface TypedBotDraft {
  id: string; version: number; definition: { name: string; description: string };
  created_at: string; updated_at: string; source_pipeline_id: string | null;
  source_task_node_id?: string | null; source_conversation_id: string | null;
}
export interface ModelConnectionResult {
  status: 'connected'; profile_id: string; provider: string; endpoint: string;
  configured_model: string; model_available: boolean; model_loaded: boolean | null; models: string[];
  generation_verified: boolean | null; generation_latency_ms: number | null;
  model_details: Array<{
    id: string; context_length: number | null; state?: string | null;
    max_context_length?: number | null; loaded_context_length?: number | null;
    max_output_tokens?: number | null; tier?: string | null;
  }>;
}
export interface WorkflowDraft {
  id: string; pipeline_id: string | null; version: number;
  document: {
    schema_version: 1; name: string; description: string; provenance: Record<string, string>;
    desktop_outcome?: { baseline_screenshot_step_id: string; expected_text: string; screenshot_step_id: string; expected_width: number; expected_height: number } | null;
    steps: Array<{
      id: string; kind: string; name: string; approval_required: boolean; target_window_title?: string | null;
      target_window_geometry?: { schema_version: 1; coordinate_space: 'monitor_pixels'; title: string;
        left: number; top: number; width: number; height: number } | null;
      desktop_action?: { operation: string; application?: string; x_ratio?: number | null; y_ratio?: number | null;
        end_x_ratio?: number | null; end_y_ratio?: number | null; duration_ms?: number | null;
        button?: string | null; delta_x?: number | null; delta_y?: number | null } | null;
      browser_action?: { operation: string; domain: string; url?: string | null } | null;
    }>;
  };
}
export interface TargetScreenGeometry {
  schema_version: 1; coordinate_space: 'monitor_pixels';
  width: number; height: number; pixel_ratio: number;
}
export interface WorkflowRevision {
  id: string; draft_id: string; revision_number: number; created_at: string;
  document: WorkflowDraft['document'];
}

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);
  private settings = inject(SettingsService);

  private get baseUrl(): string {
    return this.settings.env().backendUrl;
  }

  // ── Pipelines ─────────────────────────────────────────────────────────────
  getPipelines(limit = 50): Observable<any> {
    return this.http.get(`${this.baseUrl}/pipelines?limit=${limit}`);
  }

  getPipeline(id: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/pipelines/${id}`);
  }

  getPipelineSubtasks(id: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/pipelines/${id}/subtasks`);
  }

  compilePipelineWorkflow(pipelineId: string, taskNodeId?: string, expectedResultText?: string,
                          targetScreenGeometry?: TargetScreenGeometry): Observable<WorkflowDraft> {
    const params = taskNodeId ? `?task_node_id=${encodeURIComponent(taskNodeId)}` : '';
    return this.http.post<WorkflowDraft>(
      `${this.baseUrl}/pipelines/${encodeURIComponent(pipelineId)}/workflow-draft${params}`,
      {
        ...(expectedResultText ? { expected_result_text: expectedResultText } : {}),
        ...(targetScreenGeometry ? { target_screen_geometry: targetScreenGeometry } : {}),
      },
    );
  }

  publishWorkflowDraft(draftId: string, expectedVersion: number): Observable<WorkflowRevision> {
    return this.http.post<WorkflowRevision>(
      `${this.baseUrl}/workflows/drafts/${encodeURIComponent(draftId)}/publish`,
      { expected_version: expectedVersion },
    );
  }

  processPipelines(): Observable<any> {
    return this.http.post(`${this.baseUrl}/pipelines/process`, {});
  }

  deletePipeline(id: string): Observable<any> {
    return this.http.delete(`${this.baseUrl}/pipelines/${id}`);
  }

  deletePipelinesBatch(ids: string[]): Observable<any> {
    return this.http.delete(`${this.baseUrl}/pipelines/batch`, { body: { ids } });
  }

  deleteAutomation(id: string): Observable<any> {
    return this.http.delete(`${this.baseUrl}/automations/${id}`);
  }

  deleteAutomationsBatch(ids: string[]): Observable<any> {
    return this.http.delete(`${this.baseUrl}/automations/batch`, { body: { ids } });
  }

  renamePipeline(id: string, name: string): Observable<any> {
    return this.http.patch(`${this.baseUrl}/pipelines/${id}`, { name });
  }

  renameAutomation(id: string, name: string): Observable<any> {
    return this.http.patch(`${this.baseUrl}/automations/${id}`, { name });
  }

  getPipelineAgentRuns(pipelineId: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/pipelines/${pipelineId}/agent_runs`);
  }

  // ── Recording ─────────────────────────────────────────────────────────────
  startRecording(taskDescription: string = 'Recorded task'): Observable<any> {
    return this.http.post(`${this.baseUrl}/recording/start`, { task_description: taskDescription });
  }
  
  startRecordingWithSudo(taskDescription: string = 'Recorded task'): Observable<any> {
    return this.http.post(`${this.baseUrl}/recording/start`, { 
      task_description: taskDescription,
      use_sudo: true 
    });
  }
  
  getPlatformInfo(): Observable<{ os: string; display_server: string; is_wayland: boolean; supports_sudo: boolean }> {
    return this.http.get<{ os: string; display_server: string; is_wayland: boolean; supports_sudo: boolean }>(`${this.baseUrl}/system/platform`);
  }

  stopRecording(): Observable<any> {
    return this.http.post(`${this.baseUrl}/recording/stop`, {});
  }

  getRecordingStatus(): Observable<any> {
    return this.http.get(`${this.baseUrl}/recording/status`);
  }

  // ── Captures ──────────────────────────────────────────────────────────────
  getCaptures(): Observable<CaptureListResponse> {
    return this.http.get<CaptureListResponse>(`${this.baseUrl}/captures`);
  }

  trashCapture(captureId: string): Observable<CaptureTrashResponse> {
    return this.http.delete<CaptureTrashResponse>(`${this.baseUrl}/captures/${encodeURIComponent(captureId)}`);
  }

  restoreCapture(trashId: string): Observable<CaptureRestoreResponse> {
    return this.http.post<CaptureRestoreResponse>(`${this.baseUrl}/capture-trash/${encodeURIComponent(trashId)}/restore`, {});
  }

  processSession(sessionId: string): Observable<ProcessSessionResponse> {
    return this.http.post<ProcessSessionResponse>(`${this.baseUrl}/pipelines/process/session/${sessionId}`, {});
  }

  startPipelineConversation(pipelineId: string, goal?: string): Observable<StartConversationResponse> {
    return this.http.post<StartConversationResponse>(`${this.baseUrl}/pipelines/${encodeURIComponent(pipelineId)}/conversations`, goal ? { goal } : {});
  }

  getPipelineConversations(pipelineId: string, limit = 20, cursor?: string): Observable<CursorPage<PipelineConversation>> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (cursor) params.set('cursor', cursor);
    return this.http.get<CursorPage<PipelineConversation>>(`${this.baseUrl}/pipelines/${encodeURIComponent(pipelineId)}/conversations?${params}`);
  }

  getPipelineConversationEvents(conversationId: string, limit = 100, cursor?: string): Observable<CursorPage<ConversationEvent>> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (cursor) params.set('cursor', cursor);
    return this.http.get<CursorPage<ConversationEvent>>(`${this.baseUrl}/pipeline-conversations/${encodeURIComponent(conversationId)}/events?${params}`);
  }

  getPipelineAnnotationHistory(pipelineId: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/conversations/pipeline/${encodeURIComponent(pipelineId)}`);
  }

  pipelineConversationStreamUrl(conversationId: string, cursor = 0): string {
    return `${this.baseUrl}/pipeline-conversations/${encodeURIComponent(conversationId)}/stream?cursor=${cursor}`;
  }

  getTypedBotDrafts(limit = 20, cursor?: string): Observable<CursorPage<TypedBotDraft>> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (cursor) params.set('cursor', cursor);
    return this.http.get<CursorPage<TypedBotDraft>>(`${this.baseUrl}/typed-bots/drafts?${params}`);
  }

  getTypedBotDraft(draftId: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/typed-bots/drafts/${encodeURIComponent(draftId)}`);
  }

  // ── Automations ───────────────────────────────────────────────────────────
  getAutomations(): Observable<any> {
    return this.http.get(`${this.baseUrl}/automations`);
  }

  getAutomation(id: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/automations/${id}`);
  }

  createAutomation(pipelineId: string): Observable<any> {
    return this.http.post(`${this.baseUrl}/automations/create/${pipelineId}`, {});
  }

  // ── Agents ────────────────────────────────────────────────────────────────
  getModelProfiles(): Observable<any> {
    return this.http.get(`${this.baseUrl}/model_profiles`);
  }

  createModelProfile(profile: any): Observable<any> {
    return this.http.post(`${this.baseUrl}/model_profiles`, profile);
  }

  testModelProfile(profileId: string): Observable<ModelConnectionResult> {
    return this.http.post<ModelConnectionResult>(
      `${this.baseUrl}/model_profiles/${encodeURIComponent(profileId)}/test`, {},
    );
  }

  getAgentDefinitions(): Observable<any> {
    return this.http.get(`${this.baseUrl}/agent_definitions`);
  }

  createAgentDefinition(definition: any): Observable<any> {
    return this.http.post(`${this.baseUrl}/agent_definitions`, definition);
  }

  runAgentDefinition(agentId: string, prompt: string): Observable<any> {
    return this.http.post(`${this.baseUrl}/agent_definitions/${agentId}/run`, { prompt });
  }

  getAgentRuntimeRun(runId: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/agent_runtime_runs/${encodeURIComponent(runId)}`);
  }

  stopAgentRuntimeRun(runId: string): Observable<any> {
    return this.http.post(`${this.baseUrl}/agent_runtime_runs/${encodeURIComponent(runId)}/stop`, {});
  }

  getAgentRuns(limit = 100): Observable<any> {
    return this.http.get(`${this.baseUrl}/agent_runs?limit=${limit}`);
  }

  getAgentRun(runId: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/agent_runs/${runId}`);
  }

  getAgentTrace(runId: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/agent_runs/${runId}/trace`);
  }

  getPlanRuns(planId: string): Observable<any> {
    return this.http.get(`${this.baseUrl}/automations/${planId}/runs`);
  }

  /** Returns the base URL for SSE (no Observable — caller uses EventSource) */
  automationStream(pipelineId: string): string {
    return `${this.baseUrl}/automations/create/${pipelineId}/stream`;
  }

  /** @deprecated Use automationStream() instead */
  automationStreamUrl(pipelineId: string): string {
    return this.automationStream(pipelineId);
  }

  // ── Bot Tools ─────────────────────────────────────────────────────────────
  getBotTools(): Observable<any> {
    return this.http.get(`${this.baseUrl}/bot_tools`);
  }

  // ── World State ───────────────────────────────────────────────────────────
  getWorldState(): Observable<any> {
    return this.http.get(`${this.baseUrl}/world_state`);
  }

  // ── LM Studio health + config ─────────────────────────────────────────────
  getLmStudioStatus(): Observable<any> {
    return this.http.get(`${this.baseUrl}/lm_studio/status`);
  }

  getGeminiFreeModels(): Observable<{ models: Array<{ id: string; context_length: number; tier: string }> }> {
    return this.getLmStudioStatus().pipe(switchMap(status => {
      if (status?.provider === 'gemini' && status?.status === 'online') {
        return of({ models: status.model_details ?? [] });
      }
      return this.http.get<{ models: Array<{ id: string; context_length: number; tier: string }> }>(`${this.baseUrl}/gemini/free-models`);
    }));
  }

  getProviders(): Observable<any> {
    return this.http.get(`${this.baseUrl}/lm_studio/providers`);
  }

  updateLmConfig(lmStudioUrl: string, lmModel: string): Observable<any> {
    return this.http.post(`${this.baseUrl}/lm_studio/config`, {
      provider: 'lm_studio',
      lm_studio_url: lmStudioUrl,
      lm_model: lmModel,
    });
  }

  switchProvider(provider: string, model?: string): Observable<any> {
    return this.http.post(`${this.baseUrl}/lm_studio/config`, {
      provider,
      lm_model: model || '',
    });
  }

  // ── Bot execution ─────────────────────────────────────────────────────────
  runBot(botName: string, context: any = {}): Observable<any> {
    return this.http.post(`${this.baseUrl}/bot_tools/${botName}/run`, { context });
  }

  // ── Automation execution ─────────────────────────────────────────────────
  automationExecuteUrl(planId: string): string {
    return `${this.baseUrl}/automations/${planId}/execute`;
  }

  simulatePlan(planId: string): Observable<{ run_id: string; mode: 'simulation'; status: string }> {
    return this.http.post<{ run_id: string; mode: 'simulation'; status: string }>(`${this.baseUrl}/automations/${planId}/simulate`, {});
  }

  getSimulationRun(runId: string): Observable<SimulationRun> {
    return this.http.get<SimulationRun>(`${this.baseUrl}/automation_runs/${runId}`);
  }

  getSimulationRuns(planId: string): Observable<{ runs: SimulationRun[] }> {
    return this.http.get<{ runs: SimulationRun[] }>(`${this.baseUrl}/automations/${planId}/simulation_runs`);
  }

  getPermissionReview(planId: string): Observable<PermissionReview> {
    return this.http.get<PermissionReview>(`${this.baseUrl}/automations/${planId}/permission_review`);
  }

  simulationEventsUrl(runId: string): string {
    return `${this.baseUrl}/automation_runs/${runId}/events`;
  }

  patchPipelineSubtasks(id: string, subtasks: any[]): Observable<any> {
    return this.http.patch(`${this.baseUrl}/pipelines/${id}/subtasks`, { subtasks });
  }

  // ── Settings + Privacy ────────────────────────────────────────────────────
  getSettings(): Observable<any> {
    return this.http.get(`${this.baseUrl}/settings`);
  }

  updateSettings(settings: any): Observable<any> {
    return this.http.post(`${this.baseUrl}/settings`, settings);
  }

  getAuditLogs(): Observable<any> {
    return this.http.get(`${this.baseUrl}/audit_logs`);
  }

  triggerPurge(): Observable<any> {
    return this.http.post(`${this.baseUrl}/purge`, {});
  }

  // ── Health ────────────────────────────────────────────────────────────────
  getHealth(): Observable<any> {
    return this.http.get(`${this.baseUrl.replace('/api', '')}/`);
  }

  // ── Legacy dashboard compat ───────────────────────────────────────────────
  getTasks(): Observable<any> {
    return this.http.get(`${this.baseUrl}/tasks`);
  }

  getBots(): Observable<any> {
    return this.http.get(`${this.baseUrl}/bots`);
  }

  dryRunBot(botId: number): Observable<any> {
    return this.http.post(`${this.baseUrl}/bots/${botId}/dry_run`, {});
  }

  approveBot(botId: number): Observable<any> {
    return this.http.post(`${this.baseUrl}/bots/${botId}/approve`, {});
  }
}
