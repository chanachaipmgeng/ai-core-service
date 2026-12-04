import { useCallback, useEffect, useRef, useState } from "react";
import { FolderKanban, Gauge, KeyRound, Plus, Shield, SlidersHorizontal } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { BentoCard, BentoGrid, MetricRibbon } from "../components/bento";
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

  const storeProjects = projects.filter((p) => p.source === "store").length;
  const activeKeyCount = keys.filter((k) => !k.revokedAt).length;

  return (
    <>
      <PageHeader
        eyebrow="IDENTITY & ACCESS GOVERNANCE"
        tone="cyan"
        title="Projects & API keys"
        subtitle="Create a project, set its rate limit and token budget, and issue a scoped key. The raw key is shown once."
      />

      {note ? <p className="hint mb-3">{note}</p> : null}
      {err ? <p className="error mb-4">{err}</p> : null}

      <MetricRibbon
        items={[
          {
            id: "total",
            label: "Registered Projects",
            value: projects.length,
            chip: `${storeProjects} STORE · ${projects.length - storeProjects} ENV`,
            tone: "cyan",
            icon: <FolderKanban size={16} />,
          },
          {
            id: "active-keys",
            label: "Active Keys",
            value: activeKeyCount,
            chip: current ? current.projectId : "NO SELECTION",
            tone: "emerald",
            icon: <KeyRound size={16} />,
          },
          {
            id: "rate",
            label: "Selected Rate Cap",
            value: current ? current.rateLimitPerMin : "—",
            unit: current ? "req/min" : undefined,
            chip: "SLIDING WINDOW",
            tone: "amber",
            icon: <Gauge size={16} />,
          },
          {
            id: "budget",
            label: "Token Budget",
            value: current ? current.tokenQuota.toLocaleString() : "—",
            chip: "SHA-256 SCOPED",
            tone: "violet",
            icon: <Shield size={16} />,
          },
        ]}
      />

      <BentoGrid>
        <BentoCard
          colSpan="col-span-12 xl:col-span-7"
          tone="cyan"
          title="Projects"
          subtitle="Click any row to inspect limits and manage scoped API keys"
          badge={`${projects.length} total`}
          icon={<FolderKanban size={17} />}
        >
          {projects.length === 0 ? (
            <p className="hint">No projects yet.</p>
          ) : (
            <div className="overflow-x-auto">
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
                    <tr
                      key={row.projectId}
                      className={row.projectId === selected ? "is-selected" : ""}
                      onClick={() => setSelected(row.projectId)}
                    >
                      <td>
                        <strong>{row.projectId}</strong>
                        {row.projectId === selected ? " · selected" : ""}
                      </td>
                      <td>{row.name}</td>
                      <td className="font-mono">{row.rateLimitPerMin}</td>
                      <td className="font-mono">{row.tokenQuota.toLocaleString()}</td>
                      <td>
                        <span className={`pill ${row.source === "store" ? "ok" : "warn"}`}>
                          {row.source}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </BentoCard>

        <div className="col-span-12 xl:col-span-5 flex flex-col gap-4">
          <BentoCard
            tone="amber"
            title="Limits"
            subtitle={current ? `${current.projectId} · ${current.source === "env" ? "environment" : "store"}` : undefined}
            icon={<SlidersHorizontal size={17} />}
            compact
          >
            {!current ? <p className="hint">Create a project to edit its rate limit and token budget.</p> : null}
            {current ? (
              <>
                <div className="grid cols-2">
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
          </BentoCard>

          <BentoCard
            tone="violet"
            title="New project"
            subtitle="Provision an isolated project quota and key namespace"
            icon={<Plus size={17} />}
            compact
          >
            <div className="grid cols-2">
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
            </div>
            <button className="btn" type="button" disabled={busy || !projectId.trim()} onClick={() => void createProject()}>
              Create project
            </button>
          </BentoCard>
        </div>

        <BentoCard
          colSpan="col-span-12"
          tone="emerald"
          title={`Keys ${current ? `· ${current.projectId}` : ""}`}
          subtitle="Scopes restrict which /v1/core/* services a key can reach; server stores SHA-256 hashes only"
          badge={`${activeKeyCount} active`}
          icon={<KeyRound size={17} />}
        >
          <p className="hint mt-0">
            Scopes are the services this key may call through <code>/v1/core/*</code>. Train jobs need{" "}
            <code>registry</code>. RAG ingest needs <code>rag</code>. OCR, stream, guardrails, and inference
            routes need their own scopes. The server stores sha256 only.
          </p>
          {current?.source === "store" ? (
            <>
              <div className="field max-w-sm">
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
          {keys.length === 0 ? <p className="hint mt-3">No keys for this project.</p> : null}
          {keys.length > 0 ? (
            <div className="overflow-x-auto mt-3">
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
                        <strong>{row.name}</strong>
                        <div className="meta">{row.source || "store"}</div>
                      </td>
                      <td>
                        <div className="meta">{row.prefix ? `${row.prefix}…` : "env"}</div>
                        <div className="meta">{row.keyHash.slice(0, 16)}…</div>
                      </td>
                      <td>
                        <div className="flex flex-wrap gap-1">
                          {row.scopes.map((sc) => (
                            <span key={sc} className="sv-bento-card__badge" data-tone="cyan">
                              {sc}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td>
                        <span className={`pill ${row.revokedAt ? "bad" : "ok"}`}>
                          {row.revokedAt ? `revoked ${row.revokedAt}` : "active"}
                        </span>
                      </td>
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
            </div>
          ) : null}
        </BentoCard>
      </BentoGrid>
    </>
  );
}
