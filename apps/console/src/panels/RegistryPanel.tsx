import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { useSettings } from "../state/SettingsContext";

/** 1×1 PNG for smoke detect without a camera. */
const SMOKE_PNG_B64 =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";

type VersionRow = {
  version: string;
  stage?: string;
  isCurrent?: boolean;
  createdAt?: string | null;
  sha256?: string | null;
};

type ModelDetail = {
  modelKey: string;
  currentVersion: string;
  previousProductionVersion?: string | null;
  versions: VersionRow[];
};

type DeployBody = {
  version?: string;
  isCurrent?: boolean;
  materialized?: boolean;
  reloadNotified?: boolean;
  detail?: string | null;
  rolledBackFrom?: string | null;
};

type Comparison = {
  compareId: string;
  candidateVersion: string;
  baselineVersion: string;
  metric: string;
  tolerance: number;
  status: "queued" | "running" | "completed" | "failed";
  candidateScore?: number | null;
  baselineScore?: number | null;
  delta?: number | null;
  passed?: boolean | null;
  engine: string;
  synthetic?: boolean;
  error?: string | null;
  createdAt?: string | null;
};

function fmtScore(v: number | null | undefined) {
  return typeof v === "number" ? v.toFixed(4) : "—";
}

export function RegistryPanel() {
  const { settings } = useSettings();
  const [models, setModels] = useState("");
  const [jobs, setJobs] = useState("");
  const [detail, setDetail] = useState<ModelDetail | null>(null);
  const [err, setErr] = useState("");
  const [smokeOut, setSmokeOut] = useState("");
  const [busy, setBusy] = useState(false);
  const [modelKey, setModelKey] = useState("demo-model");
  const [version, setVersion] = useState("0.1.0");
  const [classList, setClassList] = useState("helmet,vest");
  const [trainNotes, setTrainNotes] = useState("console stub");
  const [compares, setCompares] = useState<Comparison[]>([]);
  const [compareData, setCompareData] = useState("");
  const [compareMetric, setCompareMetric] = useState("mAP50-95");
  const [compareTolerance, setCompareTolerance] = useState("0");

  const refresh = useCallback(async () => {
    setErr("");
    try {
      const [m, j] = await Promise.all([
        apiJson(settings, "registry", "/v1/models"),
        apiJson(settings, "registry", "/v1/train/jobs"),
      ]);
      setModels(JSON.stringify(m, null, 2));
      setJobs(JSON.stringify(j, null, 2));
      try {
        const d = await apiJson<ModelDetail>(
          settings,
          "registry",
          `/v1/models/${encodeURIComponent(modelKey)}`,
        );
        setDetail(d);
      } catch {
        setDetail(null);
      }
      try {
        const c = await apiJson<{ items: Comparison[] }>(
          settings,
          "registry",
          `/v1/models/${encodeURIComponent(modelKey)}/compare`,
        );
        setCompares(c.items || []);
      } catch {
        setCompares([]);
      }
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    }
  }, [settings, modelKey]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function visionSmoke(id: string) {
    try {
      await apiJson(settings, "vision", "/v1/vision/reload", { method: "POST" });
    } catch {
      /* optional when vision is down */
    }
    return apiJson(settings, "vision", "/v1/vision/detect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        imageBase64: SMOKE_PNG_B64,
        modelId: id,
        confidence: 0.01,
      }),
    });
  }

  async function register(file: File | null, activate = true) {
    setBusy(true);
    setErr("");
    try {
      const classes = classList
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      if (file) {
        const form = new FormData();
        form.append("modelKey", modelKey);
        form.append("version", version);
        form.append("activate", activate ? "true" : "false");
        form.append("classList", classes.join(","));
        form.append("framework", "ultralytics");
        form.append("task", "detect");
        form.append("file", file, file.name);
        const res = await apiFetch(settings, "registry", "/v1/models/register", {
          method: "POST",
          body: form,
        });
        const text = await res.text();
        if (!res.ok) throw new ApiError(`register ${res.status}`, res.status, text);
      } else {
        await apiJson(settings, "registry", "/v1/models/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            modelKey,
            version,
            activate,
            classList: classes,
            framework: "ultralytics",
            task: "detect",
            artifactBase64: btoa("console-demo-weights"),
          }),
        });
      }
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function activate() {
    setBusy(true);
    setErr("");
    try {
      await apiJson(
        settings,
        "registry",
        `/v1/models/${encodeURIComponent(modelKey)}/versions/${encodeURIComponent(version)}/activate`,
        { method: "POST" },
      );
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function promoteAndSmoke() {
    setBusy(true);
    setErr("");
    setSmokeOut("");
    try {
      const deploy = await apiJson<DeployBody>(
        settings,
        "registry",
        `/v1/models/${encodeURIComponent(modelKey)}/deploy`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ version, activate: true }),
        },
      );
      const detect = await visionSmoke(modelKey);
      setSmokeOut(
        JSON.stringify(
          {
            action: "promote",
            deploy,
            detect,
            note: "Staging version is now production. modelId for detect == registry modelKey.",
          },
          null,
          2,
        ),
      );
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function rollback() {
    setBusy(true);
    setErr("");
    setSmokeOut("");
    try {
      const rolled = await apiJson<DeployBody>(
        settings,
        "registry",
        `/v1/models/${encodeURIComponent(modelKey)}/rollback`,
        { method: "POST" },
      );
      const detect = await visionSmoke(modelKey);
      if (rolled.version) setVersion(rolled.version);
      setSmokeOut(
        JSON.stringify(
          {
            action: "rollback",
            rolled,
            detect,
            note: "Previous production artifact re-activated, vision reload requested, detect smoked.",
          },
          null,
          2,
        ),
      );
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function compare() {
    setBusy(true);
    setErr("");
    try {
      let row = await apiJson<Comparison>(
        settings,
        "registry",
        `/v1/models/${encodeURIComponent(modelKey)}/compare`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            candidate: version,
            metric: compareMetric,
            tolerance: Number(compareTolerance) || 0,
            ...(compareData.trim() ? { datasetUri: compareData.trim() } : {}),
          }),
        },
      );
      // Stub scores finish at once; a real YOLO val can take minutes. Poll for up to ~10 min.
      for (let i = 0; i < 600 && (row.status === "queued" || row.status === "running"); i += 1) {
        await new Promise((r) => setTimeout(r, i < 10 ? 200 : 1000));
        row = await apiJson<Comparison>(
          settings,
          "registry",
          `/v1/models/${encodeURIComponent(modelKey)}/compare/${encodeURIComponent(row.compareId)}`,
        );
      }
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function download() {
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch(
        settings,
        "registry",
        `/v1/models/${encodeURIComponent(modelKey)}/versions/${encodeURIComponent(version)}/artifact`,
      );
      if (!res.ok) throw new ApiError(`artifact ${res.status}`, res.status, await res.text());
      const blob = await res.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${modelKey}-${version}.bin`;
      a.click();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function createTrain() {
    setBusy(true);
    setErr("");
    try {
      await apiJson(settings, "registry", "/v1/train/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ modelKey, epochs: 1, notes: trainNotes }),
      });
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Registry"
        subtitle="Staging → production in one place. Promote & smoke materializes the selected version. Rollback restores the previous production artifact, reloads vision, and smokes detect."
      />
      <p className="hint" style={{ marginBottom: "1rem" }}>
        Prefer <Link to="/train">Train lab</Link> for the job queue, loss/accuracy, and worker status. A second rollback returns to the version you just left.
      </p>
      <div className="grid cols-2">
        <div className="card">
          <h2>Register / activate</h2>
          <div className="field">
            <label>modelKey</label>
            <input value={modelKey} onChange={(e) => setModelKey(e.target.value)} />
          </div>
          <div className="field">
            <label>version</label>
            <input value={version} onChange={(e) => setVersion(e.target.value)} />
          </div>
          <div className="field">
            <label>classList (comma)</label>
            <input value={classList} onChange={(e) => setClassList(e.target.value)} />
          </div>
          <div className="row">
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void register(null, false)}>
              Save staging
            </button>
            <button className="btn" type="button" disabled={busy} onClick={() => void register(null, true)}>
              Register as production
            </button>
            <label className="btn secondary">
              Register file
              <input
                type="file"
                hidden
                disabled={busy}
                onChange={(e) => void register(e.target.files?.[0] || null, false)}
              />
            </label>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void activate()}>
              Activate
            </button>
            <button className="btn" type="button" disabled={busy} onClick={() => void promoteAndSmoke()}>
              Promote &amp; smoke
            </button>
            <button className="btn warm" type="button" disabled={busy} onClick={() => void rollback()}>
              Rollback
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void download()}>
              Download artifact
            </button>
          </div>
          <p className="hint" style={{ marginTop: "0.75rem" }}>
            Save staging keeps the new bytes off production when a current version already exists. Promote &amp; smoke
            activates the version in the field, materializes it, reloads vision, and runs detect with modelId = modelKey.
          </p>
        </div>
        <div className="card">
          <h2>Train jobs</h2>
          <div className="field">
            <label>notes</label>
            <input value={trainNotes} onChange={(e) => setTrainNotes(e.target.value)} />
          </div>
          <div className="row">
            <button className="btn" type="button" disabled={busy} onClick={() => void createTrain()}>
              Create job
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void refresh()}>
              Refresh lists
            </button>
          </div>
        </div>
      </div>
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Versions · {modelKey}</h2>
        {detail ? (
          <p className="hint">
            Production {detail.currentVersion || "—"}
            {detail.previousProductionVersion
              ? ` · rollback target ${detail.previousProductionVersion}`
              : " · no previous production version yet"}
          </p>
        ) : (
          <p className="hint">This modelKey is not registered yet.</p>
        )}
        <div className="job-list" style={{ marginTop: "0.75rem" }}>
          {(detail?.versions || []).map((row) => (
            <button
              key={row.version}
              type="button"
              className={`job-row version-pick ${row.version === version ? "selected" : ""}`}
              onClick={() => setVersion(row.version)}
            >
              <div className="row" style={{ gap: "0.45rem", alignItems: "center" }}>
                <span className={`pill ${row.stage === "production" ? "ok" : "warn"}`}>
                  {row.stage || "staging"}
                </span>
                <strong>{row.version}</strong>
                {row.isCurrent ? <span className="pill ok">current</span> : null}
                <span className="meta">{row.createdAt || ""}</span>
              </div>
            </button>
          ))}
        </div>
      </div>
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Compare with production · {version}</h2>
        <p className="hint">
          Scores the version in the field and the current production on the same validation data (ADR-024). With
          REGISTRY_PROMOTE_GATE=compare, Activate and Promote return 409 until the latest comparison passed.
        </p>
        <div className="row">
          <div className="field">
            <label>datasetUri (YOLO data yaml)</label>
            <input
              value={compareData}
              placeholder="/data/datasets/val/data.yaml"
              onChange={(e) => setCompareData(e.target.value)}
            />
          </div>
          <div className="field">
            <label>metric</label>
            <select value={compareMetric} onChange={(e) => setCompareMetric(e.target.value)}>
              <option value="mAP50-95">mAP50-95</option>
              <option value="mAP50">mAP50</option>
            </select>
          </div>
          <div className="field">
            <label>tolerance</label>
            <input
              value={compareTolerance}
              inputMode="decimal"
              onChange={(e) => setCompareTolerance(e.target.value)}
            />
          </div>
        </div>
        <div className="row">
          <button
            className="btn"
            type="button"
            disabled={busy || !detail?.currentVersion || detail.currentVersion === version}
            onClick={() => void compare()}
          >
            Compare
          </button>
        </div>
        <div className="job-list" style={{ marginTop: "0.75rem" }}>
          {compares.length === 0 ? <p className="hint">No comparisons for this modelKey yet.</p> : null}
          {compares.map((c) => (
            <div key={c.compareId} className="job-row">
              <div className="row" style={{ gap: "0.45rem", alignItems: "center" }}>
                <span
                  className={`pill ${c.status !== "completed" ? (c.status === "failed" ? "bad" : "warn") : c.passed ? "ok" : "bad"}`}
                >
                  {c.status === "completed" ? (c.passed ? "passed" : "worse") : c.status}
                </span>
                <strong>
                  {c.candidateVersion} vs {c.baselineVersion}
                </strong>
                <span className="meta">
                  {c.metric} {fmtScore(c.candidateScore)} vs {fmtScore(c.baselineScore)} (Δ {fmtScore(c.delta)}, tol{" "}
                  {c.tolerance}) · {c.engine}
                  {c.synthetic ? " · synthetic" : ""}
                </span>
              </div>
              {c.error ? <div className="meta">{c.error}</div> : null}
            </div>
          ))}
        </div>
      </div>
      {err ? (
        <p className="error">
          {err.includes("promote_gated")
            ? "Promote gate: compare this version with production first (Compare card above).\n"
            : ""}
          {err}
        </p>
      ) : null}
      {smokeOut ? (
        <div className="card" style={{ marginTop: "1rem" }}>
          <h2>Promote &amp; smoke result</h2>
          <div className="pre">{smokeOut}</div>
        </div>
      ) : null}
      <div className="grid cols-2" style={{ marginTop: "1rem" }}>
        <div className="card">
          <h2>Models</h2>
          <div className="pre">{models || "—"}</div>
        </div>
        <div className="card">
          <h2>Jobs</h2>
          <div className="pre">{jobs || "—"}</div>
        </div>
      </div>
    </>
  );
}
