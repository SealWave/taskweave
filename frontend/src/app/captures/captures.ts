import { Component, OnDestroy, OnInit, signal } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { ApiService, CaptureSession } from '../api.service';

@Component({
  selector: 'app-captures',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './captures.html',
  styleUrls: ['./captures.css']
})
export class CapturesComponent implements OnInit, OnDestroy {
  captures = signal<CaptureSession[]>([]);
  loading = signal(true);
  loadError = signal('');
  isRecording = signal(false);
  activeRecordingPath = signal('');
  recordingStatus = signal('');
  selectedSession = signal<CaptureSession | null>(null);
  recordingElapsed = signal(0);
  processing = signal<Record<string, boolean>>({});
  deleting = signal<Record<string, boolean>>({});
  trashUndo = signal<{ trashId: string; sessionId: string }[]>([]);
  deleteError = signal('');
  
  // Platform detection
  platform = signal<{ os: string; display_server: string; is_wayland: boolean; supports_sudo: boolean } | null>(null);
  showWaylandWarning = signal(false);

  /** Two-way bound to the task description input — plain string for ngModel compat. */
  taskDescription = '';

  private timerInterval: ReturnType<typeof setInterval> | null = null;
  private statusPollInterval: ReturnType<typeof setInterval> | null = null;
  private captureListPollInterval: ReturnType<typeof setInterval> | null = null;
  private recordingStartedAt: number | null = null;

  constructor(private api: ApiService, private router: Router) {}

  ngOnInit(): void {
    this.loadCaptures();
    this.checkRecordingStatus();
    this.detectPlatform();
    // Poll recording status every 3s to detect externally-started recordings
    this.statusPollInterval = setInterval(() => this.checkRecordingStatus(), 3000);
    // Keep processed/unprocessed badges in sync with the backend's automatic OpenAdapt ingestion.
    this.captureListPollInterval = setInterval(() => {
      if (!this.loading()) this.loadCaptures();
    }, 30000);
  }

  ngOnDestroy(): void {
    if (this.timerInterval) clearInterval(this.timerInterval);
    if (this.statusPollInterval) clearInterval(this.statusPollInterval);
    if (this.captureListPollInterval) clearInterval(this.captureListPollInterval);
  }

  checkRecordingStatus(): void {
    this.api.getRecordingStatus().subscribe({
      next: r => {
        const wasRecording = this.isRecording();
        this.isRecording.set(r.is_recording ?? false);
        this.activeRecordingPath.set(r.is_recording ? String(r.capture_dir ?? '').replace(/\\/g, '/') : '');
        if (r.is_recording && !wasRecording) {
          // Just started externally — attach timer to its start time
          this.recordingStartedAt = r.started_at ? r.started_at * 1000 : Date.now();
          this.startTimer();
        } else if (!r.is_recording && wasRecording) {
          // Just stopped externally — refresh capture list
          this.stopTimer();
          setTimeout(() => this.loadCaptures(), 1500);
        }
      },
      error: () => {},
    });
  }

  private startTimer(): void {
    if (this.timerInterval) clearInterval(this.timerInterval);
    const start = this.recordingStartedAt ?? Date.now();
    this.timerInterval = setInterval(() => {
      this.recordingElapsed.set(Math.floor((Date.now() - start) / 1000));
    }, 1000);
  }

  private stopTimer(): void {
    if (this.timerInterval) {
      clearInterval(this.timerInterval);
      this.timerInterval = null;
    }
    this.recordingElapsed.set(0);
    this.recordingStartedAt = null;
  }

