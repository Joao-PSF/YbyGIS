const BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? '/api';
/** Absolute base, for tile URLs that MapLibre resolves inside its worker. */
export const API_URL = new URL(BASE, location.href).href.replace(/\/$/, '');

export class ApiError extends Error {
  /** `detail` is the server's error body (a string, or an object such as a 409 conflict description) */
  constructor(public status: number, message: string, public detail?: unknown) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown; timeout?: number } = {}): Promise<T> {
  const { json, timeout = 30000, ...rest } = init;
  const signal = rest.signal ?? AbortSignal.timeout(timeout);
  const res = await fetch(`${API_URL}${path}`, {
    ...rest,
    signal,
    headers: json !== undefined ? { 'Content-Type': 'application/json', ...rest.headers } : rest.headers,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (!res.ok) {
    const detail: unknown = await res.json().then((d) => d.detail, () => res.statusText);
    const msg = typeof detail === 'string' ? detail : ((detail as { message?: string })?.message ?? JSON.stringify(detail));
    throw new ApiError(res.status, msg || `HTTP ${res.status}`, detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}
