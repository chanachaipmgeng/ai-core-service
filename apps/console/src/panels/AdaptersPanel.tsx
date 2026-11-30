import { useCallback, useEffect, useState } from "react";
import { CopyCode } from "../components/CopyCode";
import { PageHeader } from "../components/PageHeader";
import { ServingConfig } from "../components/ServingConfig";
import { SURFACE_NOTES, TRITON_INFER_OFFERED, adapterFacts, type InferenceHealth } from "../services/core";
import { explain, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

export function AdaptersPanel() {
  const { settings } = useSettings();
  const [health, setHealth] = useState<InferenceHealth | null>(null);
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
  const calls: SnippetCall[] = [
    {
      id: "infer-health",
      label: "Adapter health",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "GET",
      path: "/v1/core/inference/health",
    },
  ];

  return (
    <>
      <PageHeader
        title="Adapters"
        subtitle="GET /v1/core/inference/health. Health is a probe. This screen does not send chat or infer."
        actions={
          <button
            className="btn"
            type="button"
            disabled={busy}
            onClick={() => {
              setBusy(true);
              void load()
                .catch((error) => setErr(explain(error)))
                .finally(() => setBusy(false));
            }}
          >
            Refresh
          </button>
        }
      />
      <p className="hint">{SURFACE_NOTES.adapters}</p>
      <PanelProjectField id="adapters-project" />
      {err ? <p className="error">{err}</p> : null}
      <ServingConfig health={health} />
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
                <div className="pre">{JSON.stringify(row ?? { available: false, live: false }, null, 2)}</div>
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
          <p className="hint">
            Chat stays off until VLLM_URL or TGI_URL answers. This screen does not send a completion request and does
            not invent a reply.
          </p>
        </div>
      </div>
      <CopyCode hint="Health is a GET. Chat and infer are not sent from this screen." calls={calls} />
    </>
  );
}
