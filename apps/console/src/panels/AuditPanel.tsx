import { Fragment, useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw, ScrollText, Zap } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { BentoCard, BentoGrid, MetricRibbon } from "../components/bento";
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

  const okCount = rows.filter((r) => r.status >= 200 && r.status < 300).length;
  const errCount = rows.filter((r) => r.status >= 400 || Boolean(r.error)).length;
  const totalTokens = rows.reduce((sum, r) => sum + (r.tokens || 0), 0);

  return (
    <>
      <PageHeader
        eyebrow="REQUEST TRACEABILITY"
        tone="rose"
        title="Audit & request logs"
        subtitle="API calls through /v1/core/*, with input, output, and error. Filter by project id."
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
            id: "logged",
            label: "Logged Calls",
            value: rows.length,
            chip: "LAST 100",
            tone: "cyan",
            icon: <ScrollText size={16} />,
          },
          {
            id: "ok",
            label: "2xx Success",
            value: okCount,
            chip: rows.length ? `${Math.round((okCount / rows.length) * 100)}%` : "0%",
            tone: "emerald",
            icon: <CheckCircle2 size={16} />,
          },
          {
            id: "err",
            label: "Errors / Denied",
            value: errCount,
            chip: errCount > 0 ? "4XX / 5XX" : "NONE",
            tone: errCount > 0 ? "rose" : "slate",
            icon: <AlertTriangle size={16} />,
          },
          {
            id: "tok",
            label: "Tokens Logged",
            value: totalTokens.toLocaleString(),
            chip: "COST LEDGER",
            tone: "violet",
            icon: <Zap size={16} />,
          },
        ]}
      />

      <BentoGrid>
        <BentoCard
          colSpan="col-span-12"
          tone="cyan"
          title="Audit stream"
          subtitle="Click any row to inspect captured request input and response output"
          badge={`${rows.length} entries`}
          icon={<ScrollText size={17} />}
        >
          <div className="field max-w-sm">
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
            <div className="overflow-x-auto">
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
                  {rows.map((row) => {
                    const isErr = row.status >= 400 || Boolean(row.error);
                    return (
                      <Fragment key={row.id}>
                        <tr
                          className={open === row.id ? "is-selected" : ""}
                          onClick={() => setOpen((prev) => (prev === row.id ? "" : row.id))}
                        >
                          <td className="meta">{row.createdAt}</td>
                          <td className="font-semibold text-ink">{row.projectId}</td>
                          <td className="font-mono text-xs">
                            <span className="sv-bento-card__badge mr-1.5" data-tone="sky">
                              {row.method}
                            </span>
                            <span>{row.path}</span>
                          </td>
                          <td>
                            <span className={`pill ${isErr ? "bad" : "ok"}`}>{row.status}</span>
                          </td>
                          <td className="font-mono">{row.latencyMs} ms</td>
                          <td className="font-mono">{row.tokens}</td>
                          <td>{row.error || "—"}</td>
                        </tr>
                        {open === row.id ? (
                          <tr>
                            <td colSpan={7}>
                              <div className="grid cols-2">
                                <div>
                                  <div className="snippet-label">Input</div>
                                  <div className="pre">{row.input || "—"}</div>
                                </div>
                                <div>
                                  <div className="snippet-label">Output</div>
                                  <div className="pre">{row.output || "—"}</div>
                                </div>
                              </div>
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </BentoCard>
      </BentoGrid>
    </>
  );
}
