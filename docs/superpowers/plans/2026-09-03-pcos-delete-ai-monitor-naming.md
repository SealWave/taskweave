# PCOS — Delete, AI Monitor Enhancement & Naming Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add deletion (with confirm + multi-select) for pipelines and automations; enhance the AI Monitor (Agents tab) to show pipeline-creation traces and automation/bot-building traces live and in history; and surface human-readable names for pipelines, automations, and bots.

**Architecture:** Three independent vertical slices — (1) backend DELETE APIs + store functions + frontend deletion UI; (2) pipeline ingestion trace stored and surfaced in AI Monitor alongside existing automation traces; (3) name fields added to pipeline/automation/bot_tool tables with PATCH endpoints and editable UI. Each slice is independently testable.

**Tech Stack:** Python 3.11+, FastAPI, SQLite (via existing `memory_store`), Angular 18 standalone components, existing `BaseAgent` SSE infrastructure.

## Global Constraints

- Python files: follow existing style — no type annotations beyond what's already present, SQLite via `get_connection()` from `app.db.memory_store`
- Angular: standalone components only, Angular signals (`signal()`, `computed()`), no NgRx
- No new npm packages — use only packages already in `frontend/node_modules`
- Backend at `backend/app/`, frontend at `frontend/src/app/`
- All tests in `backend/tests/`, run with `PYTHONPATH=$(pwd) python -m pytest tests/ -v` from `backend/`
- Do NOT use `--reload` flag for test runs
- API base path: `/api/` (all routes under this prefix)
- CORS already configured — no changes needed

---

## Task 1: Backend — Delete APIs for Pipelines and Automations

**Files:**
- Modify: `backend/app/db/pipeline_store.py`
- Modify: `backend/app/db/automation_store.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_db_stores.py`

**Interfaces:**
- Produces: `DELETE /api/pipelines/{id}` → `{"status": "deleted", "id": "..."}`
- Produces: `DELETE /api/pipelines/batch` body `{"ids": [...]}` → `{"status": "deleted", "count": N}`
- Produces: `DELETE /api/automations/{id}` → `{"status": "deleted", "id": "..."}`
- Produces: `DELETE /api/automations/batch` body `{"ids": [...]}` → `{"status": "deleted", "count": N}`
- Produces in pipeline_store: `delete_pipeline(pipeline_id: str) -> None`
- Produces in automation_store: `delete_automation_plan(plan_id: str) -> None`

- [ ] **Step 1: Write failing tests**

```python
# In backend/tests/test_db_stores.py — add at end of file:

def test_delete_pipeline(tmp_db):
    from app.db.pipeline_store import save_pipeline, get_pipeline_by_id, delete_pipeline
    from app.models.pipeline import Pipeline
    from datetime import datetime
    p = Pipeline(id="del-test-1", session_id="s1", source_db_path="/tmp/x.db",
                 created_at=datetime.now().isoformat(), main_task="Delete me",
                 main_intent="test", confidence=0.9, raw_event_count=1,
                 duration_s=1.0, status="ready", subtasks=[])
    save_pipeline(p)
    assert get_pipeline_by_id("del-test-1") is not None
    delete_pipeline("del-test-1")
    assert get_pipeline_by_id("del-test-1") is None

def test_delete_automation_plan(tmp_db):
    from app.db.automation_store import save_automation_plan, get_automation_plan, delete_automation_plan
    from app.models.task_tree import AutomationPlan
    plan = AutomationPlan(id="del-plan-1", pipeline_id="p1",
                          created_at="2026-01-01T00:00:00", status="planned", steps=[])
    save_automation_plan(plan)
    assert get_automation_plan("del-plan-1") is not None
    delete_automation_plan("del-plan-1")
    assert get_automation_plan("del-plan-1") is None

def test_delete_nonexistent_is_noop(tmp_db):
    from app.db.pipeline_store import delete_pipeline
    from app.db.automation_store import delete_automation_plan
    delete_pipeline("does-not-exist")   # must not raise
    delete_automation_plan("does-not-exist")   # must not raise
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) python -m pytest tests/test_db_stores.py::test_delete_pipeline tests/test_db_stores.py::test_delete_automation_plan tests/test_db_stores.py::test_delete_nonexistent_is_noop -v
```
Expected: FAIL with `ImportError: cannot import name 'delete_pipeline'`

- [ ] **Step 3: Add `delete_pipeline` to pipeline_store.py**

```python
# Add at end of backend/app/db/pipeline_store.py:

def delete_pipeline(pipeline_id: str) -> None:
    """Delete a pipeline and its processed_sessions entry. No-op if not found."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM pipelines WHERE id = ?", (pipeline_id,))
    cursor.execute("DELETE FROM processed_sessions WHERE pipeline_id = ?", (pipeline_id,))
    conn.commit()
    conn.close()
```

- [ ] **Step 4: Add `delete_automation_plan` to automation_store.py**

