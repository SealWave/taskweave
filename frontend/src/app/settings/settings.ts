import { Component, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../api.service';
import { SettingsService } from '../settings.service';

@Component({
  selector: 'app-settings',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './settings.html',
  styleUrls: ['./settings.css']
})
export class SettingsComponent {
  // Agent env (local — stored in localStorage, applied to backend on save)
  lmStudioUrl = signal('');
  lmModel = signal('');
  aiProvider = signal<'lm_studio' | 'gemini'>('lm_studio');
  geminiModel = signal('gemini-3.5-flash-lite');
  geminiApiKey = signal('');
  geminiCredentialConfigured = signal(false);
  providerError = signal('');
  providerStatus = signal<any | null>(null);
  backendUrl = signal('');
  saved = signal(false);
  readonly desktopManagedBackend = !!window.pcos;

  // Privacy settings (from backend)
  screenshotEnabled = signal(true);
  retentionHours = signal(24);
  exclusions = signal<string[]>([]);
  newExclusion = signal('');
  privacySaved = signal(false);
  purgeInProgress = signal(false);
  purgeCount = signal<number | null>(null);

  constructor(private api: ApiService, private settingsService: SettingsService) {
    // Load current agent env
    const env = settingsService.env();
    this.lmStudioUrl.set(env.lmStudioUrl);
    this.lmModel.set(env.lmModel);
    this.backendUrl.set(env.backendUrl);
    this.api.getProviders().subscribe({
      next: result => {
        const gemini = (result.providers ?? []).find((provider: any) => provider.id === 'gemini');
        if (gemini?.default_model) this.geminiModel.set(gemini.default_model);
        if (result.active === 'gemini') {
          this.aiProvider.set('gemini');
          if (result.active_model) this.geminiModel.set(result.active_model);
        }
        this.geminiCredentialConfigured.set(gemini?.credential_configured === true);
      },
    });
    this.refreshProviderStatus();
    // Load privacy settings from backend
    this.loadPrivacy();
  }

  loadPrivacy(): void {
    this.api.getSettings().subscribe({
      next: s => {
        this.screenshotEnabled.set(s.screenshot_capture_enabled ?? true);
        this.retentionHours.set(s.raw_retention_hours ?? 24);
        this.exclusions.set(s.pre_capture_exclusions ?? []);
      }
    });
  }

  refreshProviderStatus(): void {
    this.api.getLmStudioStatus().subscribe({ next: status => this.providerStatus.set(status) });
  }

  async saveAgentEnv(): Promise<void> {
    this.providerError.set('');
    // 1. Save to localStorage (for frontend use)
    this.settingsService.updateEnv({
      lmStudioUrl: this.lmStudioUrl(),
      lmModel: this.lmModel(),
      backendUrl: this.backendUrl(),
    });

    // 2. Push LM Studio URL + model to the backend process env (takes effect immediately)
    const providerRequest = this.aiProvider() === 'gemini'
      ? this.api.switchProvider('gemini', this.geminiModel())
      : this.api.updateLmConfig(this.lmStudioUrl(), this.lmModel());
    const saveProvider = () => providerRequest.subscribe({
      next: r => {
        void r;
        this.saved.set(true);
        this.refreshProviderStatus();
        setTimeout(() => this.saved.set(false), 2500);
      },
      error: e => {
        this.providerError.set(e.error?.detail || 'Could not save AI provider settings.');
      },
    });
    if (this.aiProvider() === 'gemini' && this.geminiApiKey().trim()) {
      if (!window.pcos) {
        this.providerError.set('Save Gemini credentials from the PCOS desktop app so the OS keyring can protect them.');
        return;
      }
      try {
        const result = await window.pcos.setModelProviderCredential('gemini', this.geminiApiKey().trim());
        this.geminiCredentialConfigured.set(result.credential_configured);
        this.geminiApiKey.set('');
      } catch (error) {
        this.providerError.set(error instanceof Error ? error.message : 'Could not save Gemini credential securely.');
        return;
      }
    }
    if (this.aiProvider() === 'gemini' && !this.geminiCredentialConfigured()) {
      this.providerError.set('Enter a Gemini API key before selecting Gemini.');
      return;
    }
    saveProvider();
  }

  resetAgentEnv(): void {
    this.settingsService.reset();
    const env = this.settingsService.env();
    this.lmStudioUrl.set(env.lmStudioUrl);
    this.lmModel.set(env.lmModel);
    this.backendUrl.set(env.backendUrl);
  }

  savePrivacy(): void {
    this.api.updateSettings({
      screenshot_capture_enabled: this.screenshotEnabled(),
      raw_retention_hours: this.retentionHours(),
      pre_capture_exclusions: this.exclusions(),
    }).subscribe({
      next: () => { this.privacySaved.set(true); setTimeout(() => this.privacySaved.set(false), 2500); },
    });
  }

  addExclusion(): void {
    const val = this.newExclusion().trim();
    if (val && !this.exclusions().includes(val)) {
      this.exclusions.update(e => [...e, val]);
      this.newExclusion.set('');
    }
  }

  removeExclusion(exc: string): void {
    this.exclusions.update(e => e.filter(x => x !== exc));
  }

  triggerPurge(): void {
    if (!window.confirm(`Permanently delete raw events and snapshots older than ${this.retentionHours()} hours? This cannot be undone.`)) return;
    this.purgeInProgress.set(true);
    this.api.triggerPurge().subscribe({
      next: r => { this.purgeCount.set(r.deleted ?? 0); this.purgeInProgress.set(false); },
      error: () => this.purgeInProgress.set(false),
    });
  }
}
