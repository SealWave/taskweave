
## Task 6: Agent Status Tab (Reasoning Traces)

**Files:**
- Create: `frontend/src/app/agents/agents.ts`
- Create: `frontend/src/app/agents/agents.html`
- Create: `frontend/src/app/agents/agents.css`

**Interfaces:**
- Consumes: `ApiService.getAgentRuns()`, `ApiService.getAgentTrace(runId)`
- Produces: Agent runs list with expandable reasoning trace view

- [ ] **Step 1: Create Agents Component**

Create `frontend/src/app/agents/agents.ts`:
```typescript
import { Component, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ApiService } from '../api.service';

interface AgentRun {
  id: string;
  agent_name: string;
  plan_id: string | null;
  started_at: string;
  finished_at: string | null;
  status: string;
  llm_call_count: number;
}

@Component({
  selector: 'app-agents',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './agents.html',
  styleUrls: ['./agents.css']
})
export class AgentsComponent {
  agentRuns = signal<AgentRun[]>([]);
  loading = true;
  expandedRun = signal<string | null>(null);

  constructor(private api: ApiService) {
    this.loadAgentRuns();
  }

  loadAgentRuns(): void {
    this.loading = true;
    this.api.getAgentRuns().subscribe({
      next: res => this.agentRuns.set(res.runs || []),
      error: () => this.agentRuns.set([]),
      complete: () => this.loading = false
    });
  }

  toggleTrace(runId: string): void {
    if (this.expandedRun() === runId) {
      this.expandedRun.set(null);
    } else {
      this.expandedRun.set(runId);
      this.loadAgentTrace(runId);
    }
  }

  loadAgentTrace(runId: string): void {
    this.api.getAgentTrace(runId).subscribe({
      next: res => console.log('Agent trace', res.trace)
    });
  }
}
```

- [ ] **Step 2: Create Agents Template**

Create `frontend/src/app/agents/agents.html`:
```html
<div class="agents-view">
  <h2 class="section-title">Agent Status</h2>
  <p class="text-secondary">AI agents reasoning traces and execution logs</p>

  <div class="agent-runs" *ngIf="agentRuns().length > 0; else noRuns">
    <div *ngFor="let run of agentRuns()" class="agent-run">
      <div class="run-header" (click)="toggleTrace(run.id)">
        <div class="run-info">
          <span class="agent-name">{{ run.agent_name }}</span>
          <span class="run-status"
                [class.status-completed]="run.status === 'completed'"
                [class.status-failed]="run.status === 'failed'">
            {{ run.status }}
          </span>
          <span class="run-llm-calls">{{ run.llm_call_count }} LLM calls</span>
        </div>
        <span class="run-time">{{ run.started_at | date:'short' }}</span>
      </div>
      <div class="run-details" *ngIf="expandedRun() === run.id">
        <h4>Reasoning Trace</h4>
        <div class="trace-content">
          <p class="text-secondary">Loading trace...</p>
        </div>
      </div>
    </div>
  </div>

  <ng-template #noRuns>
    <div class="empty-state">
      <p>No agent runs yet. Create an automation to trigger agent activity.</p>
    </div>
  </ng-template>
</div>
```

- [ ] **Step 3: Create Agents Styles**

Create `frontend/src/app/agents/agents.css`:
```css
.agents-view .section-title {
  font-size: 24px;
  font-weight: 700;
  margin-bottom: 8px;
}

.agent-runs {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.agent-run {
  background: #1f2937;
  border-radius: 8px;
  overflow: hidden;
}

.run-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 16px;
  cursor: pointer;
  transition: background 0.2s;
}

.run-header:hover {
  background: #2d3748;
}

.run-info {
  display: flex;
  gap: 12px;
  align-items: center;
}

.agent-name {
  font-weight: 600;
  color: #e5e7eb;
}

.run-status {
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 4px;
}

.status-completed { background: #10b981; color: white; }
.status-failed { background: #ef4444; color: white; }

.run-llm-calls {
  font-size: 12px;
  color: #6b7280;
}

.run-time {
  font-size: 12px;
  color: #9ca3af;
}

.run-details {
  padding: 0 16px 16px;
  border-top: 1px solid #374151;
}

.run-details h4 {
  margin-bottom: 8px;
  color: #e5e7eb;
}

.trace-content {
  padding: 12px;
  background: #111827;
  border-radius: 6px;
  font-family: 'Consolas', 'Monaco', monospace;
  font-size: 13px;
  max-height: 300px;
  overflow-y: auto;
}
```

- [ ] **Step 4: Commit**

```bash
git add src/app/agents/
git commit -m "feat: agents tab with reasoning trace viewer"
```

---

## Task 7: Monitoring Tab + Settings Tab

**Files:**
- Create: `frontend/src/app/monitoring/monitoring.ts`
- Create: `frontend/src/app/monitoring/monitoring.html`
- Create: `frontend/src/app/monitoring/monitoring.css`
- Create: `frontend/src/app/settings/settings.ts`
- Create: `frontend/src/app/settings/settings.html`
- Create: `frontend/src/app/settings/settings.css`

**Future-only stubs (not implemented in this task):**
- Replay Viewer, Execution Debugger, Visual DAG Editor, Agent Memory, Tool Registry, Pipeline Version History, Bot Versioning, Failure Analytics

---

## Task 8: Wire Everything + Build + Verify

**Files:**
- Modify: `frontend/src/main.ts`
- Modify: `frontend/src/index.html`
- Modify: `frontend/tailwind.config.js`

- [ ] **Verify build compiles**
```bash
cd frontend && npm run build
```
Expected: BUILD SUCCESS

- [ ] **Commit final wiring**
```bash
git add . && git commit -m "feat: complete Angular PCOS desktop frontend"
```
