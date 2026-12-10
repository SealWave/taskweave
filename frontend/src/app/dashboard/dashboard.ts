import { Component, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../api.service';
import { 
  LucideAngularModule, 
  RefreshCw, 
  Activity, 
  Layers, 
  Cpu, 
  Server, 
  Play, 
  CheckCircle, 
  Code, 
  Terminal,
  Shield,
  Trash2,
  Settings,
  PlusCircle,
  XCircle
} from 'lucide-angular';

@Component({
  selector: 'app-dashboard',
  standalone: true,
  imports: [CommonModule, LucideAngularModule, FormsModule],
  templateUrl: './dashboard.html'
})
export class DashboardComponent implements OnInit, OnDestroy {
  currentTab: 'dashboard' | 'automations' | 'settings' = 'dashboard';

  // Overview
  tasks: any[] = [];
  worldState: any = null;

  // Automations
  bots: any[] = [];
  selectedBot: any = null;

  // Settings & Privacy
  settings: any = {
    screenshot_capture_enabled: true,
    raw_retention_hours: 24,
    pre_capture_exclusions: []
  };
  auditLogs: any[] = [];
  newExclusion: string = '';
  settingsSaved: boolean = false;
  purgeInProgress: boolean = false;

  loading: boolean = true;
  private intervalId: any;

  // Icons
  RefreshCw = RefreshCw;
  Activity = Activity;
  Layers = Layers;
  Cpu = Cpu;
  ServerIcon = Server;
  Play = Play;
  CheckCircle = CheckCircle;
  Code = Code;
  Terminal = Terminal;
  Shield = Shield;
  Trash2 = Trash2;
  Settings = Settings;
  PlusCircle = PlusCircle;
  XCircle = XCircle;

  constructor(private apiService: ApiService) {}

  ngOnInit() {
    this.fetchData();
    this.intervalId = setInterval(() => this.fetchData(), 5000) as any;
  }

  ngOnDestroy() {
    if (this.intervalId) clearInterval(this.intervalId);
  }

  setTab(tab: 'dashboard' | 'automations' | 'settings') {
    this.currentTab = tab;
    this.fetchData();
  }

  fetchData() {
    if (this.currentTab === 'dashboard') {
      this.apiService.getTasks().subscribe({
        next: (data: any) => { this.tasks = data.tasks || []; this.loading = false; },
        error: () => { this.setFallbackData(); this.loading = false; }
      });
      this.apiService.getWorldState().subscribe({
        next: (data: any) => { this.worldState = data; },
        error: () => {}
      });
    } else if (this.currentTab === 'automations') {
      this.apiService.getBots().subscribe({
        next: (data: any) => {
          this.bots = data.bots || [];
          if (this.bots.length > 0 && !this.selectedBot) this.selectedBot = this.bots[0];
          this.loading = false;
        },
        error: () => { this.setFallbackBots(); this.loading = false; }
      });
    } else if (this.currentTab === 'settings') {
      this.apiService.getSettings().subscribe({
        next: (data: any) => {
          this.settings = {
            ...data,
            pre_capture_exclusions: Array.isArray(data.pre_capture_exclusions)
              ? data.pre_capture_exclusions
              : (data.pre_capture_exclusions || '').split(',').filter((x: string) => x.trim())
          };
          this.loading = false;
        },
        error: () => { this.loading = false; }
      });
      this.apiService.getAuditLogs().subscribe({
        next: (data: any) => { this.auditLogs = data.logs || []; },
        error: () => {}
      });
    }
  }

  // --- Automations ---
  selectBot(bot: any) { this.selectedBot = bot; }

  dryRun(botId: number) {
    this.apiService.dryRunBot(botId).subscribe({
      next: () => {
        if (this.selectedBot?.id === botId) this.selectedBot.status = 'dry_run';
        this.fetchData();
      }
    });
  }

  approve(botId: number) {
    this.apiService.approveBot(botId).subscribe({
      next: () => {
        if (this.selectedBot?.id === botId) this.selectedBot.status = 'approved';
        this.fetchData();
      }
    });
  }

  // --- Settings ---
  addExclusion() {
    const val = this.newExclusion.trim();
    if (val && !this.settings.pre_capture_exclusions.includes(val)) {
      this.settings.pre_capture_exclusions = [...this.settings.pre_capture_exclusions, val];
      this.newExclusion = '';
    }
  }

  removeExclusion(exc: string) {
    this.settings.pre_capture_exclusions = this.settings.pre_capture_exclusions.filter((e: string) => e !== exc);
  }

  saveSettings() {
    this.apiService.updateSettings(this.settings).subscribe({
      next: () => {
        this.settingsSaved = true;
        setTimeout(() => this.settingsSaved = false, 3000);
      }
    });
  }

  triggerPurge() {
    this.purgeInProgress = true;
    this.apiService.triggerPurge().subscribe({
      next: (data: any) => {
        this.purgeInProgress = false;
        this.fetchData(); // Refresh audit logs
      },
      error: () => { this.purgeInProgress = false; }
    });
  }

  // --- Fallbacks ---
  setFallbackData() {
    if (this.tasks.length === 0) {
      this.tasks = [
        { id: 1, start_time: "10:00 AM", end_time: "10:45 AM", description: "Research Python package", estimated_intent: "Evaluate library for current project", confidence: 0.85, status: "completed" },
        { id: 2, start_time: "10:50 AM", end_time: "11:30 AM", description: "Fix bug in backend", estimated_intent: "Debugging API endpoint", confidence: 0.92, status: "completed" }
      ];
      this.worldState = { timestamp: new Date().toISOString(), active_application: "VS Code", active_window_title: "pcos - backend/app/main.py", current_project: "pcos", recent_ocr: [] };
    }
  }

  setFallbackBots() {
    if (this.bots.length === 0) {
      this.bots = [
        { id: 1, name: "Git Commit & Push", description: "Automated git workflow", repetition_count: 5, determinism_score: 0.94, status: "candidate", preconditions: { active_app: "Terminal", precondition: "Dirty repo" }, success_criteria: "Clean working directory", script_content: `import openadapt\n\ndef run(params):\n    openadapt.execute_command("git add .")\n    openadapt.execute_command(f'git commit -m "{params.get("msg", "wip")}"')\n    openadapt.execute_command("git push")` },
      ];
      this.selectedBot = this.bots[0];
    }
  }
}
