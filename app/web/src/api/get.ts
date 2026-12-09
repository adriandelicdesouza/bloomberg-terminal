import { toVal } from "./val";
// GET helper for Val-shaped endpoints. A failed request is shown as an unavailable Val with its reason,
// never as a blank or a made-up value.
import type { Val } from "./val";

export async function getVal<T>(url: string): Promise<Val<T>> {
  try {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    if (!res.ok) return { status: "unavailable", reason: `HTTP ${res.status}` };
    const body = await res.json();
    // Platform responses are already Val envelopes; the legacy API returns the bare object.
    if (body && typeof body === "object" && "status" in body) return body as Val<T>;
    return toVal<T>(body as T);
  } catch {
    return { status: "unavailable", reason: "API unreachable" };
  }
}