```python
# Add at end of backend/app/db/automation_store.py:

def delete_automation_plan(plan_id: str) -> None:
    """Delete an automation plan and its associated agent runs. No-op if not found."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM agent_runs WHERE plan_id = ?", (plan_id,))
    cursor.execute("DELETE FROM automation_plans WHERE id = ?", (plan_id,))
    conn.commit()
    conn.close()
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) python -m pytest tests/test_db_stores.py::test_delete_pipeline tests/test_db_stores.py::test_delete_automation_plan tests/test_db_stores.py::test_delete_nonexistent_is_noop -v
```
Expected: all 3 PASS

- [ ] **Step 6: Add DELETE routes to main.py**

Add the following routes in `backend/app/main.py` after the existing GET `/api/pipelines/{pipeline_id}` route. Also add imports at the top:

```python
# Add to imports at top of main.py:
from app.db.pipeline_store import list_pipelines, get_pipeline_by_id, delete_pipeline
from app.db.automation_store import (
    list_automation_plans, get_automation_plan,
    list_agent_runs, get_agent_run_trace, get_all_bot_tool_names,
    get_agent_run, get_runs_for_plan, delete_automation_plan,
)
```

```python
# Add after GET /api/pipelines/{pipeline_id}/subtasks route:

@app.delete("/api/pipelines/{pipeline_id}")
def delete_pipeline_route(pipeline_id: str):
    """Delete a single pipeline by ID."""
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    delete_pipeline(pipeline_id)
    return {"status": "deleted", "id": pipeline_id}


@app.delete("/api/pipelines/batch")
def delete_pipelines_batch(payload: dict):
    """Delete multiple pipelines. Body: {"ids": ["id1", "id2"]}"""
    ids = payload.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="No ids provided")
    for pid in ids:
        delete_pipeline(pid)
    return {"status": "deleted", "count": len(ids)}


# Add after GET /api/automations/{plan_id}/runs route:

@app.delete("/api/automations/{plan_id}")
def delete_automation_route(plan_id: str):
    """Delete a single automation plan and its agent runs."""
    plan = get_automation_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Automation plan not found")
    delete_automation_plan(plan_id)
    return {"status": "deleted", "id": plan_id}


@app.delete("/api/automations/batch")
def delete_automations_batch(payload: dict):
    """Delete multiple automation plans. Body: {"ids": ["id1", "id2"]}"""
    ids = payload.get("ids", [])
    if not ids:
        raise HTTPException(status_code=400, detail="No ids provided")
    for aid in ids:
        delete_automation_plan(aid)
    return {"status": "deleted", "count": len(ids)}
```

- [ ] **Step 7: Smoke test the routes**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) python -m pytest tests/test_db_stores.py -v
```
Expected: all pass (no regressions)

- [ ] **Step 8: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add backend/app/db/pipeline_store.py backend/app/db/automation_store.py backend/app/main.py backend/tests/test_db_stores.py
git commit -m "feat: add DELETE APIs for pipelines and automations with batch support"
```

---

## Task 2: Frontend — Delete UI with Multi-Select and Confirm Dialog

**Files:**
- Modify: `frontend/src/app/api.service.ts`
- Modify: `frontend/src/app/pipelines/pipelines.ts`
- Modify: `frontend/src/app/pipelines/pipelines.html`
- Modify: `frontend/src/app/automations/automations.ts`
- Modify: `frontend/src/app/automations/automations.html`

**Interfaces:**
- Consumes: `DELETE /api/pipelines/{id}` and `DELETE /api/pipelines/batch` from Task 1
- Consumes: `DELETE /api/automations/{id}` and `DELETE /api/automations/batch` from Task 1

- [ ] **Step 1: Add delete methods to api.service.ts**

```typescript
// Add to frontend/src/app/api.service.ts inside the class, after processPipelines():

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
```

- [ ] **Step 2: Add multi-select + delete to pipelines.ts**

Replace the existing `PipelinesComponent` class body with:

