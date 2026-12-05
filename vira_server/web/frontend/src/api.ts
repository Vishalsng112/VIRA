export class ApiError extends Error {
  status: number;
  code: string;
  constructor(message: string, status = 0, code = "request_failed") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/** RFC 4122 v4 id. `crypto.randomUUID` is unavailable outside secure contexts,
 * which includes plain-HTTP LAN deployments, so fall back to getRandomValues. */
function uuid(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export async function api<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    credentials: "include",
    ...init,
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      "X-VIRA-Console": "1",
      ...(init.headers || {}),
    },
  });
  const type = response.headers.get("content-type") || "";
  const body = type.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const message = typeof body === "object" && body
      ? (body.detail || body.error?.message || `Request failed (${response.status})`)
      : (body || `Request failed (${response.status})`);
    throw new ApiError(String(message), response.status, body?.error?.code || "request_failed");
  }
  return body as T;
}

export type StreamEvent = Record<string, any> & { type: string };

export async function streamChat(
  payload: Record<string, any>,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch("/api/v1/chat/stream", {
    method: "POST",
    credentials: "include",
    signal,
    headers: {
      "Content-Type": "application/json",
      "X-VIRA-Console": "1",
      "Idempotency-Key": uuid(),
    },
    body: JSON.stringify(payload),
  });
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(
      body?.error?.message || body?.detail || `Request failed (${response.status})`,
      response.status,
      body?.error?.code || "request_failed",
    );
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let index: number;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index).trim();
      buffer = buffer.slice(index + 1);
      if (line) onEvent(JSON.parse(line));
    }
  }
}
