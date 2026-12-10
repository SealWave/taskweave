import { Component, signal, computed } from '@angular/core';
import { CommonModule, DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { ApiService } from '../api.service';
import { forkJoin, of } from 'rxjs';
import { catchError } from 'rxjs/operators';

interface BotTool {
  name: string;
  description?: string;
  target_app?: string;
  status?: string;
  run_count?: number;
  success_count?: number;
  last_run_at?: string;
}
interface TypedBotDraft { id: string; version: number; definition: { name: string; description: string }; created_at: string; updated_at: string; source_pipeline_id?: string | null; source_task_node_id?: string | null; source_conversation_id?: string | null; }

@Component({
  selector: 'app-bots',
  standalone: true,
  imports: [CommonModule, DatePipe, FormsModule],
  templateUrl: './bots.html',
  styleUrls: ['./bots.css']
})
export class BotsComponent {
  bots = signal<BotTool[]>([]);
  drafts = signal<TypedBotDraft[]>([]);
  draftPermissions = signal<Record<string, { desktop: string[]; browser: string[] }>>({});
  loading = signal(true);
  selected = signal<BotTool | null>(null);
  searchText = signal('');

  constructor(private api: ApiService, private router: Router) {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    forkJoin({
      legacy: this.api.getBotTools().pipe(catchError(() => of({ bot_tools: [] }))),
      drafts: this.api.getTypedBotDrafts().pipe(catchError(() => of({ data: [] }))),
    }).subscribe({
      next: result => {
        const legacy = result.legacy.bot_tools ?? result.legacy ?? [];
        this.bots.set(legacy.map((item: BotTool | string) => typeof item === 'string'
          ? { name: item, status: 'legacy' }
          : item));
        const drafts: TypedBotDraft[] = result.drafts.data ?? [];
        this.drafts.set(drafts);
        for (const draft of drafts) this.loadDraftPermissions(draft.id);
      },
      complete: () => this.loading.set(false),
    });
  }

  private loadDraftPermissions(draftId: string): void {
    this.api.getTypedBotDraft(draftId).subscribe({
      next: result => {
        const steps = result.definition?.workflow?.steps ?? [];
        const desktop: string[] = Array.from(new Set<string>(steps.filter((step: any) => step.desktop_action)
          .map((step: any) => this.actionPermissionLabel(step.desktop_action))));
        const browser: string[] = Array.from(new Set<string>(steps.filter((step: any) => step.browser_action)
          .map((step: any) => `${step.browser_action.operation} · ${step.browser_action.domain}`)));
        this.draftPermissions.update(current => ({ ...current, [draftId]: { desktop, browser } }));
      },
    });
  }

  private actionPermissionLabel(action: any): string {
    if (action.operation === 'launch_application') return `Launch ${action.application}`;
    if (action.operation === 'take_screenshot') return 'Read screen';
    if (action.operation.startsWith('mouse_')) return `Mouse input · ${action.operation.replace('mouse_', '')}`;
    return `Keyboard input · ${action.operation.replace('_', ' ')}`;
  }

  filtered = computed(() => {
    const q = this.searchText().toLowerCase();
    if (!q) return this.bots();
    return this.bots().filter(b =>
      b.name?.toLowerCase().includes(q) ||
      b.description?.toLowerCase().includes(q) ||
      b.target_app?.toLowerCase().includes(q)
    );
  });

  filteredDrafts = computed(() => {
    const q = this.searchText().toLowerCase();
    if (!q) return this.drafts();
    return this.drafts().filter(d => d.definition?.name?.toLowerCase().includes(q) || d.definition?.description?.toLowerCase().includes(q));
  });

  select(bot: BotTool): void { this.selected.set(bot); }
  activateBotRow(event: KeyboardEvent, bot: BotTool): void {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    this.select(bot);
  }
  clear(): void { this.selected.set(null); }

  createTaskAgent(draft: TypedBotDraft): void {
    if (!draft.source_pipeline_id || !draft.source_task_node_id) return;
    this.router.navigate(['/agent-builder'], { queryParams: {
      pipeline: draft.source_pipeline_id,
      task: draft.source_task_node_id,
      name: `${draft.definition.name} agent`,
      goal: draft.definition.description,
    } });
  }

  canCreateTaskAgent(draft: TypedBotDraft): boolean {
    const required = this.draftPermissions()[draft.id];
    return !!draft.source_pipeline_id && !!draft.source_task_node_id &&
      !!required?.desktop.length && !required.browser.length;
  }

  successRate(bot: BotTool): string {
    if (!bot.run_count) return 'No runs';
    const rate = ((bot.success_count ?? 0) / bot.run_count * 100).toFixed(0);
    return `${rate}%`;
  }
}
