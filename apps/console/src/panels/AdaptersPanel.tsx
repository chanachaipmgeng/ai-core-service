import { useCallback, useEffect, useMemo, useState } from "react";
import { CopyCode } from "../components/CopyCode";
import { PageHeader } from "../components/PageHeader";
import {
  SURFACE_NOTES,
  TRITON_INFER_OFFERED,
  adapterFacts,
  chatForwardBody,
  type InferenceHealth,
} from "../services/core";
import { explain, mgmtExchange, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { useSettings } from "../state/SettingsContext";

function pretty(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text || "—";
  }
}

export function AdaptersPanel() {
  const { settings } = useSettings();
  const [health, setHealth] = useState<InferenceHealth | null>(null);
  const [model, setModel] = useState("");
  const [prompt, setPrompt] = useState("");
  const [chatStatus, setChatStatus] = useState<number | null>(null);
  const [chatText, setChatText] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setErr("");
    setHealth(await mgmtJson<InferenceHealth>(settings, "/v1/core/inference/health"));
  }, [settings]);

  useEffect(() => {
    void load().catch((error) => setErr(explain(error)));
  }, [load]);

  const facts = adapterFacts(health);
  const chatBody = useMemo(() => {
    try {
      return chatForwardBody(model, prompt);
    } catch {
      return null;
    }
  }, [model, prompt]);

  async function forwardChat() {
    setBusy(true);
    setErr("");
    try {
      const body = chatForwardBody(model, prompt);
      const response = await mgmtExchange(settings, "/v1/core/inference/llm/chat", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setChatStatus(response.status);
      setChatText(response.text);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const calls: SnippetCall[] = [
    {
      id: "infer-health",
      label: "Adapter health",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "GET",
      path: "/v1/core/inference/health",
    },
    {
      id: "llm-chat",
      label: "Forward chat",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/inference/llm/chat",
      json: chatBody ?? { messages: [{ role: "user", content: prompt || "hello" }] },
    },
  ];

  return (
    <>
      <PageHeader
        title="Adapters"
        subtitle="GET /v1/core/inference/health. Triton stays a stub. vLLM or TGI chat forwards only when configured."
        actions={
          <button className="btn" type="button" disabled={busy} onClick={() => void load().catch((error) => setErr(explain(error)))}>
            Refresh
          </button>
        }
      />
      <p className="hint">{SURFACE_NOTES.adapters}</p>
      {err ? <p className="error">{err}</p> : null}
      <div className="grid cols-2">
        <div className="card">
          <h2>
            Triton{" "}
            <span className={`pill ${facts.tritonLive ? "ok" : "warn"}`}>live {String(health?.triton.live ?? false)}</span>
          </h2>
          <p className="hint">{health?.triton.message || "Loading adapter health…"}</p>
          <p className="hint">
            serving {String(health?.triton.serving ?? false)} · engine {health?.triton.engine || "—"} · infer offered{" "}
            {String(TRITON_INFER_OFFERED)}
          </p>
          {(["vision", "face"] as const).map((target) => {
            const row = health?.triton[target];
            return (
              <div key={target}>
                <div className="snippet-label">{target}</div>
                <div className="pre">{JSON.stringify(row ?? { available: false }, null, 2)}</div>
              </div>
            );
          })}
          <p className="hint">
            POST /v1/core/inference/triton/vision and /face answer 503. This screen does not call them. Face and vision
            detect stay on their in-process engines.
          </p>
        </div>
        <div className="card">
          <h2>
            vLLM / TGI{" "}
            <span className={`pill ${facts.llmAvailable ? "ok" : "warn"}`}>
              {facts.llmAvailable ? "reachable" : "unavailable"}
            </span>
          </h2>
          <p className="hint">{health?.llm.message || "Loading adapter health…"}</p>
          <p className="meta">
            backend {health?.llm.backend || "—"} · configured {String(health?.llm.configured ?? false)} · engine{" "}
            {health?.llm.engine || "—"}
          </p>
          <div className="field" style={{ marginTop: "0.8rem" }}>
            <label htmlFor="llm-model">Model</label>
            <input
              id="llm-model"
              value={model}
              placeholder="model id on the serving process"
              onChange={(event) => setModel(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="llm-prompt">Prompt</label>
            <textarea id="llm-prompt" rows={4} value={prompt} onChange={(event) => setPrompt(event.target.value)} />
          </div>
          <button className="btn" type="button" disabled={busy || !prompt.trim()} onClick={() => void forwardChat()}>
            Forward chat
          </button>
          <p className="hint">An unconfigured endpoint returns 503. This screen shows that body and does not invent a completion.</p>
          {chatStatus != null ? (
            <>
              <div className="snippet-label">HTTP {chatStatus}</div>
              <div className="pre">{pretty(chatText)}</div>
            </>
          ) : null}
        </div>
      </div>
      <CopyCode
        hint="Health is a GET. Chat is the OpenAI-style body in the form, forwarded only when the BFF has a serving URL."
        calls={calls}
      />
    </>
  );
}
