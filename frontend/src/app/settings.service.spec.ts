// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { SettingsService } from './settings.service';

const storage = new Map<string, string>();
const localStore = {
  getItem: (key: string) => storage.get(key) ?? null,
  setItem: (key: string, value: string) => storage.set(key, value),
  clear: () => storage.clear(),
};

describe('SettingsService backend binding', () => {
  afterEach(() => {
    storage.clear();
    delete window.__PCOS_BACKEND_URL__;
  });

  it('uses the Electron instance backend over a stale saved URL', () => {
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: localStore });
    localStore.setItem('pcos_backend_url', 'http://127.0.0.1:8000/api');
    window.__PCOS_BACKEND_URL__ = 'http://127.0.0.1:38191/api';

    const settings = new SettingsService();
    settings.updateEnv({ backendUrl: 'http://127.0.0.1:8000/api' });

    expect(settings.env().backendUrl).toBe('http://127.0.0.1:38191/api');
    expect(settings.backendUrl).toBe('http://127.0.0.1:38191/api');
    expect(localStorage.getItem('pcos_backend_url')).toBe('http://127.0.0.1:38191/api');
  });

  it('keeps the saved backend setting outside the Electron shell', () => {
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: localStore });
    localStore.setItem('pcos_backend_url', 'http://127.0.0.1:8765/api');

    const settings = new SettingsService();

    expect(settings.env().backendUrl).toBe('http://127.0.0.1:8765/api');
  });
});
