export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8001/api/v1";

export type CheckState = "loading" | "ok" | "error" | "unknown";

export interface SystemStatus {
  backend: CheckState;
  database: CheckState;
  checkedAt: Date | null;
}

const TIMEOUT_MS = 5000;

function request(path: string): Promise<Response> {
  return fetch(`${API_BASE_URL}${path}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
}

async function backendState(): Promise<CheckState> {
  try {
    const response = await request("/health");
    return response.ok && (await response.json()).status === "ok" ? "ok" : "error";
  } catch {
    return "error";
  }
}

async function databaseState(): Promise<CheckState> {
  try {
    const response = await request("/health/ready");
    return response.ok && (await response.json()).status === "ready" ? "ok" : "error";
  } catch {
    return "unknown";
  }
}

export async function fetchSystemStatus(): Promise<SystemStatus> {
  const [backend, database] = await Promise.all([backendState(), databaseState()]);
  // Readiness is meaningless if the backend itself cannot be reached.
  return { backend, database: backend === "ok" ? database : "unknown", checkedAt: new Date() };
}