```typescript
// frontend/src/app/pipelines/pipelines.ts — full file:
import { Component, signal, computed } from '@angular/core';
import { CommonModule, DatePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../api.service';

interface Pipeline {
  id: string;
  session_id: string;
  main_task: string;
  main_intent: string;
  confidence: number;
  status: string;
  created_at: string;
  raw_event_count: number;
  subtasks?: any[];
}

@Component({
  selector: 'app-pipelines',
  standalone: true,
  imports: [CommonModule, DatePipe, FormsModule],
  templateUrl: './pipelines.html',
  styleUrls: ['./pipelines.css']
})
export class PipelinesComponent {
  pipelines = signal<Pipeline[]>([]);
  loading = signal(true);
  processing = signal(false);
  selected = signal<Pipeline | null>(null);
  subtasks = signal<any[]>([]);
  subtasksLoading = signal(false);
  noteText = signal('');
  statusFilter = signal('all');

  // Multi-select state
  selectedIds = signal<Set<string>>(new Set());
  confirmingDelete = signal<'single' | 'batch' | null>(null);
  deletingId = signal<string | null>(null);
  deleteError = signal('');

  allSelected = computed(() =>
    this.filtered().length > 0 &&
    this.filtered().every(p => this.selectedIds().has(p.id))
  );

  constructor(private api: ApiService) { this.load(); }

  load(): void {
    this.loading.set(true);
    this.selectedIds.set(new Set());
    this.api.getPipelines().subscribe({
      next: r => this.pipelines.set(r.pipelines ?? []),
      error: () => this.pipelines.set([]),
      complete: () => this.loading.set(false),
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
    this.noteText.set('');
    this.subtasksLoading.set(true);
    this.api.getPipelineSubtasks(p.id).subscribe({
      next: r => this.subtasks.set(r.subtasks ?? []),
      error: () => this.subtasks.set([]),
      complete: () => this.subtasksLoading.set(false),
    });
  }

  clearSelection(): void { this.selected.set(null); this.subtasks.set([]); }

  saveNote(): void {
    console.log('Note saved for agents:', this.noteText());
    this.noteText.set('');
  }

  buildAutomation(pipelineId: string): void {
    this.api.createAutomation(pipelineId).subscribe({
      next: r => alert(`Automation created: ${r.plan_id}`),
      error: e => alert(`Error: ${e.message}`),
    });
  }

  filtered(): Pipeline[] {
    const f = this.statusFilter();
    return f === 'all' ? this.pipelines() : this.pipelines().filter(p => p.status === f);
  }

  // ── Multi-select ──────────────────────────────────────────────────────────
  toggleSelect(id: string): void {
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
}
```

- [ ] **Step 3: Update pipelines.html to add checkboxes, delete button, and confirm dialog**

Add to `frontend/src/app/pipelines/pipelines.html` — the key additions are:
1. Checkbox column header with "select all"
2. Per-row checkbox
3. Batch delete button (shown when selections > 0)
4. Per-row delete button
5. Confirm modal overlay

Find the pipeline list table/row section and add these changes. The exact HTML depends on existing layout — add these elements to the existing structure:

```html
<!-- Add ABOVE the pipeline list — batch action bar -->
<div *ngIf="selectedCount() > 0" class="batch-bar">
  <span>{{ selectedCount() }} selected</span>
  <button class="btn-danger-sm" (click)="askDeleteBatch()">
    🗑 Delete selected
  </button>
  <button class="btn-ghost-sm" (click)="selectedIds.set(new Set())">Clear</button>
</div>

<!-- In the pipeline list header — add checkbox th -->
<th>
  <input type="checkbox" [checked]="allSelected()" (change)="toggleSelectAll()" />
</th>

<!-- In each pipeline row — add checkbox td and delete button -->
<td (click)="$event.stopPropagation()">
  <input type="checkbox" [checked]="isSelected(p.id)" (change)="toggleSelect(p.id)" />
</td>
<td>
  <button class="btn-icon-danger" (click)="askDeleteSingle(p.id, $event)" title="Delete pipeline">🗑</button>
</td>

<!-- Confirm dialog overlay — add at bottom of template -->
<div class="modal-overlay" *ngIf="confirmingDelete()">
  <div class="modal-box">
    <h3>Confirm Delete</h3>
    <p *ngIf="confirmingDelete() === 'single'">
      Delete this pipeline? This cannot be undone.
    </p>
    <p *ngIf="confirmingDelete() === 'batch'">
      Delete {{ selectedCount() }} pipeline(s)? This cannot be undone.
    </p>
    <p class="error-text" *ngIf="deleteError()">{{ deleteError() }}</p>
    <div class="modal-actions">
      <button class="btn-ghost" (click)="cancelDelete()">Cancel</button>
      <button class="btn-danger" (click)="confirmDelete()">Delete</button>
    </div>
  </div>
</div>
```

- [ ] **Step 4: Add multi-select + delete to automations.ts**

Add the following to `AutomationsComponent` in `frontend/src/app/automations/automations.ts`:

```typescript
// Add to the class body after existing signals:

// Multi-select + delete state
selectedIds = signal<Set<string>>(new Set());
confirmingDelete = signal<'single' | 'batch' | null>(null);
deletingId = signal<string | null>(null);
deleteError = signal('');

allSelected = computed(() =>
  this.plans().length > 0 && this.plans().every(p => this.selectedIds().has(p.id))
);

toggleSelect(id: string): void {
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
```

- [ ] **Step 5: Update automations.html with same pattern as pipelines.html**

Add batch-bar, checkboxes, per-row delete, and confirm modal using the same structure as Step 3.

- [ ] **Step 6: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add frontend/src/app/api.service.ts \
        frontend/src/app/pipelines/pipelines.ts \
        frontend/src/app/pipelines/pipelines.html \
        frontend/src/app/automations/automations.ts \
        frontend/src/app/automations/automations.html
