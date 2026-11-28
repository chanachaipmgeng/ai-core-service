import { useState } from "react";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { useSettings } from "../state/SettingsContext";

export function GatewayPanel() {
  const { settings } = useSettings();
  const [prompt, setPrompt] = useState("Say hello in one short sentence.");
  const [embedText, setEmbedText] = useState("ai core embeddings");
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function runGenerate() {
    setBusy(true);
    setErr("");
    try {
      const body = await apiJson<{ text: string; model: string }>(settings, "gateway", "/v1/llm/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: [{ role: "user", content: prompt }],
          mode: "light",
          maxOutputTokens: 256,
        }),
      });
      setOut(JSON.stringify(body, null, 2));
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function runEmbed() {
    setBusy(true);
    setErr("");
    try {
      const body = await apiJson<{ dims: number; model: string; provider: string }>(
        settings,
        "gateway",
        "/v1/embeddings",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ texts: [embedText], taskType: "RETRIEVAL_QUERY" }),
        },
      );
      setOut(JSON.stringify(body, null, 2));
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function runTts() {
    setBusy(true);
    setErr("");
    try {
      const res = await apiFetch(settings, "gateway", "/v1/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: prompt, locale: "en" }),
      });
      if (!res.ok) throw new ApiError(`tts ${res.status}`, res.status, await res.text());
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      await audio.play();
      setOut(`TTS ok · provider=${res.headers.get("X-TTS-Provider") || "?"} · ${blob.size} bytes`);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onStt(file: File | null) {
    if (!file) return;
    setBusy(true);
    setErr("");
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      form.append("provider", "auto");
      const res = await apiFetch(settings, "gateway", "/v1/stt", { method: "POST", body: form });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`stt ${res.status}`, res.status, text);
      setOut(text);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Gateway</h1>
      <p className="sub">LLM generate, embeddings, TTS, and STT against :8088.</p>
      <div className="grid cols-2">
        <div className="card">
          <h2>LLM / TTS</h2>
          <div className="field">
            <label htmlFor="prompt">Prompt</label>
            <textarea id="prompt" rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          </div>
          <div className="row">
            <button className="btn" type="button" disabled={busy} onClick={() => void runGenerate()}>
              Generate
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void runTts()}>
              Speak (TTS)
            </button>
          </div>
        </div>
        <div className="card">
          <h2>Embeddings / STT</h2>
          <div className="field">
            <label htmlFor="embed">Text</label>
            <input id="embed" value={embedText} onChange={(e) => setEmbedText(e.target.value)} />
          </div>
          <div className="row">
            <button className="btn" type="button" disabled={busy} onClick={() => void runEmbed()}>
              Embed
            </button>
            <label className="btn secondary">
              STT upload
              <input
                type="file"
                accept="audio/*,.webm,.wav,.mp3"
                hidden
                onChange={(e) => void onStt(e.target.files?.[0] || null)}
              />
            </label>
          </div>
        </div>
      </div>
      {err ? <p className="error">{err}</p> : null}
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Response</h2>
        <div className="pre">{out || "—"}</div>
      </div>
    </>
  );
}
