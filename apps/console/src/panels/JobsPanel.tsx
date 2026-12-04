import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertOctagon,
  CheckCircle2,
  Clock,
  ListChecks,
  RefreshCw,
  Send,
  Terminal,
} from "lucide-react";
import { CopyCode } from "../components/CopyCode";
import { CoreJobView } from "../components/CoreJobView";
import { PageHeader } from "../components/PageHeader";
import { BentoCard, BentoGrid, MetricRibbon } from "../components/bento";
import {
  CORE_JOB_TYPES,
  JOB_TYPE_NOTES,
  JOB_WATCH_STORAGE_KEY,
  SURFACE_NOTES,
  attemptsLabel,
  canRetryJob,
  coreJobBody,
  followJob,
  idempotencyHeaders,
  newIdempotencyKey,
  readWatchedJobIds,
  rememberJobId,
  type CoreJob,
  type CoreJobType,
  type DeadLetterList,
} from "../services/core";
import { explain, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

function loadIds(): string[] {
  if (typeof sessionStorage === "undefined") return [];
  return readWatchedJobIds(sessionStorage.getItem(JOB_WATCH_STORAGE_KEY));
}

function saveIds(ids: string[]) {
  sessionStorage.setItem(JOB_WATCH_STORAGE_KEY, JSON.stringify(ids));
}

export function JobsPanel() {
  const { settings } = useSettings();
  const [jobType, setJobType] = useState<CoreJobType>("ocr");
  const [payload, setPayload] = useState("{\n  \n}");
  const [webhook, setWebhook] = useState("");
  const [idemKey, setIdemKey] = useState(() => newIdempotencyKey());
  const [dead, setDead] = useState<CoreJob[] | null>(null);
  const [deadErr, setDeadErr] = useState("");
  const [lookup, setLookup] = useState("");
  const [ids, setIds] = useState<string[]>(loadIds);
  const [jobs, setJobs] = useState<Record<string, CoreJob>>({});
  const [selected, setSelected] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const track = useCallback((id: string) => {
    setIds((current) => {
      const next = rememberJobId(current, id);
      saveIds(next);
      return next;
    });
    setSelected(id);
  }, []);

  const refreshOne = useCallback(
    async (id: string) => {
      const row = await mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(id)}`);
      setJobs((current) => ({ ...current, [id]: row }));
      return row;
    },
    [settings],
  );

  const refreshAll = useCallback(async () => {
    setErr("");
    const known = loadIds();
    setIds(known);
    const next: Record<string, CoreJob> = {};
    const problems: string[] = [];
    for (const id of known) {
      try {
        next[id] = await mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(id)}`);
      } catch (error) {
        problems.push(`${id}: ${explain(error)}`);
      }
    }
    setJobs(next);
    if (problems.length) setErr(problems.join(" "));
  }, [settings]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const body = useMemo(() => {
    try {
      return coreJobBody(jobType, payload, webhook);
    } catch {
      return null;
    }
  }, [jobType, payload, webhook]);

  async function submit() {
    setBusy(true);
    setErr("");
    try {
      const created = coreJobBody(jobType, payload, webhook);
      const accepted = await mgmtJson<CoreJob>(settings, "/v1/core/jobs", {
        method: "POST",
        body: JSON.stringify(created),
        headers: idempotencyHeaders(idemKey),
      });
      setIdemKey(newIdempotencyKey());
      track(accepted.job_id);
      setJobs((current) => ({ ...current, [accepted.job_id]: accepted }));
      await followJob(refreshOne, accepted.job_id, (row) => {
        setJobs((current) => ({ ...current, [row.job_id]: row }));
      });
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function retrySelected() {
    if (!selected) return;
    setBusy(true);
    setErr("");
    try {
      const queued = await mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(selected)}/retry`, {
        method: "POST",
      });
      setJobs((current) => ({ ...current, [queued.job_id]: queued }));
      await followJob(refreshOne, queued.job_id, (row) => {
        setJobs((current) => ({ ...current, [row.job_id]: row }));
      });
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function loadDeadLetter() {
    setDeadErr("");
    try {
      const listed = await mgmtJson<DeadLetterList>(settings, "/v1/mgmt/jobs/dead-letter?limit=50");
      setDead(listed.jobs);
    } catch (error) {
      setDead(null);
      setDeadErr(`${explain(error)} (needs a CORE_API_KEYS service key)`);
    }
  }

  async function lookupJob() {
    const id = lookup.trim();
    if (!id) return;
    setBusy(true);
    setErr("");
    try {
      track(id);
      await refreshOne(id);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const calls: SnippetCall[] = [
    {
      id: "create-job",
      label: "Create job",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/jobs",
      json: body ?? { type: jobType, payload: {} },
    },
  ];

  const current = jobs[selected] ?? null;
  const watchedList = ids.map((id) => jobs[id]).filter((j): j is CoreJob => Boolean(j));
  const succeededCount = watchedList.filter((j) => j.status === "succeeded").length;
  const activeCount = watchedList.filter((j) => j.status === "queued" || j.status === "running").length;
  const deadCount = dead ? dead.length : watchedList.filter((j) => j.dead_letter).length;

  return (
    <>
      <PageHeader
        eyebrow="REDIS ASYNC QUEUE"
        tone="amber"
        title="Jobs"
        subtitle="POST /v1/core/jobs returns job_id immediately. Poll GET /v1/core/jobs/{job_id} for this project."
        actions={
          <button className="btn" type="button" disabled={busy} onClick={() => void refreshAll()}>
            <RefreshCw size={14} className={busy ? "animate-spin" : ""} aria-hidden="true" />
            <span>Refresh watched</span>
          </button>
        }
      />

      <p className="hint mb-3">{SURFACE_NOTES.jobs}</p>
      <PanelProjectField id="jobs-project" />
      {err ? <p className="error mb-4">{err}</p> : null}

      <MetricRibbon
        items={[
          {
            id: "watched",
            label: "Watched Jobs",
            value: ids.length,
            chip: "THIS TAB",
            tone: "cyan",
            icon: <ListChecks size={16} />,
          },
          {
            id: "ok",
            label: "Succeeded",
            value: succeededCount,
            chip: "TERMINAL OK",
            tone: "emerald",
            icon: <CheckCircle2 size={16} />,
          },
          {
            id: "active",
            label: "In-Flight / Queued",
            value: activeCount,
            chip: "WORKER LEASE",
            tone: "amber",
            icon: <Clock size={16} />,
          },
          {
            id: "dead",
            label: "Dead Letters",
            value: deadCount,
            chip: dead ? "CLUSTER" : "WATCHED",
            tone: deadCount > 0 ? "rose" : "slate",
            icon: <AlertOctagon size={16} />,
          },
        ]}
      />

      <BentoGrid>
        <BentoCard
          colSpan="col-span-12 lg:col-span-6"
          tone="violet"
          title="Submit"
          subtitle="Enqueue an async job with idempotency protection"
          icon={<Send size={17} />}
        >
          <div className="field">
            <label htmlFor="job-type">Type</label>
            <select id="job-type" value={jobType} onChange={(event) => setJobType(event.target.value as CoreJobType)}>
              {CORE_JOB_TYPES.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </select>
          </div>
          <p className="hint mt-0">{JOB_TYPE_NOTES[jobType]}</p>
          <div className="field">
            <label htmlFor="job-payload">Payload JSON</label>
            <textarea id="job-payload" rows={7} value={payload} onChange={(event) => setPayload(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="job-webhook">Webhook URL</label>
            <input
              id="job-webhook"
              value={webhook}
              placeholder="optional http(s) URL"
              onChange={(event) => setWebhook(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="job-idem">Idempotency-Key</label>
            <input id="job-idem" value={idemKey} onChange={(event) => setIdemKey(event.target.value)} />
            <p className="hint">
              Resending with this key returns the same job instead of a second one. A new key is made after each
              accepted job. Clear it to send none.
            </p>
          </div>
          <button className="btn" type="button" disabled={busy} onClick={() => void submit()}>
            {busy ? "Working…" : "Enqueue"}
          </button>
        </BentoCard>

        <BentoCard
          colSpan="col-span-12 lg:col-span-6"
          tone="cyan"
          title="Look up & queue"
          subtitle="Fetch by job_id or pick from watched runs"
          badge={`${ids.length} watched`}
          icon={<ListChecks size={17} />}
        >
          <div className="flex flex-wrap items-end gap-2 mb-3">
            <div className="field flex-1 min-w-[180px] !mb-0">
              <label htmlFor="job-lookup">Job id</label>
              <input id="job-lookup" value={lookup} onChange={(event) => setLookup(event.target.value)} />
            </div>
            <button className="btn secondary" type="button" disabled={busy || !lookup.trim()} onClick={() => void lookupJob()}>
              Fetch
            </button>
          </div>
          {ids.length === 0 ? <p className="hint">Watched ids stay in this browser tab.</p> : null}
          {ids.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Job</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Attempts</th>
                  </tr>
                </thead>
                <tbody>
                  {ids.map((id) => {
                    const row = jobs[id];
                    const st = row?.status || "…";
                    return (
                      <tr
                        key={id}
                        className={selected === id ? "is-selected" : ""}
                        onClick={() => setSelected(id)}
                      >
                        <td>
                          <code>{id.slice(0, 8)}</code>
                        </td>
                        <td>{row?.type || "…"}</td>
                        <td>
                          <span className={`pill ${st === "succeeded" ? "ok" : st === "failed" ? "bad" : "warn"}`}>
                            {st}
                          </span>{" "}
                          {row?.dead_letter ? <span className="pill bad">dead letter</span> : null}
                        </td>
                        <td className="font-mono">{row ? attemptsLabel(row) : ""}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </BentoCard>

        <BentoCard
          colSpan="col-span-12 lg:col-span-7"
          tone="sky"
          title="Result"
          subtitle="Live status, attempts, and executor payload"
          icon={<Terminal size={17} />}
        >
          <CoreJobView job={current} />
          {canRetryJob(current) ? (
            <button className="btn secondary mt-3" type="button" disabled={busy} onClick={() => void retrySelected()}>
              Retry with a fresh attempt budget
            </button>
          ) : null}
        </BentoCard>

        <BentoCard
          colSpan="col-span-12 lg:col-span-5"
          tone="rose"
          title="Dead letter"
          subtitle="Jobs that failed after every retry, across projects (GET /v1/mgmt/jobs/dead-letter)"
          icon={<AlertOctagon size={17} />}
          headerExtra={
            <button className="btn secondary" type="button" onClick={() => void loadDeadLetter()}>
              Load dead letters
            </button>
          }
        >
          {deadErr ? <p className="error">{deadErr}</p> : null}
          {dead && dead.length === 0 ? <p className="hint">None.</p> : null}
          {dead && dead.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Job</th>
                    <th>Project</th>
                    <th>Type</th>
                    <th>Attempts</th>
                    <th>Error</th>
                  </tr>
                </thead>
                <tbody>
                  {dead.map((row) => (
                    <tr
                      key={row.job_id}
                      onClick={() => {
                        track(row.job_id);
                        setJobs((current) => ({ ...current, [row.job_id]: row }));
                      }}
                    >
                      <td>
                        <code>{row.job_id.slice(0, 8)}</code>
                      </td>
                      <td>{row.project_id}</td>
                      <td>{row.type}</td>
                      <td className="font-mono">{attemptsLabel(row)}</td>
                      <td>{(row.error || "").slice(0, 80)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </BentoCard>
      </BentoGrid>

      <CopyCode hint="The sample is the JSON currently in the form, sent to the management BFF." calls={calls} />
    </>
  );
}
