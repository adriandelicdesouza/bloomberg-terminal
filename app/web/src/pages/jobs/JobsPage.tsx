// JOBS: Scheduler and Health (docs/spec/frontend/pages/JOBS.md). Read-only. The response shapes are
// the proposed ones in the page spec (issue 137); they are not in schema.gen.ts yet.
import { useState } from "react";

import { DataTable, EmptyState, KeyHints, NumberedRow, Panel, type Column } from "../../design";
import { cssVar } from "../../theme/tokens";
import { loadedState, text, useLoaded } from "../shared/apiData";

export interface JobRow {
  name: string;
  label: string;
  schedule: string;
  last_run_at: string | null;
  last_result: string;
  next_run_at: string | null;
}

export interface RunRow {
  started_at: string;
  duration_s: number | null;
  status: string;
  counts: string;
  error: string | null;
}

export interface ProviderRow {
  provider: string;
  status: string;
  last_ok_at: string | null;
  terms_checked: string | null;
  rate_limit: string;
}

export interface FlagRow {
  name: string;
  on: boolean;
}

export interface DqRow {
  flag: string;
  count: number;
  oldest: string | null;
  example_link: string | null;
}

export interface JobsResponse {
  worker: { status: "running" | "not running"; since: string | null };
  rows: JobRow[];
}

const REFRESH = 30 * 1000;
const STALE = 15 * 1000;

const dash = (s: string | null) => s ?? "—";

/** Result colour by word: OK up, FAILED down, DISABLED muted. The word itself is always printed. */
export function resultColour(s: string): "text.up" | "text.down" | "text.muted" | "text.value" {
  if (s.startsWith("FAILED")) return "text.down";
  if (s.startsWith("OK")) return "text.up";
  if (s.startsWith("DISABLED")) return "text.muted";
  return "text.value";
}

/** Scheduled jobs (rows 11-29). Each label opens that job's run history below the table. */
export function ScheduledJobs({ jobs, state, onSelect }: { jobs: JobRow[]; state: ReturnType<typeof loadedState>; onSelect: (name: string) => void }) {
  return (
    <Panel title="Scheduled Jobs ▾" menu={[{ label: "Show history for…", command: "JOBS" }]} state={state}>
      {state.kind === "default" &&
        (jobs.length === 0 ? (
          <EmptyState message="No jobs configured" />
        ) : (
          <table>
            <thead>
              <tr>
                <th scope="col">Job</th>
                <th scope="col">Schedule (ET)</th>
                <th scope="col">Last Run</th>
                <th scope="col">Result</th>
                <th scope="col">Next</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((j, i) => (
                <NumberedRow key={j.name} n={11 + i} label="">
                  <td>
                    <button type="button" onClick={() => onSelect(j.name)} style={{ background: "none", border: 0, color: cssVar("text.label"), font: "inherit", cursor: "pointer" }}>
                      {j.label}
                    </button>
                  </td>
                  <td>{j.schedule}</td>
                  <td>{dash(j.last_run_at)}</td>
                  <td style={{ color: cssVar(resultColour(j.last_result)) }}>{j.last_result}</td>
                  <td>{dash(j.next_run_at)}</td>
                </NumberedRow>
              ))}
            </tbody>
          </table>
        ))}
    </Panel>
  );
}

