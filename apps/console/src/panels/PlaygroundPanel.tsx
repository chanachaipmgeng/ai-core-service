import { useState } from "react";
import { Link } from "react-router-dom";
import { LabHistory } from "../components/LabHistory";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { rememberLab } from "../services/history";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

/** 1×1 PNG so image smoke does not need a camera. */
const TINY_PNG_B64 =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";

export function PlaygroundPanel() {
  const { settings } = useSettings();
  const [prompt, setPrompt] = useState("Reply with one sentence an operator can compare later.");
  const [modelId, setModelId] = useState("");
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const [saved, setSaved] = useState(true);

  async function note(
    lab: "gateway" | "vision",
    action: string,
    ok: boolean,
    summary: string,
    requestPreview: string,
    responsePreview: string,
  ) {
    const wrote = await rememberLab(settings, {
      lab,
      action,
      ok,
      summary,
      requestPreview,
      responsePreview,
    });
    setSaved(wrote);
    setTick((n) => n + 1);
  }

  async function runPrompt() {
    setBusy(true);
    setErr("");
    try {
      const body = await apiJson<{ text?: string; model?: string; provider?: string }>(
        settings,
        "gateway",
        "/v1/llm/generate",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            messages: [{ role: "user", content: prompt }],
            mode: "light",
            maxOutputTokens: 256,
          }),
        },
      );
      const text = JSON.stringify(body, null, 2);
      setOut(text);
      await note("gateway", "generate", true, body.text || "(empty)", prompt, text);
    } catch (e) {
      const message = e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
      setErr(message);
      await note("gateway", "generate", false, message.slice(0, 180), prompt, message);
    } finally {
      setBusy(false);
    }
  }

  async function runImage(file: File | null) {
    setBusy(true);
    setErr("");
    try {
      let res: Response;
      const label = file ? `${file.name} (${file.size} B)` : "1x1 png";
      if (file) {
        const form = new FormData();
        form.append("file", file, file.name);
        if (modelId.trim()) form.append("modelId", modelId.trim());
        res = await apiFetch(settings, "vision", "/v1/vision/detect", { method: "POST", body: form });
      } else {
        res = await apiFetch(settings, "vision", "/v1/vision/detect", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            imageBase64: TINY_PNG_B64,
            modelId: modelId.trim() || undefined,
            confidence: 0.01,
          }),
        });
      }
      const text = await res.text();
      if (!res.ok) throw new ApiError(`detect ${res.status}`, res.status, text);
      setOut(text);
      let count = 0;
      try {
        count = (JSON.parse(text) as { detections?: unknown[] }).detections?.length || 0;
      } catch {
        count = 0;
      }
      await note("vision", "detect", true, `${label} → ${count} detections`, label, text);
    } catch (e) {
      const message = e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
      setErr(message);
      await note("vision", "detect", false, message.slice(0, 180), file?.name || "1x1 png", message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Playground"
        subtitle="One place to fire a prompt or a test image and keep the run so you can compare it later."
      />
      <p className="hint" style={{ marginBottom: "1rem" }}>
        Face quality and liveness stay on the <Link to="/face">Face lab</Link>. Voice converse stays on{" "}
        <Link to="/gateway">Voice / LLM</Link>. This page stores the shared history.
      </p>
      <PanelProjectField id="play-project" />
      <div className="grid cols-2">
        <div className="card">
          <h2>Prompt</h2>
          <div className="field">
            <label htmlFor="play-prompt">Text</label>
            <textarea id="play-prompt" rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          </div>
          <button className="btn" type="button" disabled={busy || !prompt.trim()} onClick={() => void runPrompt()}>
            Generate
          </button>
        </div>
        <div className="card">
          <h2>Test image</h2>
          <div className="field">
            <label htmlFor="play-model">modelId (optional)</label>
            <input id="play-model" value={modelId} onChange={(e) => setModelId(e.target.value)} />
          </div>
          <div className="row">
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void runImage(null)}>
              Detect tiny PNG
            </button>
            <label className="btn">
              Upload & detect
              <input
                type="file"
                accept="image/*"
                hidden
                disabled={busy}
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) void runImage(file);
                }}
              />
            </label>
          </div>
        </div>
      </div>
      {saved ? null : (
        <p className="error">History was not saved. Registry must be reachable for ops history.</p>
      )}
      {err ? <p className="error">{err}</p> : null}
      {out ? (
        <div className="card" style={{ marginTop: "1rem" }}>
          <h2>Last response</h2>
          <div className="pre">{out}</div>
        </div>
      ) : null}
      <LabHistory tick={tick} />
    </>
  );
}