git commit -m "feat: add multi-select delete with confirm dialog for pipelines and automations"
```

---

## Task 3: Backend — Store Pipeline Ingestion Trace + Name Fields

**Files:**
- Modify: `backend/app/db/pipeline_store.py`
- Modify: `backend/app/db/automation_store.py`
- Modify: `backend/app/processing/pipeline_ingestion.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_pipeline_ingestion.py`

**Interfaces:**
- Produces: `PATCH /api/pipelines/{id}` body `{"name": "..."}` → `{"status": "updated"}`
- Produces: `PATCH /api/automations/{id}` body `{"name": "..."}` → `{"status": "updated"}`
- Produces in pipeline_store: `rename_pipeline(pipeline_id: str, name: str) -> None`
- Produces in automation_store: `rename_automation_plan(plan_id: str, name: str) -> None`
- Produces: `GET /api/pipelines/ingestion_trace/{run_id}` → `{"trace": [...]}`
- Produces in pipeline_store: `save_ingestion_trace(pipeline_id, trace_json) -> None`, `get_ingestion_trace(pipeline_id) -> str|None`

- [ ] **Step 1: Add ingestion_trace table migration and rename helpers**

```python
# In backend/app/db/pipeline_store.py — add to init_pipeline_tables():

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_ingestion_traces (
            pipeline_id TEXT PRIMARY KEY,
            trace_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(pipeline_id) REFERENCES pipelines(id)
        )
    """)

    # Add name column if it doesn't exist (safe migration)
    try:
        cursor.execute("ALTER TABLE pipelines ADD COLUMN name TEXT")
    except Exception:
        pass  # column already exists

    conn.commit()
    conn.close()
```

```python
# Add to end of backend/app/db/pipeline_store.py:

def save_ingestion_trace(pipeline_id: str, trace_json: str) -> None:
    """Persist the AI annotation trace for a pipeline."""
    from datetime import datetime
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR REPLACE INTO pipeline_ingestion_traces (pipeline_id, trace_json, created_at)
        VALUES (?, ?, ?)
    """, (pipeline_id, trace_json, datetime.now().isoformat()))
    conn.commit()
    conn.close()


def get_ingestion_trace(pipeline_id: str) -> Optional[str]:
    """Return the raw trace JSON string for a pipeline's ingestion run, or None."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT trace_json FROM pipeline_ingestion_traces WHERE pipeline_id = ?",
        (pipeline_id,)
    )
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else None


def rename_pipeline(pipeline_id: str, name: str) -> None:
    """Set a human-readable name for a pipeline."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE pipelines SET name = ? WHERE id = ?", (name.strip(), pipeline_id))
    conn.commit()
    conn.close()
```

- [ ] **Step 2: Add rename for automations**

```python
# Add to end of backend/app/db/automation_store.py:

def rename_automation_plan(plan_id: str, name: str) -> None:
    """Set a human-readable name for an automation plan."""
    # Add name column if not present (safe migration)
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("ALTER TABLE automation_plans ADD COLUMN name TEXT")
        conn.commit()
    except Exception:
        pass
    cursor.execute("UPDATE automation_plans SET name = ? WHERE id = ?", (name.strip(), plan_id))
    conn.commit()
    conn.close()


def get_automation_name(plan_id: str) -> Optional[str]:
    """Return the human-readable name for an automation plan, or None."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT name FROM automation_plans WHERE id = ?", (plan_id,))
        row = cursor.fetchone()
        conn.close()
        return row[0] if row else None
    except Exception:
        conn.close()
        return None
```

- [ ] **Step 3: Capture ingestion trace in pipeline_ingestion.py**

Find where `pipeline_annotator` is called in `pipeline_ingestion.py` and add trace capture. Read the file first, then wrap the annotation call:

```python
# In backend/app/processing/pipeline_ingestion.py
# After importing pipeline_annotator, also import save_ingestion_trace:
from app.db.pipeline_store import save_pipeline, save_ingestion_trace

# After the annotation call that produces a pipeline, add:
# (The exact location depends on how pipeline_annotator works — wrap the call)
# If pipeline_annotator returns a trace, save it. If not, we create a minimal one.
try:
    if hasattr(annotated_pipeline, '_annotation_trace'):
        save_ingestion_trace(annotated_pipeline.id, json.dumps(annotated_pipeline._annotation_trace))
    else:
        # Record that ingestion happened with basic metadata
        trace = [{"stage": "annotation", "main_task": annotated_pipeline.main_task,
                  "confidence": annotated_pipeline.confidence}]
        save_ingestion_trace(annotated_pipeline.id, json.dumps(trace))
except Exception:
    pass  # trace saving is best-effort, never block ingestion
```

- [ ] **Step 4: Add PATCH + trace routes to main.py**

```python
# Add these imports at top of main.py:
from app.db.pipeline_store import (list_pipelines, get_pipeline_by_id,
    delete_pipeline, rename_pipeline, get_ingestion_trace)
from app.db.automation_store import (
    list_automation_plans, get_automation_plan,
    list_agent_runs, get_agent_run_trace, get_all_bot_tool_names,
    get_agent_run, get_runs_for_plan, delete_automation_plan,
    rename_automation_plan,
)
```

```python
# Add after DELETE /api/pipelines/batch:

@app.patch("/api/pipelines/{pipeline_id}")
def patch_pipeline(pipeline_id: str, payload: dict):
    """Update pipeline name."""
    pipeline = get_pipeline_by_id(pipeline_id)
    if not pipeline:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    name = payload.get("name", "").strip()
    if name:
        rename_pipeline(pipeline_id, name)
    return {"status": "updated", "id": pipeline_id}


@app.get("/api/pipelines/{pipeline_id}/ingestion_trace")
def get_pipeline_ingestion_trace(pipeline_id: str):
    """Return the AI annotation trace for a pipeline's ingestion run."""
    trace_json = get_ingestion_trace(pipeline_id)
    if trace_json is None:
        return {"trace": [], "message": "No trace available for this pipeline"}
    return {"trace": json.loads(trace_json)}