  startRecording(): void {
    const p = this.platform();
    
    // Check if Wayland
    if (p?.is_wayland) {
      // Show Wayland permission dialog
      const useSudo = window.confirm(
        'Wayland Input Capture\n\n' +
        'Recording on Wayland requires permission.\n\n' +
        'Click OK to grant permission (password required)\n' +
        'Click Cancel to see X11 instructions'
      );
      
      if (!useSudo) {
        // Show X11 instructions
        alert(
          'Switch to X11 Session\n\n' +
          'To enable recording:\n' +
          '1. Log out of your session\n' +
          '2. At login screen, click session menu\n' +
          '3. Select "Plasma (X11)" instead of "Plasma"\n' +
          '4. Log in and restart PCOS\n\n' +
          'Recording will work immediately on X11.'
        );
        return;
      }
      
      // Start recording with sudo
      this.startRecordingWithSudo();
      return;
    }
    
    // Normal recording (X11/Windows/macOS)
    this.startRecordingNormal();
  }
  
  private startRecordingNormal(): void {
    this.recordingStatus.set('Starting…');
    this.api.startRecording(this.taskDescription.trim() || 'Recorded task').subscribe({
      next: r => {
        this.isRecording.set(true);
        this.recordingStatus.set(r.message ?? 'Recording started');
        this.recordingStartedAt = Date.now();
        this.startTimer();
        setTimeout(() => this.loadCaptures(), 1000);
      },
      error: e => this.recordingStatus.set(`Error: ${e.error?.detail ?? e.message}`),
    });
  }
  
  private startRecordingWithSudo(): void {
    this.recordingStatus.set('Starting with elevated permissions…');
    this.api.startRecordingWithSudo(this.taskDescription.trim() || 'Recorded task').subscribe({
      next: r => {
        this.isRecording.set(true);
        this.recordingStatus.set((r.message ?? 'Recording started') + ' (elevated)');
        this.recordingStartedAt = Date.now();
        this.startTimer();
        setTimeout(() => this.loadCaptures(), 1000);
      },
      error: e => {
        const msg = e.error?.detail ?? e.message ?? 'Unknown error';
        if (msg.includes('pkexec') || msg.includes('password')) {
          this.recordingStatus.set('Permission denied or cancelled');
        } else {
          this.recordingStatus.set(`Error: ${msg}`);
        }
      },
    });
  }
  
  private detectPlatform(): void {
    this.api.getPlatformInfo().subscribe({
      next: p => {
        this.platform.set(p);
        this.showWaylandWarning.set(p.is_wayland);
      },
      error: () => {
        // Assume X11 if can't detect
        this.platform.set({ os: 'unknown', display_server: 'unknown', is_wayland: false, supports_sudo: false });
      },
    });
  }

  stopRecording(): void {
    this.recordingStatus.set('Stopping…');
    this.api.stopRecording().subscribe({
      next: r => {
        this.isRecording.set(false);
        this.recordingStatus.set(r.message ?? 'Recording stopped');
        this.stopTimer();
        // Reload after short delay so the file is fully flushed
        setTimeout(() => this.loadCaptures(), 2000);
      },
      error: e => this.recordingStatus.set(`Error: ${e.error?.detail ?? e.message}`),
    });
  }

  loadCaptures(preferredSessionId?: string): void {
    this.loading.set(true);
    this.loadError.set('');
    this.api.getCaptures().subscribe({
      next: r => {
        const captures = r.captures ?? [];
        this.captures.set(captures);
        const selected = this.selectedSession();
        if (preferredSessionId) this.selectedSession.set(captures.find((item: CaptureSession) => item.session_id === preferredSessionId) ?? null);
        else if (selected) this.selectedSession.set(captures.find((item: CaptureSession) => item.capture_id === selected.capture_id) ?? null);
      },
      error: () => { this.captures.set([]); this.selectedSession.set(null); this.loadError.set('Backend offline or capture list unavailable.'); this.loading.set(false); },
      complete: () => this.loading.set(false),
    });
  }

