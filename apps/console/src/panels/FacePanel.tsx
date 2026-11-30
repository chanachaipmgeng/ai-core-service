import { useCallback, useEffect, useRef, useState } from "react";
import { CameraCapture } from "../components/CameraCapture";
import { CopyCode } from "../components/CopyCode";
import { LabHistory } from "../components/LabHistory";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch } from "../services/api";
import { rememberLab } from "../services/history";
import { LAB_GALLERY_KEY, LAB_GALLERY_NOTE } from "../services/media";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

type FaceBBox = { x: number; y: number; width: number; height: number; score: number };
type Enrolled = { id: string; name: string; embedding: number[]; at: number };

const GALLERY_KEY = LAB_GALLERY_KEY;

function loadGallery(): Enrolled[] {
  try {
    const raw = localStorage.getItem(GALLERY_KEY);
    if (!raw) return [];
    return JSON.parse(raw) as Enrolled[];
  } catch {
    return [];
  }
}

function saveGallery(items: Enrolled[]) {
  localStorage.setItem(GALLERY_KEY, JSON.stringify(items));
}

export function FacePanel() {
  const { settings } = useSettings();
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"scan" | "enroll" | "tools">("scan");
  const modeRef = useRef(mode);
  modeRef.current = mode;
  const [name, setName] = useState("Person A");
  const [gallery, setGallery] = useState<Enrolled[]>(() => loadGallery());
  const galleryRef = useRef(gallery);
  galleryRef.current = gallery;
  const [preview, setPreview] = useState<string | null>(null);
  const [threshold, setThreshold] = useState(0.4);
  const [angle, setAngle] = useState("FRONT");
  const [liveFrames, setLiveFrames] = useState<File[]>([]);
  const [lastFrame, setLastFrame] = useState<File | null>(null);
  const [qualityView, setQualityView] = useState<Record<string, unknown> | null>(null);
  const [livenessView, setLivenessView] = useState<Record<string, unknown> | null>(null);
  const [tick, setTick] = useState(0);
  const [pendingFaces, setPendingFaces] = useState<FaceBBox[]>([]);
  const [pendingSize, setPendingSize] = useState<{ w: number; h: number } | null>(null);
  const imgRef = useRef<HTMLImageElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    saveGallery(gallery);
  }, [gallery]);

  const drawFaces = useCallback((faces: FaceBBox[], naturalW: number, naturalH: number) => {
    const canvas = canvasRef.current;
    const img = imgRef.current;
    if (!canvas || !img) return;
    canvas.width = naturalW;
    canvas.height = naturalH;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!img.complete || img.naturalWidth === 0) return;
    try {
      ctx.drawImage(img, 0, 0);
    } catch {
      return;
    }
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#2ec4b6";
    ctx.fillStyle = "#2ec4b6";
    ctx.font = "16px Sora, sans-serif";
    for (const f of faces) {
      ctx.strokeRect(f.x, f.y, f.width, f.height);
      ctx.fillText(`${(f.score * 100).toFixed(0)}%`, f.x + 4, Math.max(18, f.y - 6));
    }
  }, []);

  useEffect(() => {
    if (!pendingSize || !preview) return;
    if (imgRef.current?.complete) drawFaces(pendingFaces, pendingSize.w, pendingSize.h);
  }, [pendingFaces, pendingSize, preview, drawFaces]);

  async function note(action: string, ok: boolean, summary: string, response: string) {
    await rememberLab(settings, {
      lab: "face",
      action,
      ok,
      summary,
      responsePreview: response,
    });
    setTick((n) => n + 1);
  }

  async function postMultipart(path: string, file: File, extra?: Record<string, string>) {
    const form = new FormData();
    form.append("file", file, file.name);
    if (extra) {
      for (const [k, v] of Object.entries(extra)) form.append(k, v);
    }
    const res = await apiFetch(settings, "face", path, { method: "POST", body: form });
    const text = await res.text();
    if (!res.ok) throw new ApiError(`${path} ${res.status}`, res.status, text);
    return text;
  }

  async function detectOnly(file: File) {
    const text = await postMultipart("/v1/vision/face/detect", file);
    const json = JSON.parse(text) as { width: number; height: number; faces: FaceBBox[] };
    setPendingFaces(json.faces || []);
    setPendingSize({ w: json.width, h: json.height });
    return { text, json };
  }

  async function embedFile(file: File): Promise<{ text: string; embedding: number[] | null }> {
    const text = await postMultipart("/v1/vision/face/embed", file, { maxFaces: "1" });
    const json = JSON.parse(text) as { faces?: Array<{ embedding?: number[] }> };
    return { text, embedding: json.faces?.[0]?.embedding || null };
  }

  async function onEnrollCapture(file: File, previewUrl: string) {
    setBusy(true);
    setErr("");
    setPreview(previewUrl);
    try {
      const det = await detectOnly(file);
      const emb = await embedFile(file);
      if (!emb.embedding) throw new Error("No face embedding returned");
      const entry: Enrolled = {
        id: `${Date.now()}`,
        name: name.trim() || "Unnamed",
        embedding: emb.embedding,
        at: Date.now(),
      };
      setGallery((g) => [entry, ...g].slice(0, 24));
      setOut(`${det.text}\n\n${emb.text}\n\nEnrolled “${entry.name}” (${emb.embedding.length}-d)`);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onScanCapture(file: File, previewUrl: string) {
    setBusy(true);
    setErr("");
    setPreview(previewUrl);
    try {
      const det = await detectOnly(file);
      const emb = await embedFile(file);
      if (!emb.embedding) throw new Error("No face embedding returned");
      const enrolled = galleryRef.current;
      if (!enrolled.length) {
        setOut(`${det.text}\n\n${emb.text}\n\nNo enrolled faces yet — switch to Enroll first.`);
        return;
      }
      const results: Array<{ name: string; match: boolean; similarity: number; distance: number }> = [];
      for (const person of enrolled) {
        const res = await apiFetch(settings, "face", "/v1/vision/face/compare", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            embeddingA: emb.embedding,
            embeddingB: person.embedding,
            threshold,
          }),
        });
        const text = await res.text();
        if (!res.ok) throw new ApiError(`compare ${res.status}`, res.status, text);
        const body = JSON.parse(text) as { match: boolean; similarity: number; distance: number };
        results.push({ name: person.name, ...body });
      }
      results.sort((a, b) => b.similarity - a.similarity);
      const best = results[0];
      const verdict = best?.match
        ? `✓ Match: ${best.name} (sim=${best.similarity.toFixed(3)})`
        : `✗ No match above threshold (best=${best?.name} ${best?.similarity.toFixed(3)})`;
      setOut(JSON.stringify({ probeDims: emb.embedding.length, threshold, ranking: results }, null, 2) + `\n\n${verdict}`);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function runQuality(file: File, previewUrl: string) {
    setBusy(true);
    setErr("");
    setPreview(previewUrl);
    try {
      await detectOnly(file);
      const text = await postMultipart("/v1/vision/face/quality", file, { angle: angle.trim() || "FRONT" });
      const json = JSON.parse(text) as Record<string, unknown>;
      setQualityView(json);
      setOut(text);
      await note("quality", json.ok !== false, String(json.reason || "quality"), text);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function runLiveness() {
    if (!liveFrames.length) {
      setErr("Capture at least one frame for liveness (2+ recommended).");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      const form = new FormData();
      liveFrames.forEach((f, i) => form.append("files", f, f.name || `frame-${i}.jpg`));
      const res = await apiFetch(settings, "face", "/v1/vision/face/liveness", {
        method: "POST",
        body: form,
      });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`liveness ${res.status}`, res.status, text);
      const json = JSON.parse(text) as Record<string, unknown>;
      setLivenessView(json);
      setOut(text);
      await note("liveness", json.passed === true, String(json.reason || "liveness"), text);
      setLiveFrames([]);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Face lab"
        subtitle="Quality and liveness checks against the face engine. Scan/compare uses a browser-local lab gallery. That list is not uploaded and is not the product source of truth."
      />
      <PanelProjectField id="face-project" />

      <div className="card" style={{ marginBottom: "1rem" }}>
        <h2>Quality &amp; liveness</h2>
        <p className="hint">
          <code>POST /v1/vision/face/quality</code> and <code>POST /v1/vision/face/liveness</code>. Open the Quality
          &amp; liveness tab, capture or upload a frame, then score quality. Capture two or more different frames and
          run liveness. Results are also saved in playground history.
        </p>
        <div className="row" style={{ marginTop: "0.65rem" }}>
          <span className={`pill ${qualityView ? (qualityView.ok === false ? "bad" : "ok") : ""}`}>
            quality {qualityView ? (qualityView.ok === false ? "fail" : "pass") : "not run"}
          </span>
          <span className={`pill ${livenessView ? (livenessView.passed === true ? "ok" : "bad") : ""}`}>
            liveness {livenessView ? (livenessView.passed === true ? "pass" : "fail") : "not run"}
          </span>
        </div>
        {qualityView ? <ScoreGrid title="Quality" body={qualityView} /> : null}
        {livenessView ? <ScoreGrid title="Liveness" body={livenessView} /> : null}
      </div>

      <div className="lab-tabs">
        {(
          [
            ["scan", "Scan / match"],
            ["enroll", "Enroll"],
            ["tools", "Quality & liveness"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={`lab-tab ${mode === id ? "active" : ""}`}
            onClick={() => setMode(id)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="grid cols-2">
        <div className="card">
          <h2>{mode === "enroll" ? "Capture to enroll" : mode === "scan" ? "Capture to scan" : "Camera / upload"}</h2>
          {mode === "enroll" ? (
            <div className="field">
              <label>Display name</label>
              <input value={name} onChange={(e) => setName(e.target.value)} disabled={busy} />
            </div>
          ) : null}
          {mode === "tools" ? (
            <div className="field">
              <label htmlFor="face-angle">Quality angle</label>
              <input id="face-angle" value={angle} onChange={(event) => setAngle(event.target.value)} disabled={busy} />
            </div>
          ) : null}
          {mode === "scan" ? (
            <div className="field">
              <label>Match threshold ({threshold.toFixed(2)})</label>
              <input
                type="range"
                min={0.2}
                max={0.8}
                step={0.05}
                value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value))}
              />
            </div>
          ) : null}
          <CameraCapture
            key={`cam-${mode}`}
            disabled={busy}
            captureLabel={
              mode === "enroll" ? "Capture & enroll" : mode === "scan" ? "Capture & scan" : "Capture frame"
            }
            onCapture={(file, url) => {
              const m = modeRef.current;
              if (m === "enroll") void onEnrollCapture(file, url);
              else if (m === "scan") void onScanCapture(file, url);
              else {
                setLastFrame(file);
                setLiveFrames((f) => [...f, file].slice(-8));
                setPreview(url);
                void detectOnly(file)
                  .then((d) => setOut(d.text))
                  .catch((e) => {
                    setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
                  });
              }
            }}
          />
          <div className="row" style={{ marginTop: "0.75rem" }}>
            <label className="btn secondary">
              {mode === "tools" ? "Upload & score quality" : "Upload image"}
              <input
                key={`file-${mode}`}
                type="file"
                accept="image/*"
                hidden
                disabled={busy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  const url = URL.createObjectURL(f);
                  const m = modeRef.current;
                  if (m === "enroll") void onEnrollCapture(f, url);
                  else if (m === "scan") void onScanCapture(f, url);
                  else {
                    setLastFrame(f);
                    setLiveFrames((frames) => [...frames, f].slice(-8));
                    void runQuality(f, url);
                  }
                }}
              />
            </label>
            {mode === "tools" ? (
              <>
                <button
                  className="btn"
                  type="button"
                  disabled={busy || !lastFrame}
                  onClick={() => {
                    if (lastFrame) void runQuality(lastFrame, preview || URL.createObjectURL(lastFrame));
                  }}
                >
                  Score quality
                </button>
                <button
                  className="btn"
                  type="button"
                  disabled={busy || !liveFrames.length}
                  onClick={() => void runLiveness()}
                >
                  Run liveness ({liveFrames.length} frames)
                </button>
                <button className="btn secondary" type="button" onClick={() => setLiveFrames([])}>
                  Clear frames
                </button>
              </>
            ) : null}
          </div>
        </div>

        <div className="card">
          <h2>Preview + boxes</h2>
          {preview ? (
            <div className="canvas-wrap">
              <img
                ref={imgRef}
                src={preview}
                alt="face preview"
                style={{ display: "none" }}
                onLoad={() => {
                  if (pendingSize) drawFaces(pendingFaces, pendingSize.w, pendingSize.h);
                }}
              />
              <canvas ref={canvasRef} style={{ width: "100%", display: "block" }} />
            </div>
          ) : (
            <p className="hint">Camera capture or upload appears here with detect boxes.</p>
          )}
        </div>
      </div>

      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Lab gallery ({gallery.length})</h2>
        <p className="hint">{LAB_GALLERY_NOTE}</p>
        {gallery.length === 0 ? (
          <p className="hint">No faces yet — open Enroll and capture.</p>
        ) : (
          <div className="face-gallery">
            {gallery.map((g) => (
              <div className="face-chip" key={g.id}>
                <div>
                  <strong>{g.name}</strong>
                  <div className="meta">
                    {g.embedding.length}-d · {new Date(g.at).toLocaleString()}
                  </div>
                </div>
                <button
                  className="btn secondary"
                  type="button"
                  onClick={() => setGallery((items) => items.filter((x) => x.id !== g.id))}
                >
                  Remove
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {err ? <p className="error">{err}</p> : null}
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Response</h2>
        <div className="pre">{out || "—"}</div>
      </div>
      <CopyCode hint={faceHint(mode, name)} calls={faceCalls(snippetOrigin(settings.mgmtUrl), mode, threshold, angle, liveFrames.length)} />
      <LabHistory lab="face" tick={tick} />
    </>
  );
}

function faceHint(mode: "scan" | "enroll" | "tools", name: string): string {
  if (mode === "enroll") {
    return `Display name “${name || "Unnamed"}” stays in this browser. The samples call /v1/core/face with the embed parameters.`;
  }
  if (mode === "tools") {
    return "Samples use the quality angle and the number of liveness frames currently captured (at least two).";
  }
  return "Compare uses the match threshold on this form. Replace the placeholder embeddings with vectors from embed.";
}

function faceCalls(
  origin: string,
  mode: "scan" | "enroll" | "tools",
  threshold: number,
  angle: string,
  frames: number,
): SnippetCall[] {
  const file = { name: "file", value: "face.jpg", file: true as const };
  const detect: SnippetCall = {
    id: "detect",
    label: "Detect",
    origin,
    process: "face",
    method: "POST",
    path: "/v1/vision/face/detect",
    form: [file],
  };
  const embed: SnippetCall = {
    id: "embed",
    label: "Embed",
    origin,
    process: "face",
    method: "POST",
    path: "/v1/vision/face/embed",
    form: [file, { name: "maxFaces", value: "1" }],
  };
  const quality: SnippetCall = {
    id: "quality",
    label: "Quality",
    origin,
    process: "face",
    method: "POST",
    path: "/v1/vision/face/quality",
    form: [file, { name: "angle", value: angle.trim() || "FRONT" }],
  };
  const frameCount = Math.max(frames, 2);
  const liveness: SnippetCall = {
    id: "liveness",
    label: "Liveness",
    origin,
    process: "face",
    method: "POST",
    path: "/v1/vision/face/liveness",
    form: Array.from({ length: frameCount }, (_, index) => ({
      name: "files",
      value: `frame-${index}.jpg`,
      file: true,
    })),
  };
  const compare: SnippetCall = {
    id: "compare",
    label: "Compare",
    origin,
    process: "face",
    method: "POST",
    path: "/v1/vision/face/compare",
    json: { embeddingA: [0.1, 0.2], embeddingB: [0.1, 0.2], threshold },
  };
  const order =
    mode === "scan"
      ? [compare, detect, embed]
      : mode === "enroll"
        ? [embed, detect]
        : [quality, liveness, detect];
  return order;
}

function ScoreGrid({ title, body }: { title: string; body: Record<string, unknown> }) {
  const scores = body.scores && typeof body.scores === "object" ? (body.scores as Record<string, unknown>) : {};
  const reason = typeof body.reason === "string" ? body.reason : "";
  return (
    <div style={{ marginTop: "0.75rem" }}>
      <div className="meta">
        {title}
        {reason ? ` · ${reason}` : ""}
      </div>
      <div className="score-grid">
        {Object.entries(scores).map(([key, value]) => (
          <div className="score-cell" key={key}>
            <div className="meta">{key}</div>
            <strong>{typeof value === "number" ? value.toFixed(3) : String(value)}</strong>
          </div>
        ))}
      </div>
    </div>
  );
}
