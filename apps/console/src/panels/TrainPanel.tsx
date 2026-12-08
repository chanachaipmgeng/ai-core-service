import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AnnotateRoundTrip } from "../components/AnnotateRoundTrip";
import { EpochChart } from "../components/EpochChart";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

type TrainPoint = { epoch: number; loss?: number | null; accuracy?: number | null };

type TrainJob = {
  jobId: string;
  status: string;
  modelKey?: string | null;
  epochs?: number | null;
  imgsz?: number | null;
  notes?: string | null;
  metrics?: Record<string, unknown> | null;
  error?: string | null;
  logs?: string[] | null;
  history?: TrainPoint[] | null;
  attempts?: number | null;
  maxAttempts?: number | null;
  resumedFrom?: string | null;
  createdAt?: string | null;
  updatedAt?: string | null;
};

type GpuStatus = {
  name?: string | null;
  utilization?: number | null;
  memoryUsedMb?: number | null;
  memoryTotalMb?: number | null;
};

type TrainWorker = {
  workerId: string;
  status: string;
  backend?: string | null;
  currentJobId?: string | null;
  gpu?: GpuStatus | null;
  reportedAt?: string | null;
  detail?: string | null;
};

type WorkersBody = {
  available: boolean;
  detail: string;
  queuedJobs?: number;
  runningJobs?: number;
  workers: TrainWorker[];
};

export function TrainPanel() {
  const { settings } = useSettings();
  const [jobs, setJobs] = useState<TrainJob[]>([]);
  const [workers, setWorkers] = useState<WorkersBody | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [modelKey, setModelKey] = useState("ppe-yolo");
  const [epochs, setEpochs] = useState(1);
  const [imgsz, setImgsz] = useState(640);
  const [datasetUri, setDatasetUri] = useState("s3://demo/datasets/ppe");
  const [datasetId, setDatasetId] = useState("");
  const [notes, setNotes] = useState("console live lab");
  const [autoPoll, setAutoPoll] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const [body, workerBody] = await Promise.all([
        apiJson<{ items: TrainJob[] }>(settings, "registry", "/v1/train/jobs"),
        apiJson<WorkersBody>(settings, "registry", "/v1/train/workers"),
      ]);
      setJobs(body.items || []);
      setWorkers(workerBody);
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
      const body = JSON.parse(text) as { datasetUri?: string; datasetId?: string };
      if (body.datasetUri) setDatasetUri(body.datasetUri);
      if (body.datasetId) setDatasetId(body.datasetId);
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

  async function resumeJob(jobId: string) {
    setBusy(true);
    setErr("");
    try {
      await apiJson(settings, "registry", `/v1/train/jobs/${encodeURIComponent(jobId)}/resume`, {
        method: "POST",
      });
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  const selected = jobs.find((job) => job.jobId === selectedId) || null;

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
        subtitle="Queue, loss/accuracy, logs, and worker status for /v1/train/jobs. GPU numbers stay empty until a worker reports them."
        actions={
          <Link className="btn secondary" to="/registry">
            Open Registry
          </Link>
        }
      />
      <PanelProjectField id="train-project" />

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
              <code>GET /v1/datasets/{"{id}"}/export</code> and <code>POST …/import</code> — round trip to an
              external annotate editor; the URI stays the same
            </li>
            <li>
              <code>POST /v1/train/jobs</code> — queue stub or ultralytics run
            </li>
            <li>
              <code>GET /v1/train/jobs</code> — queue, logs, and epoch history
            </li>
            <li>
              <code>GET /v1/train/workers</code> — local queue plus GPU fields when a worker POSTs{" "}
              <code>/v1/train/workers/report</code>
            </li>
          </ul>
          <p className="hint" style={{ marginTop: "0.75rem" }}>
            Stub completes in about a second with a synthetic loss/accuracy curve. Ultralytics fills history from
            results.csv when that file exists. Labels are made in an external editor (CVAT, Label Studio), not in core.
          </p>
        </div>
      </div>

      <AnnotateRoundTrip
        settings={settings}
        datasetId={datasetId}
        onDatasetId={setDatasetId}
        onUri={setDatasetUri}
      />

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Workers</h2>
        {workers ? (
          <>
            <p className="hint">
              <span className={`pill ${workers.available ? "ok" : "warn"}`}>
                {workers.available ? "gpu reported" : "gpu unavailable"}
              </span>{" "}
              queued {workers.queuedJobs ?? 0} · running {workers.runningJobs ?? 0}
            </p>
            <p className="hint">{workers.detail}</p>
            <div className="job-list" style={{ marginTop: "0.75rem" }}>
              {workers.workers.map((worker) => (
                <div className="job-row" key={worker.workerId}>
                  <div>
                    <div className="row" style={{ gap: "0.45rem", alignItems: "center" }}>
                      <span className={`pill ${worker.status === "busy" ? "warn" : worker.status === "offline" ? "bad" : "ok"}`}>
                        {worker.status}
                      </span>
                      <strong>{worker.workerId}</strong>
                      <span className="meta">{worker.backend || "—"}</span>
                    </div>
                    <div className="meta" style={{ marginTop: "0.35rem" }}>
                      job {worker.currentJobId || "—"}
                      {worker.gpu
                        ? ` · ${worker.gpu.name || "gpu"} util ${worker.gpu.utilization ?? "—"}% · mem ${worker.gpu.memoryUsedMb ?? "—"}/${worker.gpu.memoryTotalMb ?? "—"} MB`
                        : " · gpu —"}
                    </div>
                    {worker.detail ? <p className="hint">{worker.detail}</p> : null}
                  </div>
                </div>
              ))}
            </div>
          </>
        ) : (
          <p className="hint">Worker status loads with the job list.</p>
        )}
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
                    {(j.attempts ?? 1) > 1 ? ` · attempt ${j.attempts}/${j.maxAttempts ?? "?"}` : ""}
                    {j.resumedFrom ? " · resumed from last.pt" : ""}
                    {j.notes ? ` · ${j.notes}` : ""}
                    {j.updatedAt ? ` · ${j.updatedAt}` : ""}
                  </div>
                  {j.metrics ? <div className="pre" style={{ marginTop: "0.5rem" }}>{JSON.stringify(j.metrics)}</div> : null}
                  {j.error ? <p className="error">{j.error}</p> : null}
                </div>
                <div className="row">
                  <button className="btn secondary" type="button" onClick={() => setSelectedId(j.jobId)}>
                    {selectedId === j.jobId ? "Selected" : "Details"}
                  </button>
                  {j.status === "queued" || j.status === "running" ? (
                    <button className="btn secondary" type="button" disabled={busy} onClick={() => void cancelJob(j.jobId)}>
                      Cancel
                    </button>
                  ) : null}
                  {j.status === "failed" || j.status === "cancelled" ? (
                    <button
                      className="btn secondary"
                      type="button"
                      disabled={busy}
                      title="Queue again as a new attempt; continues from last.pt when one exists"
                      onClick={() => void resumeJob(j.jobId)}
                    >
                      Resume
                    </button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {selected ? (
        <div className="card" style={{ marginTop: "1rem" }}>
          <h2>
            {selected.modelKey || "job"} · {selected.jobId}
          </h2>
          <EpochChart points={selected.history || []} />
          <h2 style={{ marginTop: "0.9rem" }}>Logs</h2>
          <div className="pre">{(selected.logs || []).join("\n") || "No log lines yet."}</div>
        </div>
      ) : null}
    </>
  );
}
