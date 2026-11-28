import { useRef, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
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
    ctx.drawImage(img, 0, 0);
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#22d3ee";
    ctx.fillStyle = "#22d3ee";
    ctx.font = "14px sans-serif";
    for (const d of dets) {
      const [x1, y1, x2, y2] = d.bbox;
      ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
      ctx.fillText(`${d.label} ${(d.confidence * 100).toFixed(0)}%`, x1 + 4, Math.max(14, y1 - 4));
    }
  }

  async function detect(file: File) {
    setBusy(true);
    setErr("");
    const url = URL.createObjectURL(file);
    setPreview(url);
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      const res = await apiFetch(settings, "vision", "/v1/vision/detect", { method: "POST", body: form });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`detect ${res.status}`, res.status, text);
      setOut(text);
      const json = JSON.parse(text) as { detections: Det[] };
      // wait for img decode
      requestAnimationFrame(() => drawDets(json.detections || []));
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Vision"
        subtitle="Real detect/batch/models against the vision process (AI_CORE_VISION_URL)."
      />
      <div className="card">
        <div className="row">
          <button className="btn secondary" type="button" disabled={busy} onClick={() => void listModels()}>
            List models
          </button>
          <label className="btn">
            Detect image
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
        {preview ? (
          <div className="canvas-wrap" style={{ marginTop: "1rem" }}>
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
            <canvas ref={canvasRef} />
          </div>
        ) : null}
      </div>
      {err ? <p className="error">{err}</p> : null}
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Response</h2>
        <div className="pre">{out || "—"}</div>
      </div>
    </>
  );
}
