import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ArrowUpRight,
  Cpu,
  FlaskConical,
  Layers,
  RefreshCw,
  Server,
  Zap,
} from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import {
  BentoCard,
  BentoGrid,
  MetricRibbon,
  type BentoAccentTone,
} from "../components/bento";
import { fetchMgmtStatus, pingProcess, type ProcessPing } from "../services/api";
import { CORE_PROCESSES, type ProcessId } from "../services/catalog";
import { panelIcon } from "../shell/icons";
import { useSettings } from "../state/SettingsContext";

const LIVE_LABS = [
  {
    to: "/face",
    id: "face" as const,
    title: "Face lab",
    blurb: "Camera enroll · scan/match · quality · multi-frame liveness",
  },
  {
    to: "/vision",
    id: "vision" as const,
    title: "Vision lab",
    blurb: "Camera / upload detect with bounding boxes",
  },
  {
    to: "/gateway",
    id: "gateway" as const,
    title: "Voice / LLM",
    blurb: "Mic → STT → LLM → TTS converse loop",
  },
  {
    to: "/train",
    id: "train" as const,
    title: "Train lab",
    blurb: "Create / poll / cancel model training jobs",
  },
  {
    to: "/projects",
    id: "projects" as const,
    title: "Projects",
    blurb: "Issue a scoped key. The raw secret is shown once.",
  },
  {
    to: "/usage",
    id: "usage" as const,
    title: "Usage / GPU",
    blurb: "Requests, tokens, latency, and reported VRAM",
  },
  {
    to: "/audit",
    id: "audit" as const,
    title: "Audit",
    blurb: "Request logs filtered by project",
  },
] as const;

const BFF_SURFACES = [
  { to: "/jobs", id: "jobs" as const, title: "Jobs", blurb: "Enqueue train, video, OCR, RAG, or stream and poll job_id" },
  { to: "/ocr", id: "ocr" as const, title: "OCR", blurb: "Text, PDF text layer, scanned PDF pages, and PNG/JPEG pixels" },
  { to: "/images", id: "images" as const, title: "Images", blurb: "Nano Banana 3 generate and store for this project" },
  { to: "/rag", id: "rag" as const, title: "RAG", blurb: "Ingest and query this project's stored index" },
  { to: "/streams", id: "streams" as const, title: "Streams", blurb: "Register a source. Ingest stays off" },
  { to: "/guardrails", id: "guardrails" as const, title: "Guardrails", blurb: "Rule check and pre-promote eval" },
  { to: "/adapters", id: "adapters" as const, title: "Adapters", blurb: "TRITON_URL, VLLM_URL, TGI_URL, LLM_MODEL_ID. Probe only, no try button" },
] as const;

const PROCESS_TONE: Record<ProcessId, BentoAccentTone> = {
  gateway: "cyan",
  face: "sky",
  vision: "emerald",
  registry: "violet",
};