```

```python
# Add after DELETE /api/automations/batch:

@app.patch("/api/automations/{plan_id}")
def patch_automation(plan_id: str, payload: dict):
    """Update automation plan name."""
    plan = get_automation_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Automation plan not found")
    name = payload.get("name", "").strip()
    if name:
        rename_automation_plan(plan_id, name)
    return {"status": "updated", "id": plan_id}
```

- [ ] **Step 5: Run existing tests to verify no regressions**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) python -m pytest tests/ -v --tb=short
```
Expected: all passing tests still pass

- [ ] **Step 6: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add backend/app/db/pipeline_store.py backend/app/db/automation_store.py \
        backend/app/processing/pipeline_ingestion.py backend/app/main.py
git commit -m "feat: add pipeline ingestion trace storage, name fields, and PATCH rename endpoints"
```

---

## Task 4: Frontend — Rename UI for Pipelines, Automations, and Bots

**Files:**
- Modify: `frontend/src/app/api.service.ts`
- Modify: `frontend/src/app/pipelines/pipelines.ts`
- Modify: `frontend/src/app/pipelines/pipelines.html`
- Modify: `frontend/src/app/automations/automations.ts`
- Modify: `frontend/src/app/automations/automations.html`

**Interfaces:**
- Consumes: `PATCH /api/pipelines/{id}` from Task 3
- Consumes: `PATCH /api/automations/{id}` from Task 3

- [ ] **Step 1: Add PATCH methods to api.service.ts**

```typescript
// Add to api.service.ts inside the class:

renamePipeline(id: string, name: string): Observable<any> {
  return this.http.patch(`${this.baseUrl}/pipelines/${id}`, { name });
}

renameAutomation(id: string, name: string): Observable<any> {
  return this.http.patch(`${this.baseUrl}/automations/${id}`, { name });
}

getPipelineIngestionTrace(id: string): Observable<any> {
  return this.http.get(`${this.baseUrl}/pipelines/${id}/ingestion_trace`);
}
```

- [ ] **Step 2: Add inline rename to pipelines.ts**

Add to `PipelinesComponent`:

```typescript
// Add to PipelinesComponent class body:
editingNameId = signal<string | null>(null);
editingNameValue = '';

