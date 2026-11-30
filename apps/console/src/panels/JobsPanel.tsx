import { useCallback, useEffect, useMemo, useState } from "react";
import { CopyCode } from "../components/CopyCode";
import { CoreJobView } from "../components/CoreJobView";
import { PageHeader } from "../components/PageHeader";
import {
  CORE_JOB_TYPES,
  JOB_TYPE_NOTES,
  JOB_WATCH_STORAGE_KEY,
  SURFACE_NOTES,
  coreJobBody,
  followJob,
  readWatchedJobIds,
  rememberJobId,
  type CoreJob,
  type CoreJobType,
} from "../services/core";
import { explain, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

function loadIds(): string[] {
  if (typeof sessionStorage === "undefined") return [];
  return readWatchedJobIds(sessionStorage.getItem(JOB_WATCH_STORAGE_KEY));
}

function saveIds(ids: string[]) {
  sessionStorage.setItem(JOB_WATCH_STORAGE_KEY, JSON.stringify(ids));
}

export function JobsPanel() {
  const { settings } = useSettings();
  const [jobType, setJobType] = useState<CoreJobType>("ocr");
  const [payload, setPayload] = useState("{\n  \n}");
  const [webhook, setWebhook] = useState("");
  const [lookup, setLookup] = useState("");
  const [ids, setIds] = useState<string[]>(loadIds);
  const [jobs, setJobs] = useState<Record<string, CoreJob>>({});
  const [selected, setSelected] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const track = useCallback((id: string) => {
    setIds((current) => {
      const next = rememberJobId(current, id);
      saveIds(next);
      return next;
    });
    setSelected(id);
  }, []);

  const refreshOne = useCallback(
    async (id: string) => {
      const row = await mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(id)}`);
      setJobs((current) => ({ ...current, [id]: row }));
      return row;
    },
    [settings],
  );

  const refreshAll = useCallback(async () => {
    setErr("");
    const known = loadIds();
    setIds(known);
    const next: Record<string, CoreJob> = {};
    const problems: string[] = [];
    for (const id of known) {
      try {
        next[id] = await mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(id)}`);
      } catch (error) {
        problems.push(`${id}: ${explain(error)}`);
      }
    }
    setJobs(next);
    if (problems.length) setErr(problems.join(" "));
  }, [settings]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const body = useMemo(() => {
    try {
      return coreJobBody(jobType, payload, webhook);
    } catch {
      return null;
    }
  }, [jobType, payload, webhook]);

  async function submit() {
    setBusy(true);
    setErr("");
    try {
      const created = coreJobBody(jobType, payload, webhook);
      const accepted = await mgmtJson<CoreJob>(settings, "/v1/core/jobs", {
        method: "POST",
        body: JSON.stringify(created),
      });
      track(accepted.job_id);
      setJobs((current) => ({ ...current, [accepted.job_id]: accepted }));
      await followJob(refreshOne, accepted.job_id, (row) => {
        setJobs((current) => ({ ...current, [row.job_id]: row }));
      });
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function lookupJob() {
    const id = lookup.trim();
    if (!id) return;
    setBusy(true);
    setErr("");
    try {
      track(id);
      await refreshOne(id);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const calls: SnippetCall[] = [
    {
      id: "create-job",
      label: "Create job",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/jobs",
      json: body ?? { type: jobType, payload: {} },
    },
  ];

  const current = jobs[selected] ?? null;

  return (
    <>
      <PageHeader
        title="Jobs"
        subtitle="POST /v1/core/jobs returns job_id immediately. Poll GET /v1/core/jobs/{job_id} for this project."
        actions={
          <button className="btn" type="button" disabled={busy} onClick={() => void refreshAll()}>
            Refresh watched
          </button>
        }
      />
      <p className="hint">{SURFACE_NOTES.jobs}</p>
      <PanelProjectField id="jobs-project" />
      {err ? <p className="error">{err}</p> : null}
      <div className="grid cols-2">
        <div className="card">
          <h2>Submit</h2>
          <div className="field">
            <label htmlFor="job-type">Type</label>
            <select id="job-type" value={jobType} onChange={(event) => setJobType(event.target.value as CoreJobType)}>
              {CORE_JOB_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </select>
          </div>
          <p className="hint">{JOB_TYPE_NOTES[jobType]}</p>
          <div className="field">
            <label htmlFor="job-payload">Payload JSON</label>
            <textarea id="job-payload" rows={8} value={payload} onChange={(event) => setPayload(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="job-webhook">Webhook URL</label>
            <input
              id="job-webhook"
              value={webhook}
              placeholder="optional http(s) URL"
              onChange={(event) => setWebhook(event.target.value)}
            />
          </div>
          <button className="btn" type="button" disabled={busy} onClick={() => void submit()}>
            {busy ? "Working…" : "Enqueue"}
          </button>
        </div>
        <div className="card">
          <h2>Look up</h2>
          <div className="field">
            <label htmlFor="job-lookup">Job id</label>
            <input id="job-lookup" value={lookup} onChange={(event) => setLookup(event.target.value)} />
          </div>
          <button className="btn secondary" type="button" disabled={busy || !lookup.trim()} onClick={() => void lookupJob()}>
            Fetch
          </button>
          {ids.length === 0 ? <p className="hint">Watched ids stay in this browser tab.</p> : null}
          {ids.length > 0 ? (
            <table className="ops-table">
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Type</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {ids.map((id) => {
                  const row = jobs[id];
                  return (
                    <tr key={id} onClick={() => setSelected(id)} style={{ cursor: "pointer" }}>
                      <td>
                        <code>{id.slice(0, 8)}</code>
                      </td>
                      <td>{row?.type || "…"}</td>
                      <td>{row?.status || "…"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : null}
        </div>
      </div>
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Result</h2>
        <CoreJobView job={current} />
      </div>
      <CopyCode hint="The sample is the JSON currently in the form, sent to the management BFF." calls={calls} />
    </>
  );
}
