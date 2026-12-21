/**
 * Safe clipboard & web storage helpers immune to insecure HTTP LAN origins and private browsing restrictions.
 */

export async function safeCopyToClipboard(text: string): Promise<boolean> {
  if (!text) return false;
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to legacy selection copy on insecure HTTP origins
  }

  try {
    if (typeof document === 'undefined') return false;
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '-9999px';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function readStorage(key: string, fallback = ''): string {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}

export function writeStorage(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Ignore quota or private-mode errors
  }
}

export function readJsonStorage<T>(
  key: string,
  fallback: T,
  storage: 'local' | 'session' = 'local',
): T {
  try {
    const raw = storage === 'session' ? sessionStorage.getItem(key) : localStorage.getItem(key);
    if (!raw) return fallback;
    const parsed: unknown = JSON.parse(raw);
    if (parsed === null || parsed === undefined) return fallback;
    return parsed as T;
  } catch {
    return fallback;
  }
}

export function writeJsonStorage(
  key: string,
  value: unknown,
  storage: 'local' | 'session' = 'local',
): void {
  try {
    const serialized = JSON.stringify(value);
    if (storage === 'session') {
      sessionStorage.setItem(key, serialized);
    } else {
      localStorage.setItem(key, serialized);
    }
  } catch {
    // Ignore quota, serialization, or private-mode errors
  }
}
