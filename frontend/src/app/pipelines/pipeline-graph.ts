import {
  Component, Input, Output, EventEmitter,
  signal, OnChanges, SimpleChanges, HostListener,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

export interface GraphNode {
  id: string;
  label: string;
  description: string;
  type: 'main' | 'subtask';
  subtype?: string;   // deterministic | llm_required | web_required
  stepCount?: number;
  x: number;
  y: number;
}

export interface GraphEdge { from: string; to: string; }

@Component({
  selector: 'app-pipeline-graph',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
<div class="graph-wrap">

  <!-- SVG canvas for edges -->
  <svg class="graph-svg" [attr.width]="canvasW" [attr.height]="canvasH">
    <defs>
      <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
        <path d="M0,0 L0,6 L8,3 z" fill="#4b5563"/>
      </marker>
    </defs>
    <g *ngFor="let e of edges">
      <line
        [attr.x1]="nodeById(e.from)?.x ?? 0"
        [attr.y1]="nodeById(e.from)?.y ?? 0"
        [attr.x2]="nodeById(e.to)?.x ?? 0"
        [attr.y2]="nodeById(e.to)?.y ?? 0"
        stroke="#374151" stroke-width="2"
        marker-end="url(#arrow)"
        [class.edge-highlighted]="isConnected(e)"
      />
    </g>

    <!-- Add-between buttons on edges -->
    <g *ngFor="let e of edges" class="add-between-group"
       (click)="onAddBetween(e)">
      <circle
        [attr.cx]="midX(e)"
        [attr.cy]="midY(e)"
        r="10" fill="#1f2937" stroke="#4b5563" stroke-width="1.5"
        class="add-btn-circle"
      />
      <text [attr.x]="midX(e)" [attr.y]="midY(e) + 5"
            text-anchor="middle" fill="#9ca3af" font-size="14" class="add-btn-text">+</text>
    </g>
  </svg>

  <!-- Nodes -->
  <div
    *ngFor="let n of nodes"
    class="graph-node"
    [class.node-main]="n.type === 'main'"
    [class.node-selected]="selectedId() === n.id"
    [class.node-det]="n.subtype === 'deterministic'"
    [class.node-llm]="n.subtype === 'llm_required'"
    [class.node-web]="n.subtype === 'web_required'"
    [style.left.px]="n.x - nodeRadius(n)"
    [style.top.px]="n.y - nodeRadius(n)"
    [style.width.px]="nodeRadius(n) * 2"
    [style.height.px]="nodeRadius(n) * 2"
    [attr.title]="n.label"
    (click)="selectNode(n)"
    (mousedown)="startDrag($event, n)"
  >
    <span class="node-icon">{{ nodeIcon(n) }}</span>
    <span class="node-label">{{ n.label }}</span>
  </div>

  <!-- Node detail / edit panel -->
  <div class="node-panel" *ngIf="selectedNode() as sn">
    <div class="panel-head">
      <span class="panel-type-badge" [ngClass]="'pt-' + sn.type">
        {{ sn.type === 'main' ? '⚑ Main Task' : '◉ Subtask' }}
      </span>
      <button class="panel-close" (click)="selectedId.set(null)">✕</button>
    </div>

    <!-- Editable name -->
    <div class="panel-field">
      <label>Name</label>
      <input class="panel-input" [(ngModel)]="editLabel"
             (blur)="commitEdit(sn)"
             (keyup.enter)="commitEdit(sn)"
             (keyup.escape)="cancelEdit()" />
    </div>

    <!-- Editable description -->
    <div class="panel-field">
      <label>Description / Intent</label>
      <textarea class="panel-textarea" rows="3" [(ngModel)]="editDesc"
                (blur)="commitEdit(sn)"
                placeholder="Describe what this step does…"></textarea>
    </div>

    <!-- Type badges -->
    <div class="panel-badges" *ngIf="sn.type === 'subtask'">
      <span class="sbadge det" [class.active]="sn.subtype === 'deterministic'"
            (click)="setSubtype(sn, 'deterministic')">Deterministic</span>
      <span class="sbadge llm" [class.active]="sn.subtype === 'llm_required'"
            (click)="setSubtype(sn, 'llm_required')">LLM</span>
      <span class="sbadge web" [class.active]="sn.subtype === 'web_required'"
            (click)="setSubtype(sn, 'web_required')">Web</span>
    </div>

    <div class="panel-meta" *ngIf="sn.stepCount !== undefined">
      {{ sn.stepCount }} recorded steps
    </div>

    <!-- Agent improvement hint -->
    <div class="panel-hint">
      <span>💡</span>
      <span>Any edits here are passed to the AI agents when you build an automation.</span>
    </div>

    <button class="btn-delete-node" (click)="deleteNode(sn)" *ngIf="sn.type !== 'main'">
      Remove subtask
    </button>
  </div>

</div>
  `,
  styles: [`
.graph-wrap {
  position: relative;
  width: 100%;
  min-height: 340px;
  background: #0d1117;
  border: 1px solid #21262d;
  border-radius: 8px;
  overflow: hidden;
  user-select: none;
}
.graph-svg {
  position: absolute;
  top: 0; left: 0;
  pointer-events: none;
}
.add-between-group {
  pointer-events: all;
  cursor: pointer;
}
.add-btn-circle { transition: fill 0.15s; }
.add-between-group:hover .add-btn-circle { fill: #374151; }
.add-btn-text { pointer-events: none; }
.edge-highlighted { stroke: #60a5fa !important; }

/* ── Nodes ── */
.graph-node {
  position: absolute;
  border-radius: 50%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: box-shadow 0.15s, transform 0.1s;
  background: #161b22;
  border: 2px solid #30363d;
  text-align: center;
  padding: 6px;
  box-sizing: border-box;
}
.graph-node:hover { transform: scale(1.05); box-shadow: 0 0 0 3px #ffffff18; }
.graph-node.node-selected { box-shadow: 0 0 0 3px #60a5fa88; border-color: #60a5fa; }
.graph-node.node-main {
  background: linear-gradient(135deg, #1d4ed822, #1e3a5f);
  border-color: #3b82f6;
  box-shadow: 0 0 20px #3b82f622;
}
.graph-node.node-det { border-color: #10b981; }
.graph-node.node-llm { border-color: #a78bfa; }
.graph-node.node-web { border-color: #f59e0b; }
.node-icon { font-size: 1.1rem; line-height: 1; }
.node-label {
  font-size: 0.68rem;
  line-height: 1.1;
  color: #c9d1d9;
  max-width: calc(100% - 6px);
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: normal;
  margin-top: 2px;
}

/* ── Node detail panel ── */
.node-panel {
  position: absolute;
  top: 12px; right: 12px;
  width: 260px;
  background: #161b22;
  border: 1px solid #30363d;
  border-radius: 8px;
  padding: 14px;
  z-index: 10;
  box-shadow: 0 8px 24px #00000066;
}
.panel-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.panel-type-badge { font-size: 0.72rem; color: #8b949e; font-weight: 600; letter-spacing: 0.04em; }
.pt-main { color: #60a5fa; }
.pt-subtask { color: #a78bfa; }
.panel-close { background: none; border: none; color: #6b7280; cursor: pointer; font-size: 1rem; }
.panel-field { margin-bottom: 10px; }
.panel-field label { display: block; font-size: 0.7rem; color: #6b7280; margin-bottom: 4px; text-transform: uppercase; letter-spacing: 0.05em; }
.panel-input, .panel-textarea {
  width: 100%; background: #0d1117; border: 1px solid #30363d;
  border-radius: 4px; color: #e6edf3; padding: 6px 8px; font-size: 0.82rem;
  box-sizing: border-box; resize: vertical;
}
.panel-input:focus, .panel-textarea:focus { outline: none; border-color: #388bfd; }
.panel-badges { display: flex; gap: 6px; margin-bottom: 10px; flex-wrap: wrap; }
.sbadge {
  padding: 2px 8px; border-radius: 10px; font-size: 0.7rem; cursor: pointer;
  border: 1px solid #30363d; color: #6b7280; transition: all 0.15s;
}
.sbadge.det.active { border-color: #10b981; color: #10b981; background: #10b98118; }
.sbadge.llm.active { border-color: #a78bfa; color: #a78bfa; background: #a78bfa18; }
.sbadge.web.active { border-color: #f59e0b; color: #f59e0b; background: #f59e0b18; }
.sbadge:hover { border-color: #6b7280; color: #c9d1d9; }
.panel-meta { font-size: 0.72rem; color: #6b7280; margin-bottom: 8px; }
.panel-hint { display: flex; gap: 6px; background: #0d1117; border-radius: 4px; padding: 6px 8px; font-size: 0.72rem; color: #6b7280; margin-bottom: 10px; }
.btn-delete-node { width: 100%; padding: 6px; background: transparent; border: 1px solid #da363344; border-radius: 4px; color: #f85149; font-size: 0.78rem; cursor: pointer; }
.btn-delete-node:hover { background: #da363318; }
  `],
})
export class PipelineGraphComponent implements OnChanges {
  @Input() mainTask = '';
  @Input() mainIntent = '';
  @Input() subtaskData: any[] = [];
  @Output() graphChanged = new EventEmitter<{ nodes: any[] }>();

  nodes: GraphNode[] = [];
  edges: GraphEdge[] = [];

  canvasW = 700;
  canvasH = 340;

  selectedId = signal<string | null>(null);
  selectedNode = () => this.nodes.find(n => n.id === this.selectedId()) ?? null;

  editLabel = '';
  editDesc = '';

  private dragging: GraphNode | null = null;
  private dragOffX = 0;
  private dragOffY = 0;

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['subtaskData'] || changes['mainTask']) {
      this.buildGraph();
    }
  }

  private buildGraph(): void {
    const subtasks = this.subtaskData ?? [];
    const mainId = 'main';
    const centerX = 100;
    const centerY = this.canvasH / 2;

    const main: GraphNode = {
      id: mainId,
      label: this.mainTask || 'Main Task',
      description: this.mainIntent || '',
      type: 'main',
      x: centerX,
      y: centerY,
    };

    const cols = Math.max(1, subtasks.length);
    const spacing = Math.min(160, (this.canvasW - 260) / cols);
    const startX = centerX + 180;

    const children: GraphNode[] = subtasks.map((st, i) => ({
      id: st.id ?? `st-${i}`,
      label: st.name ?? `Step ${i + 1}`,
      description: st.description ?? '',
      type: 'subtask' as const,
      subtype: st.requires_web_agent ? 'web_required'
             : st.requires_llm ? 'llm_required'
             : 'deterministic',
      stepCount: st.steps?.length ?? 0,
      x: startX + i * spacing,
      y: centerY + (i % 2 === 0 ? -40 : 40),
    }));

    this.nodes = [main, ...children];
    this.edges = children.map((c, i) => ({
      from: i === 0 ? mainId : children[i - 1].id,
      to: c.id,
    }));

    this.canvasW = Math.max(700, startX + cols * spacing + 120);
    this.canvasH = 340;
  }

  nodeRadius(n: GraphNode): number { return n.type === 'main' ? 52 : 44; }

  nodeIcon(n: GraphNode): string {
    if (n.type === 'main') return '⚑';
    if (n.subtype === 'web_required') return '🌐';
    if (n.subtype === 'llm_required') return '🧠';
    return '⚙';
  }

  nodeById(id: string): GraphNode | undefined {
    return this.nodes.find(n => n.id === id);
  }

  midX(e: GraphEdge): number {
    const a = this.nodeById(e.from);
    const b = this.nodeById(e.to);
    return ((a?.x ?? 0) + (b?.x ?? 0)) / 2;
  }

  midY(e: GraphEdge): number {
    const a = this.nodeById(e.from);
    const b = this.nodeById(e.to);
    return ((a?.y ?? 0) + (b?.y ?? 0)) / 2;
  }

  isConnected(e: GraphEdge): boolean {
    const sel = this.selectedId();
    return sel === e.from || sel === e.to;
  }

  selectNode(n: GraphNode): void {
    if (this.dragging) return;
    this.selectedId.set(n.id);
    this.editLabel = n.label;
    this.editDesc = n.description;
  }

  commitEdit(n: GraphNode): void {
    n.label = this.editLabel || n.label;
    n.description = this.editDesc;
    this.nodes = [...this.nodes];
    this.emit();
  }

  cancelEdit(): void { this.selectedId.set(null); }

  setSubtype(n: GraphNode, sub: string): void {
    n.subtype = sub;
    this.nodes = [...this.nodes];
    this.emit();
  }

  deleteNode(n: GraphNode): void {
    this.nodes = this.nodes.filter(x => x.id !== n.id);
    this.edges = this.edges.filter(e => e.from !== n.id && e.to !== n.id);
    // reconnect edges around deleted node
    this.selectedId.set(null);
    this.rebuildEdges();
    this.emit();
  }

  onAddBetween(e: GraphEdge): void {
    const fromIdx = this.nodes.findIndex(n => n.id === e.from);
    const toNode = this.nodeById(e.to);
    const fromNode = this.nodeById(e.from);
    if (!toNode || !fromNode) return;

    const newId = `st-new-${Date.now()}`;
    const newNode: GraphNode = {
      id: newId,
      label: 'New Subtask',
      description: '',
      type: 'subtask',
      subtype: 'deterministic',
      stepCount: 0,
      x: this.midX(e),
      y: this.midY(e) + 60,
    };

    // Insert into nodes after fromIdx
    const insertAt = fromIdx + 1;
    this.nodes.splice(insertAt, 0, newNode);
    this.nodes = [...this.nodes];
    this.rebuildEdges();
    this.selectedId.set(newId);
    this.editLabel = 'New Subtask';
    this.editDesc = '';
    this.emit();
  }

  private rebuildEdges(): void {
    const subtasks = this.nodes.filter(n => n.type === 'subtask');
    const mainId = this.nodes.find(n => n.type === 'main')?.id ?? 'main';
    this.edges = subtasks.map((c, i) => ({
      from: i === 0 ? mainId : subtasks[i - 1].id,
      to: c.id,
    }));
  }

  private emit(): void {
    this.graphChanged.emit({ nodes: this.nodes.map(n => ({
      id: n.id, label: n.label, description: n.description,
      type: n.type, subtype: n.subtype,
    })) });
  }

  // ── Drag to reposition ────────────────────────────────────────────────────
  startDrag(ev: MouseEvent, n: GraphNode): void {
    this.dragging = n;
    const rect = (ev.currentTarget as HTMLElement)
      .closest('.graph-wrap')!.getBoundingClientRect();
    this.dragOffX = ev.clientX - rect.left - n.x;
    this.dragOffY = ev.clientY - rect.top - n.y;
    ev.stopPropagation();
  }

  @HostListener('document:mousemove', ['$event'])
  onMouseMove(ev: MouseEvent): void {
    if (!this.dragging) return;
    const wrap = document.querySelector('.graph-wrap');
    if (!wrap) return;
    const rect = wrap.getBoundingClientRect();
    this.dragging.x = ev.clientX - rect.left - this.dragOffX;
    this.dragging.y = ev.clientY - rect.top - this.dragOffY;
    this.nodes = [...this.nodes];
  }

  @HostListener('document:mouseup')
  onMouseUp(): void { this.dragging = null; }
}
