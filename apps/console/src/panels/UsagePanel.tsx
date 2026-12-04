import { useCallback, useEffect, useState } from "react";
import { Activity, AlertTriangle, Cpu, Gauge, RefreshCw, Zap } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { BentoCard, BentoGrid, MetricRibbon, UsageBar } from "../components/bento";
import { explain, mgmtJson, type GpuSnapshot, type UsageRow } from "../services/ops";
import { usePanelProject } from "../shell/ActiveProject";
import { useSettings } from "../state/SettingsContext";

export function UsagePanel() {
  const { settings } = useSettings();
  const [projectId, setProjectId] = usePanelProject();
  const [rows, setRows] = useState<UsageRow[]>([]);
  const [gpu, setGpu] = useState<GpuSnapshot | null>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      const query = projectId.trim() ? `?project_id=${encodeURIComponent(projectId.trim())}` : "";
      const [usage, snapshot] = await Promise.all([
        mgmtJson<{ items: UsageRow[] }>(settings, `/v1/mgmt/usage${query}`),
        mgmtJson<GpuSnapshot>(settings, "/v1/mgmt/gpu"),
      ]);
      setRows(usage.items || []);
      setGpu(snapshot);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setLoading(false);
    }
  }, [projectId, settings]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalRequests = rows.reduce((sum, r) => sum + r.requests, 0);
  const totalTokens = rows.reduce((sum, r) => sum + r.tokens, 0);
  const totalErrors = rows.reduce((sum, r) => sum + r.errors, 0);
  const avgLatency = rows.length
    ? Math.round((rows.reduce((sum, r) => sum + r.avgLatencyMs, 0) / rows.length) * 10) / 10
    : 0;
  const maxRequests = rows.reduce((m, r) => Math.max(m, r.requests), 1);

  return (
    <>
      <PageHeader
        eyebrow="TELEMETRY & METERING"
        tone="emerald"
        title="Usage & GPU"
        subtitle="Requests, tokens, and average latency per project. GPU numbers appear only after a worker reports them."
        actions={
          <button className="btn" type="button" disabled={loading} onClick={() => void load()}>
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} aria-hidden="true" />
            <span>{loading ? "Refreshing…" : "Refresh"}</span>
          </button>
        }
      />

      {err ? <p className="error mb-4">{err}</p> : null}

      <MetricRibbon
        items={[
          {
            id: "reqs",
            label: "Total Requests",
            value: totalRequests.toLocaleString(),
            chip: `${rows.length} PROJECTS`,
            tone: "cyan",
            icon: <Activity size={16} />,
          },
          {
            id: "tokens",
            label: "Tokens Debited",
            value: totalTokens.toLocaleString(),
            chip: "QUOTA LEDGER",
            tone: "violet",
            icon: <Zap size={16} />,
          },
          {
            id: "lat",
            label: "Mean Latency",
            value: rows.length ? avgLatency : "—",
            unit: rows.length ? "ms" : undefined,
            chip: "BFF PROXY",
            tone: "sky",
            icon: <Gauge size={16} />,
          },
          {
            id: "errs",
            label: "Total Errors",
            value: totalErrors,
            chip: totalErrors === 0 ? "CLEAN" : "CHECK AUDIT",
            tone: totalErrors > 0 ? "rose" : "emerald",
            icon: <AlertTriangle size={16} />,
          },
        ]}
      />

      <BentoGrid>
        <BentoCard
          colSpan="col-span-12 xl:col-span-8"
          tone="cyan"
          title="Project Metering"
          subtitle="Admitted /v1/core/* traffic per project"
          badge={`${rows.length} rows`}
          icon={<Activity size={17} />}
        >
          <div className="field max-w-sm">
            <label htmlFor="usage-project">Filter by project id</label>
            <input
              id="usage-project"
              value={projectId}
              onChange={(event) => setProjectId(event.target.value)}
              placeholder="all projects"
            />
          </div>
          {rows.length === 0 ? (
            <p className="hint">No usage yet. Calls through /v1/core/* show up here.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Project</th>
                    <th>Requests</th>
                    <th>Share</th>
                    <th>Tokens</th>
                    <th>Avg latency</th>
                    <th>Errors</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.projectId}>
                      <td className="font-semibold text-ink">{row.projectId}</td>
                      <td className="font-mono">{row.requests.toLocaleString()}</td>
                      <td className="w-28">
                        <UsageBar value={row.requests} max={maxRequests} tone="cyan" />
                      </td>
                      <td className="font-mono">{row.tokens.toLocaleString()}</td>
                      <td className="font-mono">{row.avgLatencyMs} ms</td>
                      <td>
                        <span className={`pill ${row.errors > 0 ? "bad" : "ok"}`}>{row.errors}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </BentoCard>

        <BentoCard
          colSpan="col-span-12 xl:col-span-4"
          tone={gpu?.available ? "emerald" : "amber"}
          title="GPU / VRAM"
          subtitle="Self-reported telemetry from GPU workers"
          badge={gpu?.available ? "reported" : "unavailable"}
          badgeTone={gpu?.available ? "emerald" : "amber"}
          icon={<Cpu size={17} />}
        >
          <p className="hint mt-0">{gpu?.detail || "Loading GPU status…"}</p>
          {gpu && !gpu.available ? (
            <>
              <p className="hint">
                A worker fills this with <code>POST {gpu.reportPath}</code>. Same idea as{" "}
                <code>POST /v1/train/workers/report</code>: the host does not invent NVIDIA metrics.
              </p>
              <div className="snippet-label">Report shape</div>
              <div className="pre">{JSON.stringify(gpu.reportShape, null, 2)}</div>
            </>
          ) : null}
          {gpu?.workers?.length ? (
            <div className="flex flex-col gap-3">
              {gpu.workers.map((worker) => {
                const used = worker.gpu?.memoryUsedMb ?? 0;
                const total = worker.gpu?.memoryTotalMb ?? 0;
                return (
                  <div
                    key={worker.workerId}
                    className="rounded-xl border border-line bg-paper/60 p-3 flex flex-col gap-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <strong className="text-xs font-mono text-ink">{worker.workerId}</strong>
                      <span className="pill ok">
                        {worker.gpu?.utilization != null ? `${worker.gpu.utilization}%` : "online"}
                      </span>
                    </div>
                    <div className="text-xs text-muted">{worker.gpu?.name || "GPU"}</div>
                    {total > 0 ? (
                      <>
                        <UsageBar value={used} max={total} tone="emerald" label={`${used}/${total} MB`} />
                        <div className="flex justify-between font-mono text-[11px] text-muted">
                          <span>{used} MB used</span>
                          <span>{total} MB total</span>
                        </div>
                      </>
                    ) : null}
                    {worker.detail ? <div className="meta">{worker.detail}</div> : null}
                    <div className="meta">{worker.reportedAt || "—"}</div>
                  </div>
                );
              })}
            </div>
          ) : null}
        </BentoCard>
      </BentoGrid>
    </>
  );
}
