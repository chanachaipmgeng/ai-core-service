import { useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch } from "../services/api";
import { useSettings } from "../state/SettingsContext";

export function FacePanel() {
  const { settings } = useSettings();
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [embA, setEmbA] = useState("");
  const [embB, setEmbB] = useState("");

  async function postFace(path: string, file: File) {
    setBusy(true);
    setErr("");
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      const res = await apiFetch(settings, "face", path, { method: "POST", body: form });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`${path} ${res.status}`, res.status, text);
      setOut(text);
      try {
        const json = JSON.parse(text) as { faces?: Array<{ embedding?: number[] }> };
        const emb = json.faces?.[0]?.embedding;
        if (emb && path.includes("embed")) {
          if (!embA) setEmbA(JSON.stringify(emb));
          else setEmbB(JSON.stringify(emb));
        }
      } catch {
        /* ignore */
      }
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
      const embeddingA = JSON.parse(embA) as number[];
      const embeddingB = JSON.parse(embB) as number[];
      const res = await apiFetch(settings, "face", "/v1/vision/face/compare", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ embeddingA, embeddingB, threshold: 0.4 }),
      });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`compare ${res.status}`, res.status, text);
      setOut(text);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  function uploader(label: string, path: string) {
    return (
      <label className="btn secondary">
        {label}
        <input
          type="file"
          accept="image/*"
          hidden
          disabled={busy}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) void postFace(path, f);
          }}
        />
      </label>
    );
  }

  return (
    <>
      <PageHeader
        title="Face"
        subtitle="Real multipart calls to /v1/vision/face/* on the face process (AI_CORE_FACE_URL)."
      />
      <div className="card">
        <div className="row">
          {uploader("Detect", "/v1/vision/face/detect")}
          {uploader("Embed", "/v1/vision/face/embed")}
          {uploader("Quality", "/v1/vision/face/quality")}
          {uploader("Liveness (1 frame)", "/v1/vision/face/liveness")}
        </div>
        <p className="sub" style={{ marginTop: "0.75rem" }}>
          Embed twice to fill compare fields, or paste JSON arrays.
        </p>
        <div className="field">
          <label>Embedding A</label>
          <textarea rows={2} value={embA} onChange={(e) => setEmbA(e.target.value)} />
        </div>
        <div className="field">
          <label>Embedding B</label>
          <textarea rows={2} value={embB} onChange={(e) => setEmbB(e.target.value)} />
        </div>
        <button className="btn" type="button" disabled={busy || !embA || !embB} onClick={() => void compare()}>
          Compare
        </button>
      </div>
      {err ? <p className="error">{err}</p> : null}
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Response</h2>
        <div className="pre">{out || "—"}</div>
      </div>
    </>
  );
}
