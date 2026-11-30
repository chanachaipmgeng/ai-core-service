import { useCallback, useEffect, useState } from "react";
import { PageHeader } from "../components/PageHeader";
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

  return (
    <>
      <PageHeader
        title="Usage & GPU"
        subtitle="Requests, tokens, and average latency per project. GPU numbers appear only after a worker reports them."
        actions={
          <button className="btn" type="button" disabled={loading} onClick={() => void load()}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        }
      />
      {err ? <p className="error">{err}</p> : null}
      <div className="card">
        <div className="field">
          <label htmlFor="usage-project">Filter by project id</label>
          <input
            id="usage-project"
            value={projectId}
            onChange={(event) => setProjectId(event.target.value)}
            placeholder="all projects"
          />
        </div>
        {rows.length === 0 ? <p className="hint">No usage yet. Calls through /v1/core/* show up here.</p> : null}
        {rows.length > 0 ? (
          <table className="ops-table">
            <thead>
              <tr>
                <th>Project</th>
                <th>Requests</th>
                <th>Tokens</th>
                <th>Avg latency</th>
                <th>Errors</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.projectId}>
                  <td>{row.projectId}</td>
                  <td>{row.requests}</td>
                  <td>{row.tokens}</td>
                  <td>{row.avgLatencyMs} ms</td>
                  <td>{row.errors}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>
          GPU / VRAM{" "}
          <span className={`pill ${gpu?.available ? "ok" : "warn"}`}>{gpu?.available ? "reported" : "unavailable"}</span>
        </h2>
        <p className="hint">{gpu?.detail || "Loading GPU status…"}</p>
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
          <table className="ops-table">
            <thead>
              <tr>
                <th>Worker</th>
                <th>GPU</th>
                <th>Util %</th>
                <th>VRAM used</th>
                <th>VRAM total</th>
                <th>Reported</th>
              </tr>
            </thead>
            <tbody>
              {gpu.workers.map((worker) => (
                <tr key={worker.workerId}>
                  <td>
                    {worker.workerId}
                    {worker.detail ? <div className="meta">{worker.detail}</div> : null}
                  </td>
                  <td>{worker.gpu?.name || "—"}</td>
                  <td>{worker.gpu?.utilization ?? "—"}</td>
                  <td>{worker.gpu?.memoryUsedMb != null ? `${worker.gpu.memoryUsedMb} MB` : "—"}</td>
                  <td>{worker.gpu?.memoryTotalMb != null ? `${worker.gpu.memoryTotalMb} MB` : "—"}</td>
                  <td className="meta">{worker.reportedAt || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </>
  );
}
