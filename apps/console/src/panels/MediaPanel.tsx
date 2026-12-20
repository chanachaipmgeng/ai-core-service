import { useCallback, useEffect, useRef, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import {
  MEDIA_BOUNDARY,
  type MediaImage,
  type MediaKind,
  type MediaList,
} from "../services/media";
import { CopyToProject } from "../components/CopyToProject";
import { explain, mgmtBlob, mgmtJson, type ProjectRow } from "../services/ops";
import { useActiveProjectId, usePanelProject } from "../shell/ActiveProject";
import { fillPanelProject } from "../shell/panelProject";
import { useSettings } from "../state/SettingsContext";

const KINDS: { id: MediaKind; title: string; hint: string }[] = [
  {
    id: "dataset",
    title: "Training images",
    hint: "Images for this project. Stage a zip in the Train lab when you need a datasetUri.",
  },
  {
    id: "gallery",
    title: "Face gallery",
    hint: "Ops face images for this project. Not enroll, 1:N search, or attendance.",
  },
  {
    id: "generated",
    title: "Generated assets",
    hint: "Nano Banana 3 images stored for this project. Development assets, not the product gallery.",
  },
];

export function MediaPanel() {
  const { settings } = useSettings();
  const shellProjectId = useActiveProjectId();
  const shellRef = useRef(shellProjectId);
  shellRef.current = shellProjectId;
  const [projects, setProjects] = useState<ProjectRow[]>([]);
  const [projectId, setProjectId] = usePanelProject();
  const [lists, setLists] = useState<Record<MediaKind, MediaImage[]>>({ dataset: [], gallery: [], generated: [] });
  const [note, setNote] = useState(MEDIA_BOUNDARY);
  const [backend, setBackend] = useState("");
  const [previews, setPreviews] = useState<Record<string, string>>({});
  const [labels, setLabels] = useState<Record<MediaKind, string>>({ dataset: "", gallery: "", generated: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setErr("");
    const directory = await mgmtJson<{ items: ProjectRow[] }>(settings, "/v1/mgmt/projects");
    const items = directory.items || [];
    setProjects(items);
    setProjectId((prev) => {
      if (prev) return prev;
      const filled = fillPanelProject(shellRef.current, "");
      if (filled) return filled;
      return items.find((row) => row.source === "store")?.projectId || "";
    });
  }, [settings]);

  const loadImages = useCallback(
    async (project: string) => {
      if (!project) {
        setLists({ dataset: [], gallery: [], generated: [] });
        setBackend("");
        return;
      }
      const [dataset, gallery, generated] = await Promise.all(
        (["dataset", "gallery", "generated"] as const).map((kind) =>
          mgmtJson<MediaList>(
            settings,
            `/v1/mgmt/media?project_id=${encodeURIComponent(project)}&kind=${kind}`,
          ),
        ),
      );
      setLists({
        dataset: dataset.items || [],
        gallery: gallery.items || [],
        generated: generated.items || [],
      });
      setNote(dataset.note || MEDIA_BOUNDARY);
      setBackend(dataset.artifactBackend || "");
    },
    [settings],
  );

  useEffect(() => {
    void load().catch((error) => setErr(explain(error)));
  }, [load]);

  useEffect(() => {
    void loadImages(projectId).catch((error) => setErr(explain(error)));
  }, [loadImages, projectId]);

  const previewKey = [...lists.dataset, ...lists.gallery, ...lists.generated].map((item) => item.imageId).join(",");

  useEffect(() => {
    if (!projectId) {
      setPreviews({});
      return;
    }
    let cancelled = false;
    const created: string[] = [];
    const images = [...lists.dataset, ...lists.gallery, ...lists.generated];
    void (async () => {
      const next: Record<string, string> = {};
      for (const image of images) {
        try {
          const blob = await mgmtBlob(
            settings,
            `/v1/mgmt/media/${encodeURIComponent(image.imageId)}/content?project_id=${encodeURIComponent(projectId)}`,
          );
          const url = URL.createObjectURL(blob);
          created.push(url);
          next[image.imageId] = url;
        } catch {
          /* metadata still lists the image when the blob is gone */
        }
      }
      if (!cancelled) setPreviews(next);
    })();
    return () => {
      cancelled = true;
      for (const url of created) URL.revokeObjectURL(url);
    };
  }, [lists.dataset, lists.gallery, lists.generated, previewKey, projectId, settings]);

  async function upload(kind: MediaKind, file: File | undefined) {
    if (!projectId || !file) return;
    setBusy(true);
    setErr("");
    try {
      const body = new FormData();
      body.set("projectId", projectId);
      body.set("kind", kind);
      body.set("label", labels[kind]);
      body.set("file", file, file.name);
      await mgmtJson(settings, "/v1/mgmt/media", { method: "POST", body });
      setLabels((prev) => ({ ...prev, [kind]: "" }));
      await loadImages(projectId);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function remove(image: MediaImage) {
    setBusy(true);
    setErr("");
    try {
      await mgmtJson(
        settings,
        `/v1/mgmt/media/${encodeURIComponent(image.imageId)}?project_id=${encodeURIComponent(image.projectId)}`,
        { method: "DELETE" },
      );
      await loadImages(projectId);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Datasets & gallery"
        subtitle="Upload and list training images and a face gallery for one project. Files use the registry artifact path. This screen is not the product source of truth."
      />
      {err ? <p className="error">{err}</p> : null}
      <div className="card" style={{ marginBottom: "1rem" }}>
        <div className="field">
          <label htmlFor="media-project">Project</label>
          <select id="media-project" value={projectId} onChange={(event) => setProjectId(event.target.value)}>
            <option value="">Select a store project</option>
            {projects
              .filter((row) => row.source === "store")
              .map((row) => (
                <option key={row.projectId} value={row.projectId}>
                  {row.projectId}
                  {row.name && row.name !== row.projectId ? ` — ${row.name}` : ""}
                </option>
              ))}
            {projectId && !projects.some((row) => row.projectId === projectId && row.source === "store") ? (
              <option value={projectId}>{projectId}</option>
            ) : null}
          </select>
        </div>
        <p className="hint">{note}</p>
        {backend ? (
          <p className="hint">
            Artifact backend: <code>{backend}</code>. Removing a row keeps the blob.
          </p>
        ) : null}
        {!projectId ? <p className="hint">Create a project on the Projects screen before uploading.</p> : null}
      </div>
      <div className="grid cols-2">
        {KINDS.map((section) => (
          <section className="card" key={section.id}>
            <h2>
              {section.title} ({lists[section.id].length})
            </h2>
            <p className="hint">{section.hint}</p>
            <div className="field">
              <label htmlFor={`label-${section.id}`}>
                {section.id === "gallery" ? "Person label" : section.id === "generated" ? "Asset label" : "Class label"}
              </label>
              <input
                id={`label-${section.id}`}
                value={labels[section.id]}
                onChange={(event) => setLabels((prev) => ({ ...prev, [section.id]: event.target.value }))}
                placeholder="optional"
                disabled={!projectId || busy}
              />
            </div>
            <div className="row">
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp,image/gif"
                disabled={!projectId || busy}
                aria-label={`Upload ${section.title}`}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  void upload(section.id, file);
                }}
              />
            </div>
            {lists[section.id].length === 0 ? <p className="hint">No images for this project.</p> : null}
            {lists[section.id].length > 0 ? (
              <table className="ops-table">
                <thead>
                  <tr>
                    <th>Image</th>
                    <th>Name</th>
                    <th>Bytes</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {lists[section.id].map((image) => (
                    <tr key={image.imageId}>
                      <td>
                        {previews[image.imageId] ? (
                          <img className="media-thumb" src={previews[image.imageId]} alt={image.label || image.filename} />
                        ) : (
                          <span className="hint">no preview</span>
                        )}
                      </td>
                      <td>
                        <strong>{image.label || image.filename}</strong>
                        <div className="meta">{image.storageUri}</div>
                        <CopyToProject
                          settings={settings}
                          kind="media"
                          fromProjectId={image.projectId}
                          id={image.imageId}
                          projects={projects}
                          label={image.label || image.filename}
                        />
                      </td>
                      <td>{image.bytes}</td>
                      <td>
                        <button className="btn secondary" type="button" disabled={busy} onClick={() => void remove(image)}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
          </section>
        ))}
      </div>
    </>
  );
}
