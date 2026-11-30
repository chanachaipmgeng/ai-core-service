import { usePanelProject } from "./ActiveProject";

/** The panel's own project input, filled from the shell select. */
export function PanelProjectField({ id }: { id: string }) {
  const [projectId, setProjectId] = usePanelProject();
  return (
    <div className="card" style={{ marginBottom: "1rem" }}>
      <div className="field max-w-md" style={{ marginBottom: 0 }}>
        <label htmlFor={id}>Project</label>
        <input
          id={id}
          value={projectId}
          autoComplete="off"
          onChange={(event) => setProjectId(event.target.value)}
        />
      </div>
    </div>
  );
}
