import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { useSettings } from "../state/SettingsContext";

/** 1×1 PNG for smoke detect without a camera. */
const SMOKE_PNG_B64 =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";

export function RegistryPanel() {
  const { settings } = useSettings();
  const [models, setModels] = useState("");
  const [jobs, setJobs] = useState("");
  const [err, setErr] = useState("");
  const [smokeOut, setSmokeOut] = useState("");
  const [busy, setBusy] = useState(false);
  const [modelKey, setModelKey] = useState("demo-model");
  const [version, setVersion] = useState("0.1.0");
  const [classList, setClassList] = useState("helmet,vest");
  const [trainNotes, setTrainNotes] = useState("console stub");

  const refresh = useCallback(async () => {
    setErr("");
    try {
      const [m, j] = await Promise.all([
        apiJson(settings, "registry", "/v1/models"),
        apiJson(settings, "registry", "/v1/train/jobs"),
      ]);
      setModels(JSON.stringify(m, null, 2));
      setJobs(JSON.stringify(j, null, 2));
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    }
  }, [settings]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function register(file: File | null) {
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
        form.append("activate", "true");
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
            activate: true,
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
      const deploy = await apiJson(
        settings,
        "registry",
        `/v1/models/${encodeURIComponent(modelKey)}/deploy`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ version, activate: true }),
        },
      );
      // Best-effort vision reload (shared volume / materialize)
      try {
        await apiJson(settings, "vision", "/v1/vision/reload", { method: "POST" });
      } catch {
        /* optional when vision down */
      }
      const detect = await apiJson(settings, "vision", "/v1/vision/detect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          imageBase64: SMOKE_PNG_B64,
          modelId: modelKey,
          confidence: 0.01,
        }),
      });
      setSmokeOut(
        JSON.stringify(
          {
            deploy,
            detect,
            note: "modelId for detect == registry modelKey after materialize",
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
        subtitle="Register → activate/deploy materializes weights for vision (modelId = modelKey). Interactive training lives in Train lab."
      />
      <p className="hint" style={{ marginBottom: "1rem" }}>
        Prefer <Link to="/train">Train lab</Link> for job create / poll / cancel + dataset stage. This panel keeps artifact register + promote &amp; smoke.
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
            <button className="btn" type="button" disabled={busy} onClick={() => void register(null)}>
              Register (demo bytes)
            </button>
            <label className="btn secondary">
              Register file
              <input
                type="file"
                hidden
                disabled={busy}
                onChange={(e) => void register(e.target.files?.[0] || null)}
              />
            </label>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void activate()}>
              Activate
            </button>
            <button className="btn" type="button" disabled={busy} onClick={() => void promoteAndSmoke()}>
              Promote &amp; smoke
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void download()}>
              Download artifact
            </button>
          </div>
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
      {err ? <p className="error">{err}</p> : null}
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
