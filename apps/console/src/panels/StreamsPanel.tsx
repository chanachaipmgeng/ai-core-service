import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CopyCode } from "../components/CopyCode";
import { CoreJobView } from "../components/CoreJobView";
import { PageHeader } from "../components/PageHeader";
import {
  JOB_WATCH_STORAGE_KEY,
  STREAM_KINDS,
  SURFACE_NOTES,
  followJob,
  readWatchedJobIds,
  rememberJobId,
  streamSourceBody,
  type CoreJob,
  type StreamKind,
  type StreamSource,
} from "../services/core";
import { explain, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

function remember(id: string) {
  const current = readWatchedJobIds(sessionStorage.getItem(JOB_WATCH_STORAGE_KEY));
  sessionStorage.setItem(JOB_WATCH_STORAGE_KEY, JSON.stringify(rememberJobId(current, id)));
}

export function StreamsPanel() {
  const { settings } = useSettings();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<StreamKind>("rtsp");
  const [url, setUrl] = useState("");
  const [sources, setSources] = useState<StreamSource[]>([]);
  const [ingest, setIngest] = useState<boolean | null>(null);
  const [projectId, setProjectId] = useState("");
  const [job, setJob] = useState<CoreJob | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const body = await mgmtJson<{ project_id: string; ingest: boolean; sources: StreamSource[] }>(
      settings,
      "/v1/core/stream/sources",
    );
    setSources(body.sources || []);
    setIngest(body.ingest);
    setProjectId(body.project_id || "");
  }, [settings]);

  useEffect(() => {
    void load().catch((error) => setErr(explain(error)));
  }, [load]);

  const createBody = useMemo(() => {
    try {
      return streamSourceBody(name, kind, url);
    } catch {
      return null;
    }
  }, [kind, name, url]);

  async function register() {
    setBusy(true);
    setErr("");
    try {
      await mgmtJson(settings, "/v1/core/stream/sources", {
        method: "POST",
        body: JSON.stringify(streamSourceBody(name, kind, url)),
      });
      setName("");
      setUrl("");
      await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function recordStatus(sourceId: string) {
    setBusy(true);
    setErr("");
    try {
      const accepted = await mgmtJson<CoreJob>(settings, `/v1/core/stream/sources/${encodeURIComponent(sourceId)}/jobs`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      remember(accepted.job_id);
      setJob(accepted);
      await followJob(
        (id) => mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(id)}`),
        accepted.job_id,
        setJob,
      );
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const calls: SnippetCall[] = [
    {
      id: "stream-register",
      label: "Register source",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/stream/sources",
      json: createBody ?? { name: name || "gate", kind, url: url || "rtsp://camera.example/live" },
    },
  ];

  return (
    <>
      <PageHeader
        title="Streams"
        subtitle={`Registration for this key${projectId ? ` · ${projectId}` : ""}. ingest is ${ingest === null ? "…" : String(ingest)}.`}
        actions={
          <button className="btn" type="button" disabled={busy} onClick={() => void load().catch((error) => setErr(explain(error)))}>
            Refresh
          </button>
        }
      />
      <p className="hint">{SURFACE_NOTES.stream}</p>
      <PanelProjectField id="stream-project" />
      {err ? <p className="error">{err}</p> : null}
      <div className="card">
        <h2>Register</h2>
        <div className="grid cols-3">
          <div className="field">
            <label htmlFor="stream-name">Name</label>
            <input id="stream-name" value={name} onChange={(event) => setName(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="stream-kind">Kind</label>
            <select id="stream-kind" value={kind} onChange={(event) => setKind(event.target.value as StreamKind)}>
              {STREAM_KINDS.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="stream-url">URL</label>
            <input
              id="stream-url"
              value={url}
              placeholder={kind === "rtsp" ? "rtsp://camera.example/live" : "https://…"}
              onChange={(event) => setUrl(event.target.value)}
            />
          </div>
        </div>
        <button className="btn" type="button" disabled={busy} onClick={() => void register()}>
          Register
        </button>
      </div>
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Sources</h2>
        {sources.length === 0 ? <p className="hint">No sources for this project. The list lives in the BFF process.</p> : null}
        {sources.length > 0 ? (
          <table className="ops-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Kind</th>
                <th>Ingest</th>
                <th>Live</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {sources.map((source) => (
                <tr key={source.source_id}>
                  <td>
                    {source.name}
                    <div className="meta">{source.url}</div>
                  </td>
                  <td>{source.kind}</td>
                  <td>
                    <span className={`pill ${source.ingest ? "ok" : "warn"}`}>{String(source.ingest)}</span>
                  </td>
                  <td>{String(source.live)}</td>
                  <td>
                    <button className="btn secondary" type="button" disabled={busy} onClick={() => void recordStatus(source.source_id)}>
                      Record status
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        <p className="hint">
          Record status queues a job with executor stub and engine null. Poll it here or on <Link to="/jobs">Jobs</Link>.
        </p>
        <CoreJobView job={job} />
      </div>
      <CopyCode hint="The sample registers the URL in the form. It does not open the stream." calls={calls} />
    </>
  );
}
