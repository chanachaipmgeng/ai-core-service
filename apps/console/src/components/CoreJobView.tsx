import type { CoreJob } from "../services/core";
import { attemptsLabel, isTerminalJob } from "../services/core";

export function CoreJobView({ job }: { job: CoreJob | null }) {
  if (!job) return <p className="hint">No job yet. Submit work or look one up by id.</p>;
  const pill = job.status === "succeeded" ? "ok" : isTerminalJob(job.status) ? "bad" : "warn";
  const attempts = attemptsLabel(job);
  return (
    <>
      <p>
        <code>{job.job_id}</code> <span className={`pill ${pill}`}>{job.status}</span>{" "}
        {job.dead_letter ? <span className="pill bad">dead letter</span> : null}{" "}
        <span className="meta">
          {job.type} · {job.project_id}
          {attempts ? ` · attempt ${attempts}` : ""}
          {job.idempotency_key ? ` · key ${job.idempotency_key}` : ""}
        </span>
      </p>
      {job.status === "queued" && job.next_attempt_at ? (
        <p className="hint">Retry scheduled at {job.next_attempt_at}.</p>
      ) : null}
      {job.error ? <p className="error">{job.error}</p> : null}
      <div className="pre">{JSON.stringify({ result: job.result ?? null, payload: job.payload ?? null }, null, 2)}</div>
    </>
  );
}
