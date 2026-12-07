// Server state for the security pages. Responses come from getJson (api/client.ts). Stale time follows
// state-and-data.md: 60 s for live data. Retries are off so a missing route shows at once.
import { useQuery } from "@tanstack/react-query";

import { ApiError, apiFetch, getJson } from "../../../api/client";


export function useApi<T>(key: unknown[], url: string | null) {
  return useQuery<T, ApiError>({
    queryKey: key,
    enabled: url !== null,
    queryFn: () => getJson<T>(url as string),
    staleTime: 60_000,
    retry: false,
  });
}

/** Open calculator POST (no token needed to read, but apiFetch adds one when stored). */
export async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await apiFetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
  return (await res.json()) as T;
}

export function enc(s: string): string {
  return encodeURIComponent(s);
}
