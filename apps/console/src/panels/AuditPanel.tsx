import { Fragment, useCallback, useEffect, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { explain, mgmtJson, type AuditRow } from "../services/ops";
import { usePanelProject } from "../shell/ActiveProject";
import { useSettings } from "../state/SettingsContext";

export function AuditPanel() {
  const { settings } = useSettings();
  const [projectId, setProjectId] = usePanelProject();
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [open, setOpen] = useState("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      const params = new URLSearchParams({ limit: "100" });
      if (projectId.trim()) params.set("project_id", projectId.trim());
      const body = await mgmtJson<{ items: AuditRow[] }>(settings, `/v1/mgmt/audit?${params.toString()}`);
      setRows(body.items || []);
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
        title="Audit & request logs"
        subtitle="API calls through /v1/core/*, with input, output, and error. Filter by project id."
        actions={
          <button className="btn" type="button" disabled={loading} onClick={() => void load()}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        }
      />
      {err ? <p className="error">{err}</p> : null}
      <div className="card">
        <div className="field">
          <label htmlFor="audit-project">Project id</label>
          <input
            id="audit-project"
            value={projectId}
            onChange={(event) => setProjectId(event.target.value)}
            placeholder="all projects"
          />
        </div>
        {rows.length === 0 ? <p className="hint">No calls recorded for this filter.</p> : null}
        {rows.length > 0 ? (
          <table className="ops-table">
            <thead>
              <tr>
                <th>When</th>
                <th>Project</th>
                <th>Call</th>
                <th>Status</th>
                <th>Latency</th>
                <th>Tokens</th>
                <th>Error</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <Fragment key={row.id}>
                  <tr onClick={() => setOpen((prev) => (prev === row.id ? "" : row.id))}>
                    <td className="meta">{row.createdAt}</td>
                    <td>{row.projectId}</td>
                    <td>
                      {row.method} {row.path}
                    </td>
                    <td>{row.status}</td>
                    <td>{row.latencyMs} ms</td>
                    <td>{row.tokens}</td>
                    <td>{row.error || "—"}</td>
                  </tr>
                  {open === row.id ? (
                    <tr>
                      <td colSpan={7}>
                        <div className="snippet-label">Input</div>
                        <div className="pre">{row.input || "—"}</div>
                        <div className="snippet-label">Output</div>
                        <div className="pre">{row.output || "—"}</div>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </>
  );
}
