import { useState } from "react";
import { copyTargets, copyToProject, type CopyKind } from "../services/copy";
import { explain, type ProjectRow } from "../services/ops";
import type { ConsoleSettings } from "../services/settings";

type Props = {
  settings: ConsoleSettings;
  kind: CopyKind;
  fromProjectId: string;
  id: string;
  projects: ProjectRow[];
  label: string;
  onCopied?: (toProjectId: string) => void;
};

/** One row's "copy to another project" control (ADR-020). Needs a service key. */
export function CopyToProject({ settings, kind, fromProjectId, id, projects, label, onCopied }: Props) {
  const [target, setTarget] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const targets = copyTargets(projects, fromProjectId, kind);
  if (!fromProjectId || targets.length === 0) return null;

  async function copy() {
    setBusy(true);
    setNote("");
    try {
      const result = await copyToProject(settings, kind, fromProjectId, target, [id]);
      setNote(`Copied to ${result.toProjectId}`);
      onCopied?.(result.toProjectId);
      setTarget("");
    } catch (error) {
      setNote(explain(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="row" style={{ marginTop: "0.35rem", gap: "0.35rem" }}>
      <select
        aria-label={`Copy ${label} to project`}
        value={target}
        disabled={busy}
        onChange={(event) => setTarget(event.target.value)}
      >
        <option value="">Copy to…</option>
        {targets.map((row) => (
          <option key={row.projectId} value={row.projectId}>
            {row.projectId}
          </option>
        ))}
      </select>
      <button className="btn secondary" type="button" disabled={busy || !target} onClick={() => void copy()}>
        Copy
      </button>
      {note ? <span className="meta">{note}</span> : null}
    </div>
  );
}
