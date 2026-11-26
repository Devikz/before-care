import type { components } from "./local-api.generated";

type Schemas = components["schemas"];
export type LocalSession = Schemas["LoginView"];
export type LocalCase = Schemas["QueueRow"];
export type RequirementView = Schemas["RequirementView"];
export type ServiceIdentity = Schemas["ServiceDetails"];
export type LocalDraft = Schemas["DraftView"];
export type LocalReceipt = Schemas["ReceiptResult"];
export type LocalEvent = Schemas["AuditEvent"];
export type PolicyInfo = Schemas["PolicyInfo"];
export type Atlas = Schemas["PublicAggregate"][];

export class ApiError extends Error {
  constructor(readonly status: number, detail: string) { super(detail); }
}
export async function request<T>(path: string, options?: {
  write?: boolean;
  method?: "PUT";
  csrf?: string;
  body?: unknown;
  key?: string;
}): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  if (options?.csrf) headers.set("X-CSRF-Token", options.csrf);
  if (options?.key) headers.set("Idempotency-Key", options.key);
  if (options?.body !== undefined) headers.set("Content-Type", "application/json");
  const response = await fetch("/api/v1" + path, {
    credentials: "same-origin", redirect: "error", cache: "no-store", headers,
    method: options?.method ?? (options?.write ? "POST" : "GET"),
    ...(options?.body !== undefined ? { body: JSON.stringify(options.body) } : {}),
  });
  if (response.status === 204) return undefined as T;
  const result = await response.json() as { data?: unknown; error?: { message?: string }; detail?: string };
  if (response.status === 401 && !path.startsWith("/auth/")) {
    window.dispatchEvent(new Event("before-care-session-expired"));
  }
  if (!response.ok) throw new ApiError(response.status,
    result.error?.message ?? result.detail ?? "The case action could not be completed.");
  if (!("data" in result)) throw new ApiError(response.status, "The local API response could not be read.");
  return result.data as T;
}
