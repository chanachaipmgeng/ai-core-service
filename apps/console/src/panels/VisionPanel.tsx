import { useRef, useState } from "react";
import { CameraCapture } from "../components/CameraCapture";
import { CopyCode } from "../components/CopyCode";
import { LabHistory } from "../components/LabHistory";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { rememberLab } from "../services/history";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { useSettings } from "../state/SettingsContext";

type Det = { bbox: number[]; confidence: number; label: string; classId: number };

export function VisionPanel() {
  const { settings } = useSettings();
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const imgRef = useRef<HTMLImageElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [modelId, setModelId] = useState("yolov8n");
  const [confidence, setConfidence] = useState(0.5);
  const [tick, setTick] = useState(0);

  async function listModels() {
    setBusy(true);
    setErr("");
    try {
      const body = await apiJson(settings, "vision", "/v1/vision/models");
      setOut(JSON.stringify(body, null, 2));
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  function drawDets(dets: Det[]) {
    const img = imgRef.current;
    const canvas = canvasRef.current;
    if (!img || !canvas) return;
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!img.complete || img.naturalWidth === 0) return;
    try {
      ctx.drawImage(img, 0, 0);
    } catch {
      return;
    }
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#e8a85a";
    ctx.fillStyle = "#e8a85a";
    ctx.font = "14px Sora, sans-serif";
    for (const d of dets) {
      const [x1, y1, x2, y2] = d.bbox;
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
      ctx.fillText(`${d.label} ${(d.confidence * 100).toFixed(0)}%`, x1 + 4, Math.max(14, y1 - 4));
    }
  }

  async function detect(file: File, previewUrl?: string) {
    setBusy(true);
    setErr("");
    const url = previewUrl || URL.createObjectURL(file);
    setPreview(url);
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      if (modelId.trim()) form.append("modelId", modelId.trim());
      form.append("confidence", String(confidence));
      const res = await apiFetch(settings, "vision", "/v1/vision/detect", { method: "POST", body: form });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`detect ${res.status}`, res.status, text);
      setOut(text);
      const json = JSON.parse(text) as { detections: Det[] };
      requestAnimationFrame(() => drawDets(json.detections || []));
      const count = json.detections?.length || 0;
      const saved = await rememberLab(settings, {
        lab: "vision",
        action: "detect",
        ok: true,
        summary: `${file.name} (${file.size} B) → ${count} detections`,
        requestPreview: file.name,
        responsePreview: text,
      });
      if (saved) setTick((n) => n + 1);
    } catch (e) {
      const message = e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
      setErr(message);
      const saved = await rememberLab(settings, {
        lab: "vision",
        action: "detect",
        ok: false,
        summary: message.slice(0, 180),
        requestPreview: file.name,
        responsePreview: message,
      });
      if (saved) setTick((n) => n + 1);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Vision lab"
        subtitle="Camera or upload → detect with bounding boxes — same /v1/vision/* as AI_CORE_VISION_URL."
      />
      <div className="grid cols-2">
        <div className="card">
          <h2>Capture / upload</h2>
          <div className="field">
            <label htmlFor="vision-model">Model id</label>
            <input id="vision-model" value={modelId} onChange={(event) => setModelId(event.target.value)} disabled={busy} />
          </div>
          <div className="field">
            <label htmlFor="vision-conf">Confidence ({confidence.toFixed(2)})</label>
            <input
              id="vision-conf"
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={confidence}
              onChange={(event) => setConfidence(Number(event.target.value))}
              disabled={busy}
            />
          </div>
          <CameraCapture
            disabled={busy}
            facingMode="environment"
            captureLabel="Capture & detect"
            onCapture={(file, url) => void detect(file, url)}
          />
          <div className="row" style={{ marginTop: "0.75rem" }}>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void listModels()}>
              List models
            </button>
            <label className="btn">
              Upload image
              <input
                type="file"
                accept="image/*"
                hidden
                disabled={busy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void detect(f);
                }}
              />
            </label>
          </div>
        </div>
        <div className="card">
          <h2>Detections</h2>
          {preview ? (
            <div className="canvas-wrap">
              <img
                ref={imgRef}
                src={preview}
                alt="preview"
                style={{ display: "none" }}
                onLoad={() => {
                  try {
                    const json = JSON.parse(out) as { detections?: Det[] };
                    if (json.detections) drawDets(json.detections);
                  } catch {
                    /* ignore */
                  }
                }}
              />
              <canvas ref={canvasRef} style={{ width: "100%", display: "block" }} />
            </div>
          ) : (
            <p className="hint">Start camera or upload an image to run detect.</p>
          )}
        </div>
      </div>
      {err ? <p className="error">{err}</p> : null}
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Response</h2>
        <div className="pre">{out || "—"}</div>
      </div>
      <CopyCode
        hint="Samples call /v1/core/vision with the model id and confidence currently in the form."
        calls={visionCalls(snippetOrigin(settings.mgmtUrl), modelId, confidence)}
      />
      <LabHistory lab="vision" tick={tick} />
    </>
  );
}

function visionCalls(origin: string, modelId: string, confidence: number): SnippetCall[] {
  const form: SnippetCall["form"] = [{ name: "file", value: "frame.jpg", file: true }];
  if (modelId.trim()) form.push({ name: "modelId", value: modelId.trim() });
  if (Number.isFinite(confidence)) form.push({ name: "confidence", value: String(confidence) });
  return [
    {
      id: "detect",
      label: "Detect",
      origin,
      process: "vision",
      method: "POST",
      path: "/v1/vision/detect",
      form,
    },
    {
      id: "models",
      label: "List models",
      origin,
      process: "vision",
      method: "GET",
      path: "/v1/vision/models",
    },
  ];
}
