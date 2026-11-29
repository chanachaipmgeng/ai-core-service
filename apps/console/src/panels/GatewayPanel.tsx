import { useRef, useState } from "react";
import { CopyCode } from "../components/CopyCode";
import { LabHistory } from "../components/LabHistory";
import { MicRecorder } from "../components/MicRecorder";
import { PageHeader } from "../components/PageHeader";
import { ApiError, apiFetch, apiJson } from "../services/api";
import { rememberLab } from "../services/history";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { useSettings } from "../state/SettingsContext";

type Turn = { role: "user" | "assistant"; text: string; at: number };

function speakBrowser(text: string, locale: string) {
  if (!window.speechSynthesis) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = locale.startsWith("th") ? "th-TH" : "en-US";
  window.speechSynthesis.speak(u);
}

export function GatewayPanel() {
  const { settings } = useSettings();
  const [prompt, setPrompt] = useState("Say hello in one short sentence.");
  const [embedText, setEmbedText] = useState("ai core embeddings");
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [streamBuf, setStreamBuf] = useState("");
  const [locale, setLocale] = useState<"en" | "th">("en");
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [browserFallback, setBrowserFallback] = useState(true);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [voiceStatus, setVoiceStatus] = useState("");
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [tick, setTick] = useState(0);

  async function note(action: string, ok: boolean, summary: string, requestPreview: string, responsePreview: string) {
    await rememberLab(settings, { lab: "gateway", action, ok, summary, requestPreview, responsePreview });
    setTick((n) => n + 1);
  }

  async function playTts(text: string) {
    try {
      const res = await apiFetch(settings, "gateway", "/v1/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, locale }),
      });
      if (!res.ok) throw new ApiError(`tts ${res.status}`, res.status, await res.text());
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      if (audioRef.current) {
        audioRef.current.pause();
        URL.revokeObjectURL(audioRef.current.src);
      }
      const audio = new Audio(url);
      audioRef.current = audio;
      await audio.play();
      setVoiceStatus(`TTS ok · ${res.headers.get("X-TTS-Provider") || "?"} · ${blob.size} B`);
      return true;
    } catch (e) {
      if (browserFallback) {
        speakBrowser(text, locale);
        setVoiceStatus(`Server TTS unavailable — browser speechSynthesis (${e instanceof Error ? e.message : e})`);
        return true;
      }
      throw e;
    }
  }

  async function converseFromText(userText: string) {
    const trimmed = userText.trim();
    if (!trimmed) return;
    setBusy(true);
    setErr("");
    setVoiceStatus("Thinking…");
    const history = [...turns, { role: "user" as const, text: trimmed, at: Date.now() }];
    setTurns(history);
    try {
      const body = await apiJson<{ text: string; model: string; provider?: string }>(
        settings,
        "gateway",
        "/v1/llm/generate",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            messages: history.map((t) => ({ role: t.role === "assistant" ? "model" : "user", content: t.text })),
            mode: "light",
            maxOutputTokens: 512,
            system:
              locale === "th"
                ? "ตอบสั้น ชัด เป็นภาษาไทย สุภาพ"
                : "Reply briefly and clearly in English.",
          }),
        },
      );
      const reply = body.text || "(empty)";
      setTurns((t) => [...t, { role: "assistant", text: reply, at: Date.now() }]);
      const raw = JSON.stringify(body, null, 2);
      setOut(raw);
      setVoiceStatus(`LLM · ${body.provider || "?"} · ${body.model}`);
      await note("generate", true, reply.slice(0, 180), trimmed, raw);
      if (autoSpeak) await playTts(reply);
    } catch (e) {
      const message = e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
      setErr(message);
      setVoiceStatus("LLM failed — set GOOGLE_API_KEY on gateway for live answers");
      await note("generate", false, message.slice(0, 180), trimmed, message);
    } finally {
      setBusy(false);
    }
  }

  async function onVoiceRecorded(file: File) {
    setBusy(true);
    setErr("");
    setVoiceStatus("Transcribing…");
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      form.append("provider", "auto");
      const res = await apiFetch(settings, "gateway", "/v1/stt", { method: "POST", body: form });
      const text = await res.text();
      if (!res.ok) throw new ApiError(`stt ${res.status}`, res.status, text);
      const json = JSON.parse(text) as { text?: string; provider?: string };
      const transcript = (json.text || "").trim();
      setOut(text);
      if (!transcript) throw new Error("Empty transcript");
      setVoiceStatus(`STT · ${json.provider || "?"} → “${transcript.slice(0, 80)}”`);
      setBusy(false);
      await converseFromText(transcript);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
      setVoiceStatus("STT failed — type a message below or set GOOGLE_API_KEY");
      setBusy(false);
    }
  }

  async function runGenerate() {
    setBusy(true);
    setErr("");
    setStreamBuf("");
    try {
      const body = await apiJson<{ text: string; model: string; provider?: string }>(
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
      const raw = JSON.stringify(body, null, 2);
      setOut(raw);
      await note("generate", true, body.text || "(empty)", prompt, raw);
    } catch (e) {
      const message = e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
      setErr(message);
      await note("generate", false, message.slice(0, 180), prompt, message);
    } finally {
      setBusy(false);
    }
  }

  async function runStream() {
    setBusy(true);
    setErr("");
    setOut("");
    setStreamBuf("");
    try {
      const res = await apiFetch(settings, "gateway", "/v1/llm/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: [{ role: "user", content: prompt }],
          mode: "light",
          maxOutputTokens: 256,
        }),
      });
      if (!res.ok) throw new ApiError(`stream ${res.status}`, res.status, await res.text());
      const reader = res.body?.getReader();
      if (!reader) throw new Error("No stream body");
      const dec = new TextDecoder();
      let acc = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        acc += dec.decode(value, { stream: true });
        setStreamBuf(acc);
      }
      const finalText = acc || "(empty stream)";
      setOut(finalText);
      await note("stream", true, finalText.slice(0, 180), prompt, finalText);
    } catch (e) {
      const message = e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
      setErr(message);
      await note("stream", false, message.slice(0, 180), prompt, message);
    } finally {
      setBusy(false);
    }
  }

  async function runEmbed() {
    setBusy(true);
    setErr("");
    try {
      const body = await apiJson<{ dims: number; model: string; provider: string; vectors?: number[][] }>(
        settings,
        "gateway",
        "/v1/embeddings",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ texts: [embedText], taskType: "RETRIEVAL_QUERY" }),
        },
      );
      const preview = {
        ...body,
        vectors: body.vectors?.map(
          (v) => `[${v.length} dims, head=${v.slice(0, 4).map((x) => x.toFixed(3)).join(", ")}…]`,
        ),
      };
      const raw = JSON.stringify(preview, null, 2);
      setOut(raw);
      await note("embed", true, `${body.dims}-d ${body.model}`, embedText, raw);
    } catch (e) {
      const message = e instanceof ApiError ? `${e.message}\n${e.body}` : String(e);
      setErr(message);
      await note("embed", false, message.slice(0, 180), embedText, message);
    } finally {
      setBusy(false);
    }
  }

  async function runTts() {
    setBusy(true);
    setErr("");
    try {
      await playTts(prompt);
      setOut(`Spoke: ${prompt.slice(0, 120)}`);
    } catch (e) {
      setErr(e instanceof ApiError ? `${e.message}\n${e.body}` : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onStt(file: File | null) {
    if (!file) return;
    await onVoiceRecorded(file);
  }

  return (
    <>
      <PageHeader
        title="Gateway · Voice lab"
        subtitle="Mic → STT → LLM → TTS loop on the same /v1/stt · /v1/llm · /v1/tts paths products use via AI_CORE_GATEWAY_URL."
      />
      <p className="hint" style={{ marginBottom: "1rem" }}>
        Live Gemini needs <code>GOOGLE_API_KEY</code> on the gateway container. Without it, STT/LLM/TTS return
        structured 503s; enable browser speech fallback to still hear replies after typing.
      </p>

      <div className="card voice-lab">
        <h2>Voice converse</h2>
        <div className="row" style={{ marginBottom: "0.75rem" }}>
          <label className="chip-toggle">
            <input type="radio" checked={locale === "en"} onChange={() => setLocale("en")} /> EN
          </label>
          <label className="chip-toggle">
            <input type="radio" checked={locale === "th"} onChange={() => setLocale("th")} /> TH
          </label>
          <label className="chip-toggle">
            <input type="checkbox" checked={autoSpeak} onChange={(e) => setAutoSpeak(e.target.checked)} /> Auto-speak
          </label>
          <label className="chip-toggle">
            <input
              type="checkbox"
              checked={browserFallback}
              onChange={(e) => setBrowserFallback(e.target.checked)}
            />{" "}
            Browser TTS fallback
          </label>
          <button className="btn secondary" type="button" disabled={!turns.length} onClick={() => setTurns([])}>
            Clear chat
          </button>
        </div>
        <MicRecorder disabled={busy} onRecorded={(f) => void onVoiceRecorded(f)} maxMs={20000} />
        <div className="field" style={{ marginTop: "0.85rem" }}>
          <label>Or type then send</label>
          <div className="row">
            <input
              style={{ flex: 1 }}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void converseFromText(prompt);
                }
              }}
              disabled={busy}
            />
            <button className="btn" type="button" disabled={busy || !prompt.trim()} onClick={() => void converseFromText(prompt)}>
              Send
            </button>
          </div>
        </div>
        {voiceStatus ? <p className="meta" style={{ marginTop: "0.6rem" }}>{voiceStatus}</p> : null}
        <div className="chat-thread">
          {turns.length === 0 ? <p className="hint">Record or type to start a turn.</p> : null}
          {turns.map((t, i) => (
            <div key={`${t.at}-${i}`} className={`chat-bubble ${t.role}`}>
              <span className="chat-role">{t.role}</span>
              <p>{t.text}</p>
            </div>
          ))}
        </div>
      </div>

      <div className="grid cols-2" style={{ marginTop: "1rem" }}>
        <div className="card">
          <h2>LLM / TTS tools</h2>
          <div className="field">
            <label htmlFor="prompt">Prompt</label>
            <textarea id="prompt" rows={4} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          </div>
          <div className="row">
            <button className="btn" type="button" disabled={busy} onClick={() => void runGenerate()}>
              Generate
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void runStream()}>
              Stream
            </button>
            <button className="btn warm" type="button" disabled={busy} onClick={() => void runTts()}>
              Speak (TTS)
            </button>
          </div>
        </div>
        <div className="card">
          <h2>Embeddings / STT upload</h2>
          <div className="field">
            <label htmlFor="embed">Text</label>
            <input id="embed" value={embedText} onChange={(e) => setEmbedText(e.target.value)} />
          </div>
          <div className="row">
            <button className="btn" type="button" disabled={busy} onClick={() => void runEmbed()}>
              Embed
            </button>
            <label className="btn secondary">
              STT file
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
      {streamBuf ? (
        <div className="card" style={{ marginTop: "1rem" }}>
          <h2>Stream buffer</h2>
          <div className="pre">{streamBuf}</div>
        </div>
      ) : null}
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Last raw response</h2>
        <div className="pre">{out || "—"}</div>
      </div>
      <CopyCode
        hint="Samples call /v1/core/gateway with the prompt, locale, and embedding text currently in the form."
        calls={gatewayCalls(snippetOrigin(settings.mgmtUrl), prompt, embedText, locale)}
      />
      <LabHistory lab="gateway" tick={tick} />
    </>
  );
}

function gatewayCalls(origin: string, prompt: string, embedText: string, locale: "en" | "th"): SnippetCall[] {
  const llm = {
    messages: [{ role: "user", content: prompt }],
    mode: "light",
    maxOutputTokens: 256,
  };
  return [
    {
      id: "generate",
      label: "Generate",
      origin,
      process: "gateway",
      method: "POST",
      path: "/v1/llm/generate",
      json: llm,
    },
    {
      id: "stream",
      label: "Stream",
      origin,
      process: "gateway",
      method: "POST",
      path: "/v1/llm/stream",
      json: llm,
    },
    {
      id: "embed",
      label: "Embeddings",
      origin,
      process: "gateway",
      method: "POST",
      path: "/v1/embeddings",
      json: { texts: [embedText], taskType: "RETRIEVAL_QUERY" },
    },
    {
      id: "tts",
      label: "TTS",
      origin,
      process: "gateway",
      method: "POST",
      path: "/v1/tts",
      json: { text: prompt, locale },
    },
    {
      id: "stt",
      label: "STT",
      origin,
      process: "gateway",
      method: "POST",
      path: "/v1/stt",
      form: [
        { name: "file", value: "speech.webm", file: true },
        { name: "provider", value: "auto" },
      ],
    },
  ];
}