startEditName(p: any, event: Event): void {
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
```

- [ ] **Step 3: Add inline rename UI to pipelines.html**

In each pipeline row, replace the static name display with:

```html
<!-- Replace static name display in pipeline row: -->
<span *ngIf="editingNameId() !== p.id" class="pipeline-name">
  {{ p.name || p.main_task }}
  <button class="btn-icon" (click)="startEditName(p, $event)" title="Rename">✏️</button>
</span>
<span *ngIf="editingNameId() === p.id" class="name-edit" (click)="$event.stopPropagation()">
  <input [(ngModel)]="editingNameValue"
         (keyup.enter)="saveEditName(p.id)"
         (keyup.escape)="cancelEditName()"
         (blur)="saveEditName(p.id)"
         autofocus />
</span>
```

- [ ] **Step 4: Same rename pattern for automations.ts and automations.html**

Apply the same `editingNameId`, `startEditName`, `saveEditName`, `cancelEditName` pattern to `AutomationsComponent`, using `this.api.renameAutomation()`.

- [ ] **Step 5: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add frontend/src/app/api.service.ts \
        frontend/src/app/pipelines/pipelines.ts \
        frontend/src/app/pipelines/pipelines.html \
        frontend/src/app/automations/automations.ts \
        frontend/src/app/automations/automations.html
git commit -m "feat: add inline rename for pipelines and automations"
```

---

## Task 5: Backend — Surface Pipeline Ingestion Traces via Agent Run Mechanism

**Files:**
- Modify: `backend/app/processing/pipeline_ingestion.py`
- Modify: `backend/app/ai/pipeline_annotator.py`
- Modify: `backend/app/db/automation_store.py`
- Modify: `backend/app/main.py`

**Goal:** Make pipeline creation (annotation + segmentation decisions) emit `agent_run` records with full reasoning traces, so the AI Monitor can show the "why" behind every pipeline — just like it shows automation agent runs.

**Interfaces:**
- Produces: pipeline ingestion now creates `agent_run` entries with `agent_name = "pipeline_annotator"` and `plan_id = None`
- Produces: `GET /api/pipelines/{id}/agent_runs` → `{"runs": [...]}`  — all agent_run records associated with pipeline ingestion

- [ ] **Step 1: Read pipeline_annotator.py to understand current structure**

```bash
cat /home/jaasiel/Documents/Agents/pcos/backend/app/ai/pipeline_annotator.py
```

- [ ] **Step 2: Add pipeline_id to agent_runs table**

```python
# In backend/app/db/automation_store.py — add to init_automation_tables():

    # Add pipeline_id column to agent_runs for ingestion tracing
    try:
        cursor.execute("ALTER TABLE agent_runs ADD COLUMN pipeline_id TEXT")
        conn.commit()
    except Exception:
        pass  # already exists
```

```python
# Modify start_agent_run in automation_store.py to accept optional pipeline_id:

def start_agent_run(
    run_id: str,
    agent_name: str,
    plan_id: Optional[str],
    input_summary: str,
    pipeline_id: Optional[str] = None,
) -> None:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO agent_runs (id, agent_name, plan_id, pipeline_id, started_at, status, input_summary)
        VALUES (?, ?, ?, ?, ?, 'running', ?)
    """, (run_id, agent_name, plan_id, pipeline_id, datetime.now().isoformat(), input_summary[:500]))
    conn.commit()
    conn.close()
```

```python
# Add to automation_store.py:

def get_runs_for_pipeline(pipeline_id: str) -> list[dict]:
    """Return all agent runs associated with a pipeline (ingestion traces)."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT id, agent_name, plan_id, started_at, finished_at, status,
                   llm_call_count, input_summary, output_summary, reasoning_trace
            FROM agent_runs WHERE pipeline_id = ?
            ORDER BY started_at ASC
        """, (pipeline_id,))
        rows = cursor.fetchall()
        conn.close()
        return [
            {"id": r[0], "agent_name": r[1], "plan_id": r[2],
             "started_at": r[3], "finished_at": r[4], "status": r[5],
             "llm_call_count": r[6], "input_summary": r[7],
             "output_summary": r[8], "reasoning_trace": r[9]}
            for r in rows
        ]
    except Exception:
        conn.close()
        return []
```

- [ ] **Step 3: Log ingestion as agent_run in pipeline_ingestion.py**

In `pipeline_ingestion.py`, after a pipeline is successfully annotated and saved, add:

```python
# After saving a successfully annotated pipeline, log it as an agent run:
import uuid as _uuid
from app.db.automation_store import start_agent_run, finish_agent_run

_run_id = str(_uuid.uuid4())
start_agent_run(
    run_id=_run_id,
    agent_name="pipeline_annotator",
    plan_id=None,
    input_summary=f"session_id={session_id}, events={len(events)}",
    pipeline_id=annotated_pipeline.id,
)
finish_agent_run(
    run_id=_run_id,
    status="completed",
    output_summary=f"main_task={annotated_pipeline.main_task}, confidence={annotated_pipeline.confidence:.2f}",
    reasoning_trace=json.dumps([
        {"stage": "annotation", "main_task": annotated_pipeline.main_task,
         "main_intent": annotated_pipeline.main_intent,
         "confidence": annotated_pipeline.confidence,
         "subtask_count": len(annotated_pipeline.subtasks)}
    ]),
    llm_call_count=1,
)
```

- [ ] **Step 4: Add pipeline agent runs endpoint to main.py**

```python
# Add to imports:
from app.db.automation_store import (
    ..., get_runs_for_pipeline,
)

# Add route after GET /api/pipelines/{pipeline_id}/ingestion_trace:

@app.get("/api/pipelines/{pipeline_id}/agent_runs")
def get_pipeline_agent_runs(pipeline_id: str):
    """Return all agent runs linked to this pipeline's ingestion."""
    from app.db.automation_store import get_runs_for_pipeline
    runs = get_runs_for_pipeline(pipeline_id)
    result = []
    for r in runs:
        trace_raw = r.get("reasoning_trace")
        result.append({
            **{k: v for k, v in r.items() if k != "reasoning_trace"},
            "trace": json.loads(trace_raw) if trace_raw else [],
        })
    return {"runs": result}
```

- [ ] **Step 5: Run tests**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) python -m pytest tests/ -v --tb=short
```
Expected: all pass

- [ ] **Step 6: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add backend/app/db/automation_store.py backend/app/processing/pipeline_ingestion.py backend/app/main.py
git commit -m "feat: log pipeline ingestion as agent_run with trace, add pipeline agent_runs endpoint"
```

---

## Task 6: Frontend — AI Monitor Shows Pipeline Creation + Automation Traces Together

**Files:**
- Modify: `frontend/src/app/api.service.ts`
- Modify: `frontend/src/app/agents/agents.ts`
- Modify: `frontend/src/app/agents/agents.html`

