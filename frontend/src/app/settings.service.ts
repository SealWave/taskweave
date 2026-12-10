import { Injectable, signal } from '@angular/core';

export interface AgentEnvironment {
  lmStudioUrl: string;
  lmModel: string;
  backendUrl: string;
}

const BACKEND_KEY   = 'pcos_backend_url';
const LM_STUDIO_KEY = 'pcos_lm_studio_url';
const LM_MODEL_KEY  = 'pcos_lm_model';

const DEFAULT_BACKEND_URL   = 'http://127.0.0.1:8000/api';
const DEFAULT_LM_STUDIO_URL = 'http://127.0.0.1:1234';
const DEFAULT_LM_MODEL      = 'gemma-4-e4b-it-ultra-uncensored-heretic';

function initialBackendUrl(): string {
  if (window.__PCOS_BACKEND_URL__) return window.__PCOS_BACKEND_URL__;
  // Electron development loads Angular from localhost:4200, where the custom
  // pcos:// backend-config.js protocol handler is unavailable. Use the
  // per-instance port supplied by Electron before consulting stale storage.
  const rawPort = new URLSearchParams(window.location.search).get('backend_port');
  const port = rawPort && /^\d{1,5}$/.test(rawPort) ? Number(rawPort) : 0;
  if (port > 0 && port <= 65535) return `http://127.0.0.1:${port}/api`;
  return localStorage.getItem(BACKEND_KEY) ?? DEFAULT_BACKEND_URL;
}

@Injectable({ providedIn: 'root' })
export class SettingsService {
  env = signal<AgentEnvironment>({
    lmStudioUrl: localStorage.getItem(LM_STUDIO_KEY) ?? DEFAULT_LM_STUDIO_URL,
    lmModel: localStorage.getItem(LM_MODEL_KEY) ?? DEFAULT_LM_MODEL,
    backendUrl: initialBackendUrl(),
  });

  /** Defaults to 'http://127.0.0.1:8000/api' when localStorage has no stored value. */
  get backendUrl(): string {
    return initialBackendUrl();
  }

  /** Defaults to 'http://127.0.0.1:1234' when localStorage has no stored value. */
  get lmStudioUrl(): string {
    return localStorage.getItem(LM_STUDIO_KEY) ?? DEFAULT_LM_STUDIO_URL;
  }

  updateEnv(patch: Partial<AgentEnvironment>): void {
    this.env.update(current => {
      const updated = {
        ...current,
        ...patch,
        backendUrl: window.__PCOS_BACKEND_URL__ ?? patch.backendUrl ?? current.backendUrl,
      };
      localStorage.setItem(LM_STUDIO_KEY, updated.lmStudioUrl);
      localStorage.setItem(LM_MODEL_KEY, updated.lmModel);
      localStorage.setItem(BACKEND_KEY, window.__PCOS_BACKEND_URL__ ?? updated.backendUrl);
      return updated;
    });
  }

  /** Remove all stored keys from localStorage and restore defaults. */
  reset(): void {
    localStorage.removeItem(BACKEND_KEY);
    localStorage.removeItem(LM_STUDIO_KEY);
    localStorage.removeItem(LM_MODEL_KEY);
    // Defaults are restored by the getters above; also reset the signal
    this.env.set({
      lmStudioUrl: DEFAULT_LM_STUDIO_URL,
      lmModel: DEFAULT_LM_MODEL,
      backendUrl: initialBackendUrl(),
    });
  }
}
