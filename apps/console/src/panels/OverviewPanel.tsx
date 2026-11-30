import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/PageHeader";
import { fetchMgmtStatus, pingProcess, type ProcessPing } from "../services/api";
import { CORE_PROCESSES, type ProcessId } from "../services/catalog";
import { useSettings } from "../state/SettingsContext";

const LIVE_LABS = [
  {
    to: "/face",
    title: "Face lab",
    blurb: "Camera enroll · scan/match · quality · multi-frame liveness",
  },
  {
    to: "/vision",
    title: "Vision lab",
    blurb: "Camera / upload detect with bounding boxes",
  },
  {
    to: "/gateway",
    title: "Voice / LLM",
    blurb: "Mic → STT → LLM → TTS converse loop",
  },
  {
    to: "/train",
    title: "Train lab",
    blurb: "Create / poll / cancel model training jobs",
  },
  {
    to: "/projects",
    title: "Projects",
    blurb: "Issue a scoped key. The raw secret is shown once.",
  },
  {
    to: "/usage",
    title: "Usage / GPU",
    blurb: "Requests, tokens, latency, and reported VRAM",
  },
  {
    to: "/audit",
    title: "Audit",
    blurb: "Request logs filtered by project",
  },
] as const;

const BFF_SURFACES = [
  { to: "/jobs", title: "Jobs", blurb: "Enqueue train, video, OCR, RAG, or stream and poll job_id" },
  { to: "/ocr", title: "OCR", blurb: "Text, PDF text layer, scanned PDF pages, and PNG/JPEG pixels" },
  { to: "/rag", title: "RAG", blurb: "Ingest and query this project's stored index" },
  { to: "/streams", title: "Streams", blurb: "Register a source. Ingest stays off" },
  { to: "/guardrails", title: "Guardrails", blurb: "Rule check and pre-promote eval" },
  { to: "/adapters", title: "Adapters", blurb: "TRITON_URL, VLLM_URL, TGI_URL, LLM_MODEL_ID. Probe only, no try button" },
] as const;

export function OverviewPanel() {
  const { settings } = useSettings();
  const [status, setStatus] = useState<Record<ProcessId, ProcessPing | null>>({
    gateway: null,
    face: null,
    vision: null,
    registry: null,
  });
  const [source, setSource] = useState<"mgmt" | "direct">("direct");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setErr("");
    try {
      if (settings.useMgmt) {
        try {
          const agg = await fetchMgmtStatus(settings);
          if (agg) {
            const next: Record<ProcessId, ProcessPing | null> = {
              gateway: null,
              face: null,
              vision: null,
              registry: null,
            };
            for (const p of agg.processes) {
              next[p.id] = {
                ok: p.ok,
                health: p.health,
                ready: p.ready,
                latencyMs: p.latencyMs,
                error: p.error || undefined,
              };
            }
            setStatus(next);
            setSource("mgmt");
            return;
          }
        } catch (e) {
          setErr(e instanceof Error ? e.message : String(e));
        }
      }
      const entries = await Promise.all(
        CORE_PROCESSES.map(async (p) => [p.id, await pingProcess(settings, p.id)] as const),
      );
      setStatus(Object.fromEntries(entries) as Record<ProcessId, ProcessPing>);
      setSource("direct");
    } finally {
      setLoading(false);
    }
  }, [settings]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const allUp = CORE_PROCESSES.every((p) => status[p.id]?.ok);

  return (
    <>
      <PageHeader
        title="Overview"
        subtitle="Live health for every AI-core process — via management BFF when enabled (same contract as AI_CORE_*_URL + X-API-Key)."
        actions={
          <>
            <span className={`pill ${allUp ? "ok" : "warn"}`}>{allUp ? "all up" : "degraded"}</span>
            <span className="meta">via {source}</span>
            <button className="btn" type="button" onClick={() => void refresh()} disabled={loading}>
              {loading ? "Refreshing…" : "Refresh"}
            </button>
          </>
        }
      />
      {err ? <p className="error">{err}</p> : null}

      <div className="grid cols-4" style={{ marginBottom: "1rem" }}>
        {LIVE_LABS.map((lab) => (
          <Link key={lab.to} to={lab.to} className="card lab-card">
            <h2>{lab.title}</h2>
            <p className="hint" style={{ margin: 0 }}>
              {lab.blurb}
            </p>
          </Link>
        ))}
      </div>

      <div className="grid cols-3" style={{ marginBottom: "1rem" }}>
        {BFF_SURFACES.map((lab) => (
          <Link key={lab.to} to={lab.to} className="card lab-card">
            <h2>{lab.title}</h2>
            <p className="hint" style={{ margin: 0 }}>
              {lab.blurb}
            </p>
          </Link>
        ))}
      </div>

      <div className="grid cols-4">
        {CORE_PROCESSES.map((p) => {
          const s = status[p.id];
          const ok = s?.ok;
          return (
            <div className={`card status-card ${ok ? "ok" : s == null ? "" : "bad"}`} key={p.id}>
              <h2>
                {p.name}{" "}
                <span className={`pill ${ok ? "ok" : "bad"}`}>
                  {s == null ? "…" : ok ? "up" : "down"}
                </span>
              </h2>
              <div className="latency">
                {p.productEnvHint}
                {s?.latencyMs != null ? ` · ${s.latencyMs} ms` : ""}
              </div>
              <div className="pre" style={{ marginTop: "0.75rem" }}>
                {JSON.stringify({ health: s?.health, ready: s?.ready, error: s?.error }, null, 2)}
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}
