import { Component, signal, computed } from '@angular/core';
import { CommonModule, DatePipe } from '@angular/common';
import { ApiService } from '../api.service';

@Component({
  selector: 'app-monitoring',
  standalone: true,
  imports: [CommonModule, DatePipe],
  templateUrl: './monitoring.html',
  styleUrls: ['./monitoring.css']
})
export class MonitoringComponent {
  runs = signal<any[]>([]);
  pipelines = signal<any[]>([]);
  plans = signal<any[]>([]);
  loading = signal(true);
  auditLogs = signal<any[]>([]);

  totalRuns = computed(() => this.runs().length);
  completedRuns = computed(() => this.runs().filter(r => r.status === 'completed').length);
  failedRuns = computed(() => this.runs().filter(r => r.status === 'failed').length);
  successRate = computed(() => {
    const t = this.totalRuns();
    if (!t) return '—';
    return `${((this.completedRuns() / t) * 100).toFixed(0)}%`;
  });
  totalLlmCalls = computed(() => this.runs().reduce((acc, r) => acc + (r.llm_call_count ?? 0), 0));

  constructor(private api: ApiService) { this.load(); }

  load(): void {
    this.loading.set(true);
    this.api.getAgentRuns(200).subscribe({ next: r => this.runs.set(r.runs ?? []) });
    this.api.getPipelines(100).subscribe({ next: r => this.pipelines.set(r.pipelines ?? []) });
    this.api.getAutomations().subscribe({ next: r => this.plans.set(r.plans ?? []) });
    this.api.getAuditLogs().subscribe({
      next: r => { this.auditLogs.set(r.logs ?? []); this.loading.set(false); },
      error: () => this.loading.set(false),
    });
  }

  pipelinesByStatus = computed(() => {
    const counts: Record<string, number> = {};
    for (const p of this.pipelines()) counts[p.status] = (counts[p.status] ?? 0) + 1;
    return counts;
  });

  recentFailures = computed(() =>
    this.runs().filter(r => r.status === 'failed').slice(0, 10)
  );

  agentBreakdown = computed(() => {
    const counts: Record<string, { total: number; failed: number }> = {};
    for (const r of this.runs()) {
      if (!counts[r.agent_name]) counts[r.agent_name] = { total: 0, failed: 0 };
      counts[r.agent_name].total++;
      if (r.status === 'failed') counts[r.agent_name].failed++;
    }
    return Object.entries(counts).map(([name, v]) => ({ name, ...v }));
  });
}