/** Last 20 runs of one job (the history popover, shown as a panel). */
export function RunHistory({ name }: { name: string }) {
  const q = useLoaded<{ rows: RunRow[] }>(["jobs", "runs", name], `/api/jobs/${encodeURIComponent(name)}/runs?limit=20`, STALE);
  return (
    <Panel title={`Run history · ${name} ▾`} state={loadedState(q)}>
      {q.data?.kind === "ok" &&
        (q.data.data.rows.length === 0 ? (
          <EmptyState message="Never run" />
        ) : (
          <table>
            <thead>
              <tr>
                <th scope="col">Started</th>
                <th scope="col">Duration</th>
                <th scope="col">Status</th>
                <th scope="col">Counts</th>
                <th scope="col">Error</th>
              </tr>
            </thead>
            <tbody>
              {q.data.data.rows.map((r) => (
                <tr key={r.started_at}>
                  <td>{r.started_at}</td>
                  <td>{r.duration_s === null ? "—" : `${r.duration_s}s`}</td>
                  <td style={{ color: cssVar(resultColour(r.status)) }}>{r.status}</td>
                  <td>{r.counts}</td>
                  <td>{r.error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
    </Panel>
  );
}

function providerColumns(): Column<ProviderRow>[] {
  return [
    { key: "provider", label: "Provider", field: (r) => text(r.provider), format: (s) => s, align: "left" },
    { key: "status", label: "Status", field: (r) => text(r.status), format: (s) => s, align: "right", colour: "flag", flagColours: { ok: "text.up", degraded: "text.warning", down: "text.down" } },
    { key: "last_ok", label: "Last OK", field: (r) => text(dash(r.last_ok_at)), format: (s) => s, align: "right" },
    { key: "terms", label: "Terms checked", field: (r) => text(dash(r.terms_checked)), format: (s) => s, align: "right" },
    { key: "rate", label: "Rate limit", field: (r) => text(r.rate_limit), format: (s) => s, align: "right" },
  ];
}

function dqColumns(): Column<DqRow>[] {
  return [
    { key: "flag", label: "Flag", field: (r) => text(r.flag), format: (s) => s, align: "left" },
    { key: "count", label: "Count", field: (r) => text(String(r.count)), format: (s) => s, align: "right" },
    { key: "oldest", label: "Oldest", field: (r) => text(dash(r.oldest)), format: (s) => s, align: "right" },
    { key: "example", label: "Example", field: (r) => text(r.example_link ?? "—"), format: (s) => s, align: "left", link: (r) => r.example_link ?? "#" },
  ];
}

function FlagsPanel({ state, rows }: { state: ReturnType<typeof loadedState>; rows: FlagRow[] }) {
  return (
    <Panel title="Feature Flags ▾" state={state}>
      {state.kind === "default" &&
        (rows.length === 0 ? (
          <EmptyState message="No flags reported" />
        ) : (
          <table>
            <tbody>
              {rows.map((f, i) => (
                <NumberedRow key={f.name} n={61 + i} label={f.name}>
                  <td>{f.on ? "on" : "off"}</td>
                </NumberedRow>
              ))}
            </tbody>
          </table>
        ))}
    </Panel>
  );
}

const WORKER_NOT_RUNNING = "WORKER NOT RUNNING";

export function JobsPage() {
  const [selected, setSelected] = useState<string | null>(null);
  const jobs = useLoaded<JobsResponse>(["jobs", "list"], "/api/jobs", STALE, REFRESH);
  const providers = useLoaded<{ rows: ProviderRow[] }>(["jobs", "providers"], "/api/jobs/providers", STALE, REFRESH);
  const flags = useLoaded<{ rows: FlagRow[] }>(["jobs", "flags"], "/api/jobs/flags", STALE);
  const dq = useLoaded<{ rows: DqRow[] }>(["jobs", "dq"], "/api/jobs/dq", STALE, REFRESH);

  const body = jobs.data?.kind === "ok" ? jobs.data.data : null;
  const subtitle = body
    ? body.worker.status === "running"
      ? `WORKER · ${body.rows.length} JOBS · RUNNING`
      : WORKER_NOT_RUNNING
    : jobs.data?.kind === "unavailable"
      ? `WORKER · status unavailable (${jobs.data.reason})`
      : "WORKER · loading";

  return (
    <>
      <p style={{ margin: "4px 8px", color: body?.worker.status === "running" || !body ? cssVar("text.label") : cssVar("text.message") }}>{subtitle}</p>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        <div style={{ flex: "3 1 640px" }}>
          <ScheduledJobs jobs={body?.rows ?? []} state={loadedState(jobs)} onSelect={setSelected} />
          {selected && <RunHistory name={selected} />}
          <Panel title="Data Quality ▾" state={loadedState(dq)}>
            {dq.data?.kind === "ok" && <DataTable columns={dqColumns()} rows={dq.data.data.rows} caption="Data quality flags" rowNumberStart={71} />}
          </Panel>
        </div>
        <div style={{ flex: "2 1 320px" }}>
          <Panel title="Provider Health ▾" state={loadedState(providers)}>
            {providers.data?.kind === "ok" && <DataTable columns={providerColumns()} rows={providers.data.data.rows} caption="Provider health" rowNumberStart={31} />}
          </Panel>
          <FlagsPanel state={loadedState(flags)} rows={flags.data?.kind === "ok" ? flags.data.data.rows : []} />
        </div>
      </div>
      <KeyHints hints={[{ key: "11-29", text: "job history", command: "JOBS" }, { key: "31-59", text: "provider", command: "JOBS" }]} />
    </>
  );
}
