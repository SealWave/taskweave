import { CommonModule, DatePipe } from '@angular/common';
import { Component, OnDestroy, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { ApiService } from '../api.service';

interface Pipeline { id: string; name?: string; main_task?: string; status: string; }
interface Usage { input_tokens: number | null; output_tokens: number | null; total_tokens: number | null; availability: 'available' | 'partial' | 'unavailable'; model_calls: number; }
interface Conversation { id: string; pipeline_id: string; status: string; goal: string | null; plan_id: string | null; created_at: string; token_usage: Usage; inlineEvents?: ConversationEvent[]; }
interface ConversationEvent { seq: number; actor: string; event_type: string; payload: Record<string, any>; created_at: string; }
interface PipelineHistory { pipeline: Pipeline; conversations: Conversation[]; annotation?: Conversation; nextCursor?: string | null; hasMore?: boolean; }

@Component({
  selector: 'app-agents', standalone: true,
  imports: [CommonModule, DatePipe, FormsModule, RouterLink],
  templateUrl: './agents.html', styleUrls: ['./agents.css'],
})
export class AgentsComponent implements OnInit, OnDestroy {
  pipelines = signal<Pipeline[]>([]);
  history = signal<PipelineHistory[]>([]);
  selectedPipeline = signal<Pipeline | null>(null);
  selectedConversation = signal<Conversation | null>(null);
  events = signal<ConversationEvent[]>([]);
  loading = signal(true);
  busy = signal(false);
  error = signal('');
  streamStatus = signal('');
  goal = '';
  private source: EventSource | null = null;

  constructor(private api: ApiService, private route: ActivatedRoute) {}

  ngOnInit(): void {
    this.route.queryParams.subscribe(params => {
      const requestedPipeline = params['pipeline'];
      if (requestedPipeline) setTimeout(() => {
        const match = this.pipelines().find(p => p.id === requestedPipeline);
        if (match) this.selectedPipeline.set(match);
      });
    });
    this.loadHistory();
  }

  ngOnDestroy(): void { this.closeStream(); }

  loadHistory(): void {
    this.loading.set(true);
    this.error.set('');
    this.api.getPipelines().subscribe({
      next: response => {
        const pipelines: Pipeline[] = response.pipelines ?? [];
        this.pipelines.set(pipelines);
        const histories: PipelineHistory[] = pipelines.map(pipeline => ({ pipeline, conversations: [] }));
        this.history.set(histories);
        if (!this.selectedPipeline()) {
          const requestedId = this.route.snapshot.queryParamMap.get('pipeline');
          this.selectedPipeline.set(pipelines.find(p => p.id === requestedId) ?? null);
        }
        for (const entry of histories) {
          this.api.getPipelineConversations(entry.pipeline.id).subscribe({
            next: page => this.history.update(items => items.map(item => item.pipeline.id === entry.pipeline.id
              ? { ...item, conversations: page.data ?? [], nextCursor: page.pagination?.next_cursor, hasMore: page.pagination?.has_more } : item)),
          });
          this.api.getPipelineAnnotationHistory(entry.pipeline.id).subscribe({
            next: result => {
              const sourceEvents = (result.events ?? []).filter((event: any) => event.event_type === 'message');
              if (!sourceEvents.length) return;
              const inlineEvents: ConversationEvent[] = sourceEvents.flatMap((source: any) => {
                const exchange = source.payload?.messages ?? [];
                return exchange.map((message: any, index: number) => ({
                  seq: source.seq * 10 + index, actor: message.role === 'user' ? 'user' : source.actor,
                  event_type: 'message', payload: { summary: message.role === 'user' ? message.content : JSON.stringify(message.content) },
                  created_at: source.created_at,
                }));
              });
              if (!inlineEvents.length) return;
              const annotation: Conversation = {
                id: `annotation:${entry.pipeline.id}`, pipeline_id: entry.pipeline.id, status: 'completed',
                goal: 'Capture processing and annotation history', plan_id: null,
                created_at: sourceEvents[0].created_at,
                token_usage: { input_tokens: null, output_tokens: null, total_tokens: null, availability: 'unavailable', model_calls: 0 },
                inlineEvents,
              };
              this.history.update(items => items.map(item => item.pipeline.id === entry.pipeline.id ? { ...item, annotation } : item));
            },
          });
        }
        this.loading.set(false);
      },
      error: () => { this.error.set('Pipelines could not be loaded. Check that the backend is running.'); this.loading.set(false); },
    });
  }

  pipelineLabel(pipeline: Pipeline): string {
    return pipeline.name || pipeline.main_task || `Pipeline ${pipeline.id.slice(0, 8)}`;
  }

  conversationsFor(pipelineId: string): Conversation[] {
    const group = this.history().find(entry => entry.pipeline.id === pipelineId);
    return [...(group?.conversations ?? []), ...(group?.annotation ? [group.annotation] : [])];
  }

  loadMoreConversations(group: PipelineHistory): void {
    if (!group.nextCursor) return;
    this.api.getPipelineConversations(group.pipeline.id, 20, group.nextCursor).subscribe({
      next: page => this.history.update(items => items.map(item => item.pipeline.id === group.pipeline.id
        ? { ...item, conversations: [...item.conversations, ...(page.data ?? [])], nextCursor: page.pagination?.next_cursor, hasMore: page.pagination?.has_more }
        : item)),
    });
  }

  selectPipeline(pipeline: Pipeline): void {
    this.selectedPipeline.set(pipeline);
    this.selectedConversation.set(null);
    this.events.set([]);
    this.goal = '';
    this.closeStream();
  }

  startConversation(): void {
    const pipeline = this.selectedPipeline();
    if (!pipeline || this.busy()) return;
    this.busy.set(true);
    this.error.set('');
    this.api.startPipelineConversation(pipeline.id, this.goal.trim() || undefined).subscribe({
      next: result => {
        const conversation: Conversation = {
          id: result.conversation_id, pipeline_id: result.pipeline_id, status: result.status,
          goal: this.goal.trim() || null, plan_id: null, created_at: new Date().toISOString(),
          token_usage: { input_tokens: null, output_tokens: null, total_tokens: null, availability: 'unavailable', model_calls: 0 },
        };
        this.selectedConversation.set(conversation);
        this.events.set([]);
        this.refreshPipelineHistory(pipeline.id);
        this.openStream(conversation.id, 0);
        this.goal = '';
      },
      error: e => { this.error.set(e.error?.detail ?? 'Could not start planning for this pipeline.'); this.busy.set(false); },
      complete: () => this.busy.set(false),
    });
  }

  selectConversation(conversation: Conversation): void {
    this.closeStream();
    this.selectedConversation.set(conversation);
    this.events.set([]);
    this.goal = '';
    if (conversation.inlineEvents) {
      this.events.set(conversation.inlineEvents);
      this.streamStatus.set('Historical pipeline annotation · token usage was not recorded');
      return;
    }
    this.streamStatus.set('');
    this.loadAllEvents(conversation.id, undefined, []);
  }

  private loadAllEvents(conversationId: string, cursor: string | undefined, accumulated: ConversationEvent[]): void {
    this.api.getPipelineConversationEvents(conversationId, 100, cursor).subscribe({
      next: page => {
        const combined = [...accumulated, ...(page.data ?? [])];
        if (page.pagination?.has_more && page.pagination.next_cursor) {
          this.loadAllEvents(conversationId, page.pagination.next_cursor, combined);
          return;
        }
        this.events.set(combined);
        const conversation = this.selectedConversation();
        if (conversation?.id !== conversationId) return;
        if (conversation.status === 'running' || conversation.status === 'queued') {
          const last = this.events().at(-1)?.seq ?? 0;
          this.openStream(conversation.id, last);
        }
      },
      error: e => this.error.set(e.error?.detail ?? 'Conversation history could not be loaded.'),
    });
  }

  private refreshPipelineHistory(pipelineId: string): void {
    if (!pipelineId) return;
    this.api.getPipelineConversations(pipelineId).subscribe({
      next: page => {
        const conversations = page.data ?? [];
        this.history.update(items => items.map(item => item.pipeline.id === pipelineId
          ? { ...item, conversations, nextCursor: page.pagination?.next_cursor, hasMore: page.pagination?.has_more } : item));
        const current = this.selectedConversation();
        const updated = conversations.find((item: Conversation) => item.id === current?.id);
        if (updated) this.selectedConversation.set(updated);
      },
    });
  }

  private openStream(conversationId: string, cursor: number): void {
    this.closeStream();
    this.streamStatus.set('Live updates connected');
    this.source = new EventSource(this.api.pipelineConversationStreamUrl(conversationId, cursor));
    this.source.onmessage = event => {
      try { this.appendEvent(JSON.parse(event.data) as ConversationEvent); }
      catch { /* Ignore malformed event frames; saved history remains available. */ }
    };
    this.source.onerror = () => {
      this.streamStatus.set('Live connection paused. Reload the conversation to reconnect.');
      this.closeStream();
      this.refreshPipelineHistory(this.selectedConversation()?.pipeline_id ?? '');
    };
  }

  private appendEvent(event: ConversationEvent): void {
    if (!event?.seq || this.events().some(existing => existing.seq === event.seq)) return;
    this.events.update(items => [...items, event].sort((a, b) => a.seq - b.seq));
    const conversation = this.selectedConversation();
    if (conversation && event.event_type === 'plan_complete') {
      const payload = event.payload;
      this.selectedConversation.set({ ...conversation, status: 'completed', plan_id: payload['plan_id'] ?? null });
      this.refreshPipelineHistory(conversation.pipeline_id);
      this.closeStream();
    }
    if (conversation && event.event_type === 'error')
      this.selectedConversation.set({ ...conversation, status: 'failed' });
    if (conversation && event.event_type === 'error') this.closeStream();
  }

  private closeStream(): void {
    this.source?.close();
    this.source = null;
  }

  liveProgressLabel(): string {
    const event = this.events().at(-1);
    if (!event) return 'Connecting to the live planning run…';
    const payload = event.payload;
    switch (event.event_type) {
      case 'goal': return 'Starting the planning run…';
      case 'agent_start': return this.stageStartLabel(payload['agent']);
      case 'agent_usage': return `Generating with ${payload['model'] ?? 'the selected model'}…`;
      case 'agent_done': return `${this.agentName(payload['agent'])} finished; preparing the next step…`;
      case 'message': return payload['summary'] ?? 'Preparing the next planning step…';
      default: return 'Working through the recorded task…';
    }
  }

  eventActorLabel(event: ConversationEvent): string {
    if (event.event_type === 'goal') return 'You';
    if (event.actor === 'user') return 'You';
    return this.agentName(event.payload['agent']);
  }

  eventLabel(event: ConversationEvent): string {
    const payload = event.payload;
    switch (event.event_type) {
      case 'goal': return payload['text'] ?? 'Planning goal';
      case 'agent_start': return this.stageStartLabel(payload['agent']);
      case 'agent_done': return `${this.agentName(payload['agent'])} ${payload['status'] === 'completed' ? 'finished' : (payload['status'] ?? 'finished')}`;
      case 'agent_usage': return `Model call ${payload['call_index'] ?? ''} · ${payload['model'] ?? 'model usage'}`;
      case 'plan_complete': return payload['summary'] ?? 'Planning finished';
      case 'error': return payload['message'] ?? 'Planning failed';
      default: return payload['summary'] ?? payload['content'] ?? 'Update';
    }
  }

  private agentName(name: unknown): string {
    const names: Record<string, string> = {
      pipeline_reader: 'Pipeline reader',
      bot_planner: 'Plan builder',
      bot_builder: 'Task bot builder',
    };
    return typeof name === 'string' ? (names[name] ?? name.replaceAll('_', ' ')) : 'PCOS';
  }

  private stageStartLabel(name: unknown): string {
    const stages: Record<string, string> = {
      pipeline_reader: 'Reading and organizing the captured task…',
      bot_planner: 'Generating a structured plan from the captured tasks…',
      bot_builder: 'Preparing a typed task bot from the plan…',
    };
    return typeof name === 'string' ? (stages[name] ?? `${this.agentName(name)} started…`) : 'Starting the next planning step…';
  }

  tokenLabel(value: number | null | undefined): string { return value === null || value === undefined ? 'Unavailable' : value.toLocaleString(); }

  usageDescription(usage: Usage): string {
    if (!usage || usage.availability === 'unavailable') return 'Provider did not report token counts';
    return usage.availability === 'partial' ? 'Partial provider-reported usage' : 'Provider-reported usage';
  }
}