**Goal:** The Agents tab (AI Monitor) gets a new section that shows pipeline ingestion traces alongside automation agent runs. When viewing a pipeline, the user can see the annotation agent's reasoning. When viewing automations, they can still see the existing reader/planner/builder traces. The live SSE stream continues to work as-is.

**Interfaces:**
- Consumes: `GET /api/pipelines/{id}/agent_runs` from Task 5
- Consumes: `GET /api/pipelines` (already exists)
- Consumes: `GET /api/automations/{id}/runs` (already exists)

- [ ] **Step 1: Add getPipelineAgentRuns to api.service.ts**

```typescript
// Add to api.service.ts:
getPipelineAgentRuns(pipelineId: string): Observable<any> {
  return this.http.get(`${this.baseUrl}/pipelines/${pipelineId}/agent_runs`);
}

getPipelineIngestionTrace(id: string): Observable<any> {
  return this.http.get(`${this.baseUrl}/pipelines/${id}/ingestion_trace`);
}
```

- [ ] **Step 2: Add "Pipeline Creation" history tab to agents.ts**

Add to `AgentsComponent`:

```typescript
// Add to AgentsComponent class body:
pipelineRuns = signal<any[]>([]);
selectedPipelineForTrace = signal<any | null>(null);
pipelineTraceRuns = signal<any[]>([]);
pipelineTraceLoading = signal(false);

// Add a third history tab value: 'runs' | 'plans' | 'pipelines'
// Change historyTab type:
historyTab = signal<'runs' | 'plans' | 'pipelines'>('runs');

// Add these methods:
loadPipelineRuns(): void {
  this.pipelineRuns.set(this.pipelines().filter(p =>
    ['ready', 'inferred', 'segmented'].includes(p.status)
  ));
}

selectPipelineForTrace(pipeline: any): void {
  if (this.selectedPipelineForTrace()?.id === pipeline.id) {
    this.selectedPipelineForTrace.set(null);
    this.pipelineTraceRuns.set([]);
    return;
  }
  this.selectedPipelineForTrace.set(pipeline);
  this.pipelineTraceLoading.set(true);
  this.api.getPipelineAgentRuns(pipeline.id).subscribe({
    next: r => this.pipelineTraceRuns.set(r.runs ?? []),
    error: () => this.pipelineTraceRuns.set([]),
    complete: () => this.pipelineTraceLoading.set(false),
  });
}

replayPipelineTrace(pipeline: any): void {
  this.api.getPipelineAgentRuns(pipeline.id).subscribe({
    next: r => {
      const runs = r.runs ?? [];
      this.messages.set([]);
      this.pushMessage({
        type: 'system',
        text: `Pipeline creation trace: ${pipeline.main_task || pipeline.id.slice(0,8)}`,
        timestamp: new Date(),
      });
      for (const run of runs) {
        this.pushMessage({
          type: 'agent_start',
          agent: run.agent_name,
          text: `${run.agent_name} (pipeline ingestion)`,
          timestamp: new Date(run.started_at),
        });
        for (const step of (run.trace ?? [])) {
          if (step.thought) this.pushMessage({
            type: 'thought', agent: run.agent_name,
            iteration: step.iteration ?? 0, text: step.thought,
            timestamp: new Date(run.started_at),
          });
          if (step.action) this.pushMessage({
            type: 'action', agent: run.agent_name,
            iteration: step.iteration ?? 0, action: step.action,
            timestamp: new Date(run.started_at),
          });
          // For flat annotation traces (no iteration):
          if (!step.thought && !step.action && step.stage) this.pushMessage({
            type: 'thought', agent: run.agent_name,
            iteration: 0, text: JSON.stringify(step),
            timestamp: new Date(run.started_at),
          });
        }
        this.pushMessage({
          type: 'done', agent: run.agent_name,
          text: `${run.agent_name} ${run.status}`,
          meta: `${run.llm_call_count} LLM calls`,
          timestamp: run.finished_at ? new Date(run.finished_at) : new Date(),
        });
      }
    },
  });
}
```

- [ ] **Step 3: Update ngOnInit to load pipelines for trace tab**

```typescript
ngOnInit(): void {
  this.loadHistory();
  this.loadPipelines();
}

// After loadPipelines() sets pipelines, also call:
loadPipelines(): void {
  this.api.getPipelines().subscribe({
    next: r => {
      this.pipelines.set(
        (r.pipelines ?? []).filter((p: any) =>
          ['ready', 'inferred', 'segmented'].includes(p.status)
        )
      );
      this.loadPipelineRuns();
    },
  });
}
```

- [ ] **Step 4: Update agents.html to add Pipelines tab in history panel**

Add a third tab button in the history panel tab bar:

```html
<!-- In the tab bar alongside existing "Runs" and "Plans" tabs: -->
<button [class.active]="historyTab() === 'pipelines'"
        (click)="historyTab.set('pipelines')">
  Pipeline Creation
</button>

<!-- Add pipeline creation tab content: -->
<div *ngIf="historyTab() === 'pipelines'" class="pipeline-trace-list">
  <div *ngFor="let p of pipelineRuns()"
       class="pipeline-trace-row"
       [class.active]="selectedPipelineForTrace()?.id === p.id"
       (click)="selectPipelineForTrace(p)">
    <span class="pipeline-name">{{ p.name || p.main_task || p.id.slice(0,8) }}</span>
    <span class="pipeline-meta">{{ p.status }} · {{ p.raw_event_count }} events</span>
    <button class="btn-replay" (click)="replayPipelineTrace(p); $event.stopPropagation()">
      ▶ Replay
    </button>
  </div>

  <div *ngIf="selectedPipelineForTrace() && pipelineTraceLoading()" class="loading">
    Loading trace…
  </div>

  <div *ngIf="selectedPipelineForTrace() && !pipelineTraceLoading()">
    <div *ngFor="let run of pipelineTraceRuns()" class="run-detail">
      <div class="run-header">
        <span [style.color]="agentColor(run.agent_name)">
          {{ agentIcon(run.agent_name) }} {{ run.agent_name }}
        </span>
        <span class="run-status">{{ run.status }} · {{ run.llm_call_count }} LLM calls</span>
      </div>
      <div *ngFor="let step of run.trace" class="trace-step">
        <div *ngIf="step.thought" class="thought-bubble">
          <span class="thought-label">💭</span> {{ step.thought }}
        </div>
        <div *ngIf="step.action" class="action-bubble">
          <span class="action-label">⚡</span>
          <pre>{{ step.action | json }}</pre>
        </div>
      </div>
    </div>
    <div *ngIf="pipelineTraceRuns().length === 0" class="empty-trace">
      No trace available — pipeline was created before trace logging was added.
    </div>
  </div>
</div>
```

- [ ] **Step 5: Commit**

```bash
cd /home/jaasiel/Documents/Agents/pcos
git add frontend/src/app/api.service.ts \
        frontend/src/app/agents/agents.ts \
        frontend/src/app/agents/agents.html
git commit -m "feat: add pipeline creation trace tab to AI Monitor with replay support"
```

---

## Task 7: Build and Package

**Files:**
- No code changes — build + deploy

- [ ] **Step 1: Build Angular frontend**

```bash
cd /home/jaasiel/Documents/Agents/pcos
bash -c 'export NVM_DIR="$HOME/.nvm" && source "$NVM_DIR/nvm.sh" && npm run build 2>&1'
```
Expected: `Application bundle generation complete`

- [ ] **Step 2: Build AppImage**

```bash
cd /home/jaasiel/Documents/Agents/pcos
bash -c 'export NVM_DIR="$HOME/.nvm" && source "$NVM_DIR/nvm.sh" && node_modules/.bin/electron-builder --linux AppImage 2>&1'
```
Expected: `dist-electron/PCOS-0.1.0.AppImage` created

- [ ] **Step 3: Copy to Applications**

```bash
NEW_HASH=$(md5sum /home/jaasiel/Documents/Agents/pcos/dist-electron/PCOS-0.1.0.AppImage | cut -c1-32)
cp /home/jaasiel/Documents/Agents/pcos/dist-electron/PCOS-0.1.0.AppImage \
   "/home/jaasiel/Applications/PCOS-0.1.0_${NEW_HASH}.AppImage"
echo "New AppImage: PCOS-0.1.0_${NEW_HASH}.AppImage"
```

- [ ] **Step 4: Verify backend runs cleanly**

```bash
cd /home/jaasiel/Documents/Agents/pcos/backend
PYTHONPATH=$(pwd) python -m pytest tests/ -v --tb=short 2>&1 | tail -20
```
Expected: all tests pass

---

## Suggested Improvements (for future work)

1. **Pipeline annotation trace is shallow today** — `pipeline_annotator.py` uses the LLM but doesn't go through `BaseAgent`, so it has no structured thought/action trace. Refactoring it to use `BaseAgent` would give you a full reasoning trace for pipeline creation, not just metadata.

2. **Automation SSE stream in monitoring tab** — the monitoring tab is currently stats-only. Adding a "live view" that auto-subscribes when an automation is running would let you monitor progress without navigating to the Agents tab.

3. **Bot script viewer** — there's no way to view/edit the Python script for a built bot in the UI. A simple code viewer in the Automations detail panel would complete the loop.

4. **Pipeline confidence threshold** — pipelines with confidence < 0.5 get processed but often produce poor automations. A configurable threshold in settings that warns or blocks low-confidence pipelines from being automated would reduce wasted LLM calls.

5. **Automation status polling** — automations created via the non-streaming endpoint have no live feedback. Adding a polling mechanism to the Automations tab for in-progress plans would improve UX.

6. **Name auto-suggestion from LLM** — the PATCH rename endpoint exists but users have to type names manually. A "suggest name" button that hits the LLM with the pipeline's main_task and returns 3 name options would be a nice touch.
