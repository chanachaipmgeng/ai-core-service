import { useState } from "react";
import { ApiError } from "../services/api";
import {
  type DatasetInfo,
  exportDataset,
  getDataset,
  importDataset,
  isDatasetId,
  safeEditorUrl,
} from "../services/datasets";
import type { ConsoleSettings } from "../services/settings";

type Props = {
  settings: ConsoleSettings;
  datasetId: string;
  onDatasetId: (id: string) => void;
  /** Called with the (unchanged) datasetUri after load or import. */
  onUri: (uri: string) => void;
};

function message(e: unknown): string {
  if (e instanceof ApiError) {
    try {
      const body = JSON.parse(e.body) as { detail?: { error?: { message?: string } } };
      const text = body.detail?.error?.message;
      if (text) return `${e.status}: ${text}`;
    } catch {
      /* fall through */
    }
    return `${e.message}\n${e.body}`;
  }
  return e instanceof Error ? e.message : String(e);
}

/** Send a staged dataset to an external editor and take the labeled zip back (ADR-019). */
export function AnnotateRoundTrip({ settings, datasetId, onDatasetId, onUri }: Props) {
  const [info, setInfo] = useState<DatasetInfo | null>(null);
  const [exportedRevision, setExportedRevision] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const valid = isDatasetId(datasetId);
  const editor = safeEditorUrl(info?.editorUrl);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setErr("");
    setNote("");
    try {
      await task();
    } catch (e) {
      setErr(message(e));
    } finally {
      setBusy(false);
    }
  }

  const load = () =>
    run(async () => {
      const next = await getDataset(settings, datasetId);
      setInfo(next);
      setExportedRevision(null);
      onUri(next.datasetUri);
    });

  const download = () =>
    run(async () => {
      const out = await exportDataset(settings, datasetId);
      const url = URL.createObjectURL(out.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = out.filename;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setExportedRevision(out.revision);
      setNote(`Downloaded ${out.filename}. Import it into the editor, label, then export YOLO.`);
      if (!info) setInfo(await getDataset(settings, datasetId));
    });

  const upload = (file: File | null) => {
    if (!file) return;
    void run(async () => {
      const expected = exportedRevision ?? info?.revision ?? null;
      const next = await importDataset(settings, datasetId, file, expected);
      setInfo(next);
      setExportedRevision(null);
      onUri(next.datasetUri);
      setNote(`Imported ${file.name} as revision ${next.revision}. datasetUri is unchanged.`);
    });
  };

  return (
    <div className="card" style={{ marginTop: "1rem" }}>
      <h2>Annotate round trip</h2>
      <p className="hint" style={{ marginBottom: "0.75rem" }}>
        Label in CVAT or Label Studio, not in core. 1) Download the staged tree. 2) Import it into the
        editor, label, and export YOLO. 3) Upload that zip here. The <code>datasetUri</code> stays the
        same, so train jobs pick up the labels.
      </p>
      <div className="field">
        <label htmlFor="annotate-dataset-id">datasetId</label>
        <input
          id="annotate-dataset-id"
          value={datasetId}
          placeholder="12 hex characters from Stage zip"
          spellCheck={false}
          onChange={(e) => {
            onDatasetId(e.target.value.trim());
            setInfo(null);
            setExportedRevision(null);
          }}
        />
      </div>
      <div className="row">
        <button className="btn secondary" type="button" disabled={busy || !valid} onClick={() => void load()}>
          Load
        </button>
        <button className="btn secondary" type="button" disabled={busy || !valid} onClick={() => void download()}>
          Download zip for editor
        </button>
        {editor ? (
          <a className="btn secondary" href={editor} target="_blank" rel="noopener noreferrer">
            Open editor
          </a>
        ) : null}
        <label className="btn" aria-disabled={busy || !valid}>
          Upload labeled zip
          <input
            type="file"
            accept=".zip,application/zip"
            hidden
            disabled={busy || !valid}
            onChange={(e) => {
              upload(e.target.files?.[0] || null);
              e.target.value = "";
            }}
          />
        </label>
      </div>
      {info ? (
        <p className="hint" style={{ marginTop: "0.75rem" }}>
          revision <strong>{info.revision}</strong> · {info.files ?? "?"} files · {info.bytes} bytes · last{" "}
          {info.source} {info.updatedAt || info.createdAt || ""}
          <br />
          <code>{info.datasetUri}</code>
          {exportedRevision ? (
            <>
              <br />
              Upload expects revision {exportedRevision}. A newer import makes it 409.
            </>
          ) : null}
          {!editor ? (
            <>
              <br />
              Set <code>ANNOTATE_EDITOR_URL</code> on the registry to show an editor link.
            </>
          ) : null}
        </p>
      ) : null}
      {note ? <p className="hint">{note}</p> : null}
      {err ? <p className="error">{err}</p> : null}
    </div>
  );
}