function readMetaChips(s: ProcessPing | null): string[] {
  if (!s) return [];
  const chips: string[] = [];
  const ready = (s.ready ?? {}) as Record<string, unknown>;
  const health = (s.health ?? {}) as Record<string, unknown>;
  const engine = ready.engine ?? ready.backend ?? health.backend;
  const device = ready.device ?? health.device;
  const model = ready.modelVersion ?? ready.modelId ?? ready.trainBackend;
  if (typeof engine === "string" && engine) chips.push(engine);
  if (typeof device === "string" && device) chips.push(device);
  if (typeof model === "string" && model) chips.push(model);
  return chips;
}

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

  const upCount = CORE_PROCESSES.filter((p) => status[p.id]?.ok).length;
  const allUp = upCount === CORE_PROCESSES.length;
  const latencies = CORE_PROCESSES.map((p) => status[p.id]?.latencyMs).filter(
    (v): v is number => typeof v === "number",
  );
  const avgLatency = latencies.length
    ? Math.round(latencies.reduce((a, b) => a + b, 0) / latencies.length)
    : 0;
  const cudaCount = CORE_PROCESSES.filter((p) => {
    const s = status[p.id];
    const ready = (s?.ready ?? {}) as Record<string, unknown>;
    const health = (s?.health ?? {}) as Record<string, unknown>;
    const dev = String(ready.device ?? health.device ?? "");
    return dev.toLowerCase().includes("cuda");
  }).length;

  return (
    <>
      <PageHeader
        eyebrow="LIVE AI CORE PLATFORM"
        tone={allUp ? "cyan" : "amber"}
        title="Overview"
        subtitle="Live health for every AI-core process — via management BFF when enabled (same contract as AI_CORE_*_URL + X-API-Key)."
        actions={
          <>
            <span className={`pill ${allUp ? "ok" : "warn"}`}>{allUp ? "all up" : "degraded"}</span>
            <span className="meta">via {source}</span>
            <button className="btn" type="button" onClick={() => void refresh()} disabled={loading}>
              <RefreshCw size={14} className={loading ? "animate-spin" : ""} aria-hidden="true" />
              <span>{loading ? "Refreshing…" : "Refresh"}</span>
            </button>
          </>
        }
      />

      {err ? <p className="error mb-4">{err}</p> : null}

      <MetricRibbon
        items={[
          {
            id: "fleet",
            label: "Core Fleet",
            value: `${upCount}/${CORE_PROCESSES.length}`,
            unit: "services",
            chip: allUp ? "HEALTHY" : "DEGRADED",
            tone: allUp ? "emerald" : "amber",
            icon: <Server size={16} />,
          },
          {
            id: "cuda",
            label: "CUDA Engines",
            value: cudaCount,
            unit: "GPU active",
            chip: cudaCount > 0 ? "ACCELERATED" : "CPU / MOCK",
            tone: cudaCount > 0 ? "sky" : "slate",
            icon: <Cpu size={16} />,
          },
          {
            id: "latency",
            label: "Avg Probe",
            value: latencies.length ? avgLatency : "—",
            unit: latencies.length ? "ms" : undefined,
            chip: "REALTIME PING",
            tone: "cyan",
            icon: <Activity size={16} />,
          },
          {
            id: "mode",
            label: "Routing Mode",
            value: source === "mgmt" ? "BFF" : "Direct",
            chip: source === "mgmt" ? "QUOTA + AUDIT" : "BYPASS BFF",
            tone: "violet",
            icon: <Zap size={16} />,
          },
        ]}
      />

      <BentoGrid>
        {CORE_PROCESSES.map((p) => {
          const s = status[p.id];
          const ok = s?.ok;
          const tone = PROCESS_TONE[p.id];
          const chips = readMetaChips(s);
          return (
            <BentoCard
              key={p.id}
              colSpan="col-span-12 md:col-span-6 xl:col-span-3"
              tone={ok === false ? "rose" : tone}
              title={p.name}
              subtitle={p.productEnvHint}
              badge={s == null ? "…" : ok ? "up" : "down"}
              badgeTone={ok ? "emerald" : "rose"}
              icon={panelIcon(p.id, 17)}
              compact
              hoverGlow
              headerExtra={
                s?.latencyMs != null ? <span className="latency">{s.latencyMs} ms</span> : null
              }
            >
              {chips.length > 0 ? (
                <div className="flex flex-wrap gap-1.5 mb-2.5">
                  {chips.map((c) => (
                    <span key={c} className="sv-bento-card__badge" data-tone={tone}>
                      {c}
                    </span>
                  ))}
                </div>
              ) : null}
              <div className="pre !max-h-[190px]">
                {JSON.stringify({ health: s?.health, ready: s?.ready, error: s?.error }, null, 2)}
              </div>
            </BentoCard>
          );
        })}

        <BentoCard
          colSpan="col-span-12 xl:col-span-7"
          tone="violet"
          title="AI Labs & Governance"
          subtitle="Interactive sandboxes, model training, and tenant key administration"
          badge="7 workspaces"
          icon={<FlaskConical size={17} />}
        >
          <div className="sv-launch-grid">
            {LIVE_LABS.map((lab) => (
              <Link key={lab.to} to={lab.to} className="sv-launch-tile">
                <div className="sv-launch-tile__head">
                  <span className="flex items-center gap-2 min-w-0">
                    <span className="text-accent shrink-0">{panelIcon(lab.id, 15)}</span>
                    <span className="truncate">{lab.title}</span>
                  </span>
                  <ArrowUpRight size={14} className="text-muted shrink-0" aria-hidden="true" />
                </div>
                <p className="sv-launch-tile__blurb">{lab.blurb}</p>
              </Link>
            ))}
          </div>
        </BentoCard>

        <BentoCard
          colSpan="col-span-12 xl:col-span-5"
          tone="cyan"
          title="Core BFF Services"
          subtitle="Unified gateway endpoints routed via /v1/core/*"
          badge="6 surfaces"
          icon={<Layers size={17} />}
        >
          <div className="sv-launch-grid">
            {BFF_SURFACES.map((lab) => (
              <Link key={lab.to} to={lab.to} className="sv-launch-tile">
                <div className="sv-launch-tile__head">
                  <span className="flex items-center gap-2 min-w-0">
                    <span className="text-accent shrink-0">{panelIcon(lab.id, 15)}</span>
                    <span className="truncate">{lab.title}</span>
                  </span>
                  <ArrowUpRight size={14} className="text-muted shrink-0" aria-hidden="true" />
                </div>
                <p className="sv-launch-tile__blurb">{lab.blurb}</p>
              </Link>
            ))}
          </div>
        </BentoCard>
      </BentoGrid>
    </>
  );
}
