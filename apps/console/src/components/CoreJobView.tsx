import type { CoreJob } from "../services/core";
import { isTerminalJob } from "../services/core";

export function CoreJobView({ job }: { job: CoreJob | null }) {
  if (!job) return <p className="hint">No job yet. Submit work or look one up by id.</p>;
  const pill = job.status === "succeeded" ? "ok" : isTerminalJob(job.status) ? "bad" : "warn";
  return (
    <>
      <p>
        <code>{job.job_id}</code> <span className={`pill ${pill}`}>{job.status}</span>{" "}
        <span className="meta">
          {job.type} · {job.project_id}
        </span>
      </p>
      {job.error ? <p className="error">{job.error}</p> : null}
      <div className="pre">{JSON.stringify({ result: job.result ?? null, payload: job.payload ?? null }, null, 2)}</div>
    </>
  );
}
