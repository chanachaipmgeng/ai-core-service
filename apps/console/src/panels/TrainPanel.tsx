import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { useSettings } from "../state/SettingsContext";

type TrainJob = {
  jobId: string;
  status: string;
  modelKey?: string | null;
  epochs?: number | null;
  imgsz?: number | null;
  notes?: string | null;
  metrics?: Record<string, unknown> | null;
  error?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
};

export function TrainPanel() {
  const { settings } = useSettings();
  const [jobs, setJobs] = useState<TrainJob[]>([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [modelKey, setModelKey] = useState("ppe-yolo");
  const [epochs, setEpochs] = useState(1);
  const [imgsz, setImgsz] = useState(640);
  const [datasetUri, setDatasetUri] = useState("s3://demo/datasets/ppe");
  const [notes, setNotes] = useState("console live lab");
  const [autoPoll, setAutoPoll] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const body = await apiJson<{ items: TrainJob[] }>(settings, "registry", "/v1/train/jobs");
      setJobs(body.items || []);
      setErr("");
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    }
  }, [settings]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!autoPoll) return;
    const id = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(id);
  }, [autoPoll, refresh]);

  async function stageDataset(file: File | null) {
    if (!file) return;
    setBusy(true);
    setErr("");
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      const res = await apiFetch(settings, "registry", "/v1/datasets/stage", {
        method: "POST",
        body: form,
      });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`stage ${res.status}`, res.status, text);
      const body = JSON.parse(text) as { datasetUri?: string };
      if (body.datasetUri) setDatasetUri(body.datasetUri);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function createJob() {
    setBusy(true);
    setErr("");
    try {
      await apiJson(settings, "registry", "/v1/train/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          modelKey,
          epochs,
          imgsz,
          datasetUri: datasetUri || null,
          notes,
        }),
      });
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function cancelJob(jobId: string) {
    setBusy(true);
    setErr("");
    try {
      await apiJson(settings, "registry", `/v1/train/jobs/${encodeURIComponent(jobId)}/cancel`, {
        method: "POST",
      });
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  function statusClass(s: string) {
    if (s === "completed") return "ok";
    if (s === "failed" || s === "cancelled") return "bad";
    if (s === "running" || s === "queued") return "warn";
    return "";
  }

  return (
    <>
      <PageHeader
        title="Train lab"
        subtitle="Stage a zip → datasetUri → /v1/train/jobs (stub|ultralytics). IVAP can dual-path via AI_CORE_REGISTRY_URL; Postgres stays job SoT."
        actions={
          <Link className="btn secondary" to="/registry">
            Open Registry
          </Link>
        }
      />

      <div className="grid cols-2">
        <div className="card">
          <h2>New training job</h2>
          <div className="field">
            <label>modelKey</label>
            <input value={modelKey} onChange={(e) => setModelKey(e.target.value)} />
          </div>
          <div className="row">
            <div className="field" style={{ flex: 1 }}>
              <label>epochs</label>
              <input
                type="number"
                min={1}
                max={100}
                value={epochs}
                onChange={(e) => setEpochs(Number(e.target.value) || 1)}
              />
            </div>
            <div className="field" style={{ flex: 1 }}>
              <label>imgsz</label>
              <input
                type="number"
                min={320}
                max={1280}
                step={32}
                value={imgsz}
                onChange={(e) => setImgsz(Number(e.target.value) || 640)}
              />
            </div>
          </div>
          <div className="field">
            <label>datasetUri</label>
            <input value={datasetUri} onChange={(e) => setDatasetUri(e.target.value)} />
          </div>
          <div className="field">
            <label>notes</label>
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
          <div className="row">
            <label className="btn secondary">
              Stage zip → URI
              <input
                type="file"
                accept=".zip,application/zip"
                hidden
                disabled={busy}
                onChange={(e) => void stageDataset(e.target.files?.[0] || null)}
              />
            </label>
            <button className="btn" type="button" disabled={busy} onClick={() => void createJob()}>
              Start job
            </button>
            <label className="chip-toggle">
              <input type="checkbox" checked={autoPoll} onChange={(e) => setAutoPoll(e.target.checked)} /> Auto-poll 2s
            </label>
            <button className="btn secondary" type="button" onClick={() => void refresh()}>
              Refresh now
            </button>
          </div>
        </div>

        <div className="card">
          <h2>What this exercises</h2>
          <ul className="lab-list">
            <li>
              <code>POST /v1/datasets/stage</code> — thin zip → pullable <code>datasetUri</code>
            </li>
            <li>
              <code>POST /v1/train/jobs</code> — queue stub or ultralytics run
            </li>
            <li>
              <code>GET /v1/train/jobs</code> — list + metrics when complete
            </li>
            <li>
              Product dual-path: <code>AI_CORE_MGMT_URL</code> / <code>AI_CORE_REGISTRY_URL</code> (IVAP train worker stays SoT until pointed here)
            </li>
          </ul>
          <p className="hint" style={{ marginTop: "0.75rem" }}>
            Stub completes in ~1–2s with fake metrics. Ultralytics needs GPU image + staged dataset. No annotate CMS in core.
          </p>
        </div>
      </div>

      {err ? <p className="error">{err}</p> : null}

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Jobs ({jobs.length})</h2>
        {jobs.length === 0 ? (
          <p className="hint">No jobs yet — start one on the left.</p>
        ) : (
          <div className="job-list">
            {jobs.map((j) => (
              <div className="job-row" key={j.jobId}>
                <div>
                  <div className="row" style={{ gap: "0.5rem", alignItems: "center" }}>
                    <span className={`pill ${statusClass(j.status)}`}>{j.status}</span>
                    <strong>{j.modelKey || "—"}</strong>
                    <span className="meta">{j.jobId}</span>
                  </div>
                  <div className="meta" style={{ marginTop: "0.35rem" }}>
                    epochs={j.epochs ?? "?"} · imgsz={j.imgsz ?? "?"}
                    {j.notes ? ` · ${j.notes}` : ""}
                    {j.updatedAt ? ` · ${j.updatedAt}` : ""}
                  </div>
                  {j.metrics ? <div className="pre" style={{ marginTop: "0.5rem" }}>{JSON.stringify(j.metrics)}</div> : null}
                  {j.error ? <p className="error">{j.error}</p> : null}
                </div>
                {j.status === "queued" || j.status === "running" ? (
                  <button className="btn secondary" type="button" disabled={busy} onClick={() => void cancelJob(j.jobId)}>
                    Cancel
                  </button>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
