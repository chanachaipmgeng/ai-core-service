import { useCallback, useEffect, useRef, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import {
  explain,
  mgmtJson,
  SERVICE_SCOPES,
  type KeyRow,
  type ProjectRow,
  type ServiceScope,
} from "../services/ops";
import { useActiveProjectId } from "../shell/ActiveProject";
import { fillPanelProject } from "../shell/panelProject";
import { useSettings } from "../state/SettingsContext";

const EMPTY_SCOPES = (): Record<ServiceScope, boolean> =>
  SERVICE_SCOPES.reduce(
    (acc, scope) => {
      acc[scope] = true;
      return acc;
    },
    {} as Record<ServiceScope, boolean>,
  );

export function ProjectsPanel() {
  const { settings } = useSettings();
  const shellProjectId = useActiveProjectId();
  const shellRef = useRef(shellProjectId);
  shellRef.current = shellProjectId;
  const projectsRef = useRef<ProjectRow[]>([]);
  const [projects, setProjects] = useState<ProjectRow[]>([]);
  const [note, setNote] = useState("");
  const [selected, setSelected] = useState("");
  const [keys, setKeys] = useState<KeyRow[]>([]);
  const [projectId, setProjectId] = useState("");
  const [name, setName] = useState("");
  const [createRate, setCreateRate] = useState(600);
  const [createQuota, setCreateQuota] = useState(1_000_000);
  const [rate, setRate] = useState(600);
  const [quota, setQuota] = useState(1_000_000);
  const [keyName, setKeyName] = useState("lab");
  const [scopes, setScopes] = useState(EMPTY_SCOPES);
  const [revealed, setRevealed] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const current = projects.find((row) => row.projectId === selected) ?? null;

  const loadKeys = useCallback(
    async (project: string) => {
      if (!project) {
        setKeys([]);
        return;
      }
      const body = await mgmtJson<{ items: KeyRow[] }>(settings, `/v1/mgmt/projects/${project}/keys`);
      setKeys(body.items || []);
    },
    [settings],
  );

  const load = useCallback(async () => {
    setErr("");
    const body = await mgmtJson<{ items: ProjectRow[]; note?: string }>(settings, "/v1/mgmt/projects");
    const items = body.items || [];
    setProjects(items);
    projectsRef.current = items;
    setNote(body.note || "");
    setSelected((prev) => {
      if (prev && items.some((row) => row.projectId === prev)) return prev;
      const filled = fillPanelProject(shellRef.current, "");
      if (filled && items.some((row) => row.projectId === filled)) return filled;
      return items[0]?.projectId || "";
    });
  }, [settings]);

  useEffect(() => {
    void load().catch((error) => setErr(explain(error)));
  }, [load]);

  useEffect(() => {
    const next = fillPanelProject(shellProjectId, "");
    if (!next) return;
    setSelected((prev) => {
      const list = projectsRef.current;
      if (list.length > 0 && !list.some((row) => row.projectId === next)) return prev;
      return next;
    });
  }, [shellProjectId]);

  useEffect(() => {
    void loadKeys(selected).catch((error) => setErr(explain(error)));
  }, [loadKeys, selected]);

  useEffect(() => {
    if (!current) return;
    setRate(current.rateLimitPerMin);
    setQuota(current.tokenQuota);
  }, [current]);

  async function createProject() {
    setBusy(true);
    setErr("");
    setRevealed("");
    try {
      const created = await mgmtJson<ProjectRow>(settings, "/v1/mgmt/projects", {
        method: "POST",
        body: JSON.stringify({
          projectId: projectId.trim(),
          name: name.trim(),
          rateLimitPerMin: Number(createRate),
          tokenQuota: Number(createQuota),
        }),
      });
      setProjectId("");
      setName("");
      setSelected(created.projectId);
      await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function saveLimits() {
    if (!current || current.source !== "store") return;
    setBusy(true);
    setErr("");
    try {
      await mgmtJson(settings, `/v1/mgmt/projects/${current.projectId}`, {
        method: "PATCH",
        body: JSON.stringify({ rateLimitPerMin: Number(rate), tokenQuota: Number(quota) }),
      });
      await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function issueKey() {
    if (!current || current.source !== "store") return;
    const chosen = SERVICE_SCOPES.filter((scope) => scopes[scope]);
    setBusy(true);
    setErr("");
    try {
      const issued = await mgmtJson<KeyRow>(settings, `/v1/mgmt/projects/${current.projectId}/keys`, {
        method: "POST",
        body: JSON.stringify({ name: keyName.trim() || "key", scopes: chosen }),
      });
      setRevealed(issued.key || "");
      await loadKeys(current.projectId);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function revoke(keyId: string) {
    if (!current) return;
    setBusy(true);
    setErr("");
    try {
      await mgmtJson(settings, `/v1/mgmt/projects/${current.projectId}/keys/${keyId}/revoke`, {
        method: "POST",
      });
      setRevealed("");
      await loadKeys(current.projectId);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Projects & API keys"
        subtitle="Create a project, set its rate limit and token budget, and issue a scoped key. The raw key is shown once."
      />
      {note ? <p className="hint">{note}</p> : null}
      {err ? <p className="error">{err}</p> : null}

      <div className="grid cols-2">
        <div className="card">
          <h2>New project</h2>
          <div className="field">
            <label htmlFor="project-id">Project id</label>
            <input
              id="project-id"
              value={projectId}
              onChange={(event) => setProjectId(event.target.value)}
              placeholder="acme"
              disabled={busy}
            />
          </div>
          <div className="field">
            <label htmlFor="project-name">Name</label>
            <input id="project-name" value={name} onChange={(event) => setName(event.target.value)} disabled={busy} />
          </div>
          <div className="field">
            <label htmlFor="project-rate">Rate limit (requests / minute)</label>
            <input
              id="project-rate"
              type="number"
              min={1}
              value={createRate}
              onChange={(event) => setCreateRate(Number(event.target.value))}
              disabled={busy}
            />
          </div>
          <div className="field">
            <label htmlFor="project-quota">Token budget</label>
            <input
              id="project-quota"
              type="number"
              min={1}
              value={createQuota}
              onChange={(event) => setCreateQuota(Number(event.target.value))}
              disabled={busy}
            />
          </div>
          <button className="btn" type="button" disabled={busy || !projectId.trim()} onClick={() => void createProject()}>
            Create project
          </button>
        </div>

        <div className="card">
          <h2>Limits</h2>
          {!current ? <p className="hint">Create a project to edit its rate limit and token budget.</p> : null}
          {current ? (
            <>
              <p className="meta">
                {current.projectId} · {current.source === "env" ? "environment" : "store"}
              </p>
              <div className="field">
                <label htmlFor="edit-rate">Rate limit (requests / minute)</label>
                <input
                  id="edit-rate"
                  type="number"
                  min={1}
                  value={rate}
                  onChange={(event) => setRate(Number(event.target.value))}
                  disabled={busy || current.source !== "store"}
                />
              </div>
              <div className="field">
                <label htmlFor="edit-quota">Token budget</label>
                <input
                  id="edit-quota"
                  type="number"
                  min={1}
                  value={quota}
                  onChange={(event) => setQuota(Number(event.target.value))}
                  disabled={busy || current.source !== "store"}
                />
              </div>
              {current.source === "store" ? (
                <button className="btn secondary" type="button" disabled={busy} onClick={() => void saveLimits()}>
                  Save limits
                </button>
              ) : (
                <p className="hint">This project comes from CORE_API_KEYS or PROJECT_API_KEYS. Restart to change it.</p>
              )}
            </>
          ) : null}
        </div>
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Projects</h2>
        {projects.length === 0 ? <p className="hint">No projects yet.</p> : null}
        {projects.length > 0 ? (
          <table className="ops-table">
            <thead>
              <tr>
                <th>Project</th>
                <th>Name</th>
                <th>Rate / min</th>
                <th>Token budget</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {projects.map((row) => (
                <tr key={row.projectId} onClick={() => setSelected(row.projectId)}>
                  <td>
                    <strong>{row.projectId}</strong>
                    {row.projectId === selected ? " · selected" : ""}
                  </td>
                  <td>{row.name}</td>
                  <td>{row.rateLimitPerMin}</td>
                  <td>{row.tokenQuota}</td>
                  <td>{row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Keys {current ? `· ${current.projectId}` : ""}</h2>
        <p className="hint">
          Scopes are the services this key may call through <code>/v1/core/*</code>. Train jobs need{" "}
          <code>registry</code>. RAG ingest needs <code>rag</code>. OCR, stream, guardrails, and inference
          routes need their own scopes. The server stores sha256 only.
        </p>
        {current?.source === "store" ? (
          <>
            <div className="field">
              <label htmlFor="key-name">Key name</label>
              <input id="key-name" value={keyName} onChange={(event) => setKeyName(event.target.value)} disabled={busy} />
            </div>
            <div className="check-row">
              {SERVICE_SCOPES.map((scope) => (
                <label key={scope}>
                  <input
                    type="checkbox"
                    checked={scopes[scope]}
                    onChange={(event) => setScopes((prev) => ({ ...prev, [scope]: event.target.checked }))}
                  />
                  {scope}
                </label>
              ))}
            </div>
            <button className="btn" type="button" disabled={busy} onClick={() => void issueKey()}>
              Issue key
            </button>
          </>
        ) : (
          <p className="hint">Issue a scoped key on a project created here. Environment keys stay in the process env.</p>
        )}
        {revealed ? (
          <div className="secret-once">
            <strong>Copy this key now.</strong>
            <div className="hint">It is not stored. A later list shows the hash and prefix only.</div>
            <code>{revealed}</code>
            <div className="row">
              <button
                className="btn secondary"
                type="button"
                onClick={() => void navigator.clipboard.writeText(revealed)}
              >
                Copy key
              </button>
              <button className="btn secondary" type="button" onClick={() => setRevealed("")}>
                Dismiss
              </button>
            </div>
          </div>
        ) : null}
        {keys.length === 0 ? <p className="hint">No keys for this project.</p> : null}
        {keys.length > 0 ? (
          <table className="ops-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Prefix / hash</th>
                <th>Scopes</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {keys.map((row) => (
                <tr key={row.keyId || row.keyHash}>
                  <td>
                    {row.name}
                    <div className="meta">{row.source || "store"}</div>
                  </td>
                  <td>
                    <div className="meta">{row.prefix ? `${row.prefix}…` : "env"}</div>
                    <div className="meta">{row.keyHash.slice(0, 16)}…</div>
                  </td>
                  <td>{row.scopes.join(", ")}</td>
                  <td>{row.revokedAt ? `revoked ${row.revokedAt}` : "active"}</td>
                  <td>
                    {row.source === "store" && row.keyId && !row.revokedAt ? (
                      <button className="btn secondary" type="button" disabled={busy} onClick={() => void revoke(row.keyId!)}>
                        Revoke
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
    </>
  );
}
