import { Component, signal, computed } from '@angular/core';
import { CommonModule, DatePipe } from '@angular/common';
import { Router, ActivatedRoute } from '@angular/router';
import { ApiService } from '../api.service';
import { PipelineGraphComponent } from './pipeline-graph';

interface Pipeline {
  id: string;
  session_id: string;
  main_task: string;
  main_intent: string;
  confidence: number;
  status: string;
  created_at: string;
  raw_event_count: number;
  name?: string;
  subtasks?: any[];
}

@Component({
  selector: 'app-pipelines',
  standalone: true,
  imports: [CommonModule, DatePipe, PipelineGraphComponent],
  templateUrl: './pipelines.html',
  styleUrls: ['./pipelines.css']
})
export class PipelinesComponent {
  pipelines = signal<Pipeline[]>([]);
  loading = signal(true);
  loadError = signal('');
  detailError = signal('');
  processing = signal(false);
  selected = signal<Pipeline | null>(null);
  subtasks = signal<any[]>([]);
  subtasksLoading = signal(false);
  statusFilter = signal('all');

  // Multi-select + delete state
  selectedIds = signal<Set<string>>(new Set());
  confirmingDelete = signal<'single' | 'batch' | null>(null);
  deletingId = signal<string | null>(null);
  deleteError = signal('');

  allSelected = computed(() =>
    this.filtered().length > 0 &&
    this.filtered().every(p => this.selectedIds().has(p.id))
  );

  constructor(private api: ApiService, private router: Router, private route: ActivatedRoute) {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.loadError.set('');
    this.selectedIds.set(new Set());
    this.api.getPipelines().subscribe({
      next: r => {
        const pipelines = r.pipelines ?? [];
        this.pipelines.set(pipelines);
        const requested = this.route.snapshot.queryParamMap.get('pipeline') ?? sessionStorage.getItem('pcos.selectedPipeline');
        const match = pipelines.find((p: Pipeline) => p.id === requested || p.id === this.selected()?.id)
          ?? (pipelines.length === 1 ? pipelines[0] : undefined);
        if (match) this.select(match);
        this.loading.set(false);
      },
      error: () => { this.pipelines.set([]); this.loadError.set('Backend offline or pipelines could not be loaded.'); this.loading.set(false); },
    });
  }

  processNew(): void {
    this.processing.set(true);
    this.api.processPipelines().subscribe({
      next: () => { this.load(); this.processing.set(false); },
      error: () => this.processing.set(false),
    });
  }

  select(p: Pipeline): void {
    this.selected.set(p);
    sessionStorage.setItem('pcos.selectedPipeline', p.id);
    this.detailError.set('');
    this.subtasksLoading.set(true);
    this.api.getPipelineSubtasks(p.id).subscribe({
      next: r => this.subtasks.set(r.subtasks ?? []),
      error: () => { this.subtasks.set([]); this.detailError.set('Pipeline steps could not be loaded.'); this.subtasksLoading.set(false); },
      complete: () => this.subtasksLoading.set(false),
    });
  }

  onPipelineKey(event: KeyboardEvent, pipeline: Pipeline): void {
    if (event.target !== event.currentTarget) return;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      this.select(pipeline);
    }
  }

  clearSelection(): void {
    this.selected.set(null);
    this.subtasks.set([]);
  }

  buildAgent(pipelineId: string): void {
    this.router.navigate(['/agent-builder'], { queryParams: { pipeline: pipelineId } });
  }

  filtered(): Pipeline[] {
    const f = this.statusFilter();
    const all = this.pipelines();
    if (f === 'all') return all;
    return all.filter(p => p.status === f);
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
    if (this.allSelected()) {
      this.selectedIds.set(new Set());
    } else {
      this.selectedIds.set(new Set(this.filtered().map(p => p.id)));
    }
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
      this.api.deletePipeline(id).subscribe({
        next: () => {
          if (this.selected()?.id === id) this.clearSelection();
          this.cancelDelete();
          this.load();
        },
        error: e => this.deleteError.set(e.error?.detail ?? 'Delete failed'),
      });
    } else if (mode === 'batch') {
      const ids = Array.from(this.selectedIds());
      this.api.deletePipelinesBatch(ids).subscribe({
        next: () => {
          if (this.selected() && ids.includes(this.selected()!.id)) this.clearSelection();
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

  startEditName(p: Pipeline, event: Event): void {
    event.stopPropagation();
    this.editingNameId.set(p.id);
    this.editingNameValue = p.name || p.main_task || '';
  }

  saveEditName(id: string): void {
    if (!this.editingNameValue.trim()) { this.cancelEditName(); return; }
    this.api.renamePipeline(id, this.editingNameValue.trim()).subscribe({
      next: () => { this.editingNameId.set(null); this.load(); },
      error: () => this.editingNameId.set(null),
    });
  }

  cancelEditName(): void { this.editingNameId.set(null); }

  // ── Graph edit handler ────────────────────────────────────────────────────
  onGraphChanged(event: { nodes: any[] }): void {
    const pid = this.selected()?.id;
    if (!pid) return;
    this.api.patchPipelineSubtasks(pid, event.nodes).subscribe({
      next: () => {},
      error: e => console.error('Failed to save graph edits:', e),
    });
  }
}
