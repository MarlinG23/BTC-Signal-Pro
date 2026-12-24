/**
 * Single entry point for backend calls, so a lost session is noticed
 * wherever it happens and sends the user back to the login screen.
 */

const API_BASE = import.meta.env.VITE_API_URL || "";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string
  ) {
    super(message);
  }
}

let onSessionLost: () => void = () => {};

export function setSessionLostHandler(handler: () => void): void {
  onSessionLost = handler;
}

export function reportSessionLost(): void {
  onSessionLost();
}

export async function apiRequest<T>(
  path: string,
  options: { method?: string; body?: unknown } = {}
): Promise<T> {
  const { method = "GET", body } = options;
  const res = await fetch(`${API_BASE}${path}`, {
    method,
    credentials: "include",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    if (res.status === 401) reportSessionLost();
    const payload = (await res.json().catch(() => ({}))) as { detail?: unknown };
    throw new ApiError(
      res.status,
      typeof payload.detail === "string" ? payload.detail : `HTTP ${res.status}`
    );
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}
