export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8102";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly body: unknown,
  ) {
    super(message);
  }
}

let currentToken: string | null = null;
export function setToken(token: string | null) {
  currentToken = token;
}

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (currentToken) headers.Authorization = `Bearer ${currentToken}`;
  const res = await fetch(`${API_URL}${path}`, {
    method: init.method ?? (init.body === undefined ? "GET" : "POST"),
    headers,
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
    signal: init.signal,
  });
  const text = await res.text();
  const body: unknown = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const b = (body ?? {}) as { errorCode?: string; message?: string; detail?: string };
    throw new ApiError(res.status, b.errorCode ?? "HTTP_ERROR", b.message ?? b.detail ?? res.statusText, body);
  }
  return body as T;
}
