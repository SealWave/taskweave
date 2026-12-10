import { Component, OnInit, OnDestroy, signal } from '@angular/core';
import { RouterOutlet, RouterLink, RouterLinkActive } from '@angular/router';
import { CommonModule } from '@angular/common';
import { ApiService } from '../api.service';

interface Tab {
  path: string;
  label: string;
  icon: string;
}

@Component({
  selector: 'app-layout',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive, CommonModule],
  templateUrl: './layout.html',
  styleUrls: ['./layout.css']
})
export class AppLayoutComponent implements OnInit, OnDestroy {
  refreshing = signal(false);
  backendStatus = signal<'online' | 'offline' | 'checking'>('checking');
  lmStatus = signal<'online' | 'offline' | 'checking'>('checking');
  aiProviderName = signal('AI provider');
  aiModelName = signal('');
  stoppingAll = signal(false);
  stopNotice = signal('');
  private statusInterval: ReturnType<typeof setInterval> | null = null;

  tabs: Tab[] = [
    { path: 'captures',    label: 'Captures',     icon: '📹' },
    { path: 'pipelines',   label: 'Pipelines',    icon: '⟁' },
    { path: 'agent-builder', label: 'Agents & Bots', icon: '✦' },
    { path: 'agents',      label: 'AI Monitor',   icon: '◈' },
    { path: 'workflows',   label: 'Workflows',    icon: '⤴' },
    { path: 'monitoring',  label: 'Monitoring',   icon: '◎' },
    { path: 'settings',    label: 'Settings',     icon: '⚒' },
    { path: 'desktop-access', label: 'Desktop Access', icon: '🔐' },
  ];

  constructor(private api: ApiService) {}

  ngOnInit(): void {
    this.checkBackendStatus();
    this.checkLmStatus();
    // Poll LM Studio status every 30s
    this.statusInterval = setInterval(() => { this.checkBackendStatus(); this.checkLmStatus(); }, 30_000);
  }

  ngOnDestroy(): void { if (this.statusInterval) clearInterval(this.statusInterval); }

  checkBackendStatus(): void {
    this.api.getWorldState().subscribe({
      next: () => this.backendStatus.set('online'),
      error: () => this.backendStatus.set('offline'),
    });
  }

  checkLmStatus(): void {
    this.api.getLmStudioStatus().subscribe({
      next: r => {
        this.aiProviderName.set(r.provider === 'gemini'
          ? 'Gemini'
          : r.provider === 'lm_studio' ? 'LM Studio' : 'AI provider');
        this.aiModelName.set(typeof r.active_model === 'string' ? r.active_model : '');
        this.lmStatus.set(r.status === 'online' ? 'online' : 'offline');
      },
      error: () => this.lmStatus.set('offline'),
    });
  }

  refresh(): void {
    this.refreshing.set(true);
    this.checkBackendStatus();
    this.checkLmStatus();
    setTimeout(() => this.refreshing.set(false), 1000);
  }

  async emergencyStop(): Promise<void> {
    if (this.stoppingAll()) return;
    this.stoppingAll.set(true);
    this.stopNotice.set('Sending emergency stop…');
    try {
      if (!window.pcos?.emergencyStopAllRuns) {
        throw new Error('Emergency stop is available only in the trusted PCOS desktop app.');
      }
      const result = await window.pcos.emergencyStopAllRuns();
      const counts = result.counts ?? {};
      const total = (counts.agents ?? 0) + (counts.workflows ?? 0) + (counts.desktop_runs ?? 0);
      this.stopNotice.set(total || counts.grants_revoked
        ? `Emergency stop sent to ${total} active runs. Revoked ${counts.grants_revoked ?? 0} temporary grants.`
        : 'Emergency stop sent. No active runs or temporary grants were found.');
      if (counts.failures) {
        this.stopNotice.set(`${this.stopNotice()} ${counts.failures} stop operation(s) need attention; check run history.`);
      }
    } catch (error) {
      this.stopNotice.set(error instanceof Error ? error.message : 'Emergency stop failed.');
    } finally {
      this.stoppingAll.set(false);
      setTimeout(() => this.stopNotice.set(''), 6000);
    }
  }
}