  processSession(sessionId: string): void {
    this.processing.update(p => ({ ...p, [sessionId]: true }));
    this.api.processSession(sessionId).subscribe({
      next: r => {
        const count = r.pipelines_created ?? 0;
        const pipelineId = r.pipeline_ids?.[0];
        this.recordingStatus.set(`✓ Created ${count} pipeline${count !== 1 ? 's' : ''}`);
        if (count === 1 && pipelineId) {
          this.router.navigate(['/agent-builder'], { queryParams: { pipeline: pipelineId } });
        } else if (pipelineId) {
          this.router.navigate(['/pipelines'], { queryParams: { pipeline: pipelineId } });
        } else {
          this.loadCaptures(sessionId);
        }
      },
      error: e => {
        const msg = e.error?.detail ?? e.message ?? 'Unknown error';
        this.recordingStatus.set(`Error: ${msg}`);
        this.processing.update(p => ({ ...p, [sessionId]: false }));
      },
      complete: () => this.processing.update(p => ({ ...p, [sessionId]: false })),
    });
  }

  continueToAgent(session: CaptureSession): void {
    if (session.pipeline_id) {
      this.router.navigate(['/agent-builder'], { queryParams: { pipeline: session.pipeline_id } });
      return;
    }
    this.processSession(session.session_id);
  }

  trashSession(session: CaptureSession): void {
    const label = this.sessionLabel(session);
    if (!window.confirm(`Move “${label}” to recoverable trash? Any pipeline and history already created from it will be kept.`)) return;
    this.deleteError.set('');
    this.deleting.update(state => ({ ...state, [session.session_id]: true }));
    this.api.trashCapture(session.capture_id).subscribe({
      next: result => {
        if (this.selectedSession()?.capture_id === session.capture_id) this.selectedSession.set(null);
        this.captures.update(items => items.filter(item => item.capture_id !== session.capture_id));
        this.trashUndo.update(items => [{ trashId: result.trash_id, sessionId: session.session_id }, ...items]);
        this.deleting.update(state => ({ ...state, [session.session_id]: false }));
      },
      error: error => {
        this.deleteError.set(error.error?.detail ?? 'Could not move this capture to trash.');
        this.deleting.update(state => ({ ...state, [session.session_id]: false }));
      },
    });
  }

  undoTrash(trashId: string): void {
    const undo = this.trashUndo().find(item => item.trashId === trashId);
    if (!undo) return;
    this.deleteError.set('');
    this.api.restoreCapture(undo.trashId).subscribe({
      next: () => {
        this.trashUndo.update(items => items.filter(item => item.trashId !== trashId));
        this.loadCaptures(undo.sessionId);
      },
      error: error => this.deleteError.set(error.error?.detail ?? 'Could not restore this capture.'),
    });
  }

  onSessionKey(event: KeyboardEvent, session: CaptureSession): void {
    if (event.target !== event.currentTarget) return;
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      this.selectSession(session);
    }
  }

  selectSession(session: CaptureSession): void {
    this.selectedSession.set(session);
  }

  clearSelection(): void {
    this.selectedSession.set(null);
  }

  isProcessing(sessionId: string): boolean {
    return !!this.processing()[sessionId];
  }

  isActiveRecording(session: CaptureSession): boolean {
    const path = this.activeRecordingPath();
    return this.isRecording() && !!path && (path.endsWith(`/${session.session_id}`) || path === session.session_id);
  }

  formatTimer(seconds: number): string {
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    if (h > 0) return `${h}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }

  formatDate(ts: number | null | undefined): string {
    if (!ts) return '—';
    return new Date(ts * 1000).toLocaleString();
  }

  formatModified(ts: number | null | undefined): string {
    if (!ts) return '—';
    return new Date(ts * 1000).toLocaleString();
  }

  formatEventCount(count: number): string {
    return `${count} event${count !== 1 ? 's' : ''}`;
  }

  /** Returns the best display label for a session — task description or session_id fallback. */
  sessionLabel(session: CaptureSession): string {
    return session.task_description?.trim() || session.session_id;
  }
}
