import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CopyCode } from "../components/CopyCode";
import { CoreJobView } from "../components/CoreJobView";
import { PageHeader } from "../components/PageHeader";
import {
  JOB_WATCH_STORAGE_KEY,
  SURFACE_NOTES,
  followJob,
  ocrBatchBody,
  ocrDocumentBody,
  readWatchedJobIds,
  rememberJobId,
  type CoreJob,
  type OcrResult,
} from "../services/core";
import { explain, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

function remember(id: string) {
  const current = readWatchedJobIds(sessionStorage.getItem(JOB_WATCH_STORAGE_KEY));
  sessionStorage.setItem(JOB_WATCH_STORAGE_KEY, JSON.stringify(rememberJobId(current, id)));
}

export function OcrPanel() {
  const { settings } = useSettings();
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<OcrResult | null>(null);
  const [batchA, setBatchA] = useState("");
  const [batchB, setBatchB] = useState("");
  const [webhook, setWebhook] = useState("");
  const [job, setJob] = useState<CoreJob | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const single = useMemo(() => {
    if (file) return null;
    try {
      return ocrDocumentBody({ text, url });
    } catch {
      return null;
    }
  }, [file, text, url]);

  const batch = useMemo(() => {
    try {
      return ocrBatchBody([batchA, batchB], webhook);
    } catch {
      return null;
    }
  }, [batchA, batchB, webhook]);

  async function readOne() {
    setBusy(true);
    setErr("");
    setResult(null);
    try {
      if (file) {
        if (text.trim() || url.trim()) throw new Error("Send text, a url, or a file");
        const body = new FormData();
        body.set("file", file, file.name);
        setResult(await mgmtJson<OcrResult>(settings, "/v1/core/ocr", { method: "POST", body }));
      } else {
        const document = ocrDocumentBody({ text, url });
        setResult(
          await mgmtJson<OcrResult>(settings, "/v1/core/ocr", {
            method: "POST",
            body: JSON.stringify(document),
          }),
        );
      }
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function readBatch() {
    setBusy(true);
    setErr("");
    try {
      const accepted = await mgmtJson<CoreJob>(settings, "/v1/core/ocr/batch", {
        method: "POST",
        body: JSON.stringify(ocrBatchBody([batchA, batchB], webhook)),
      });
      remember(accepted.job_id);
      setJob(accepted);
      await followJob(
        (id) => mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(id)}`),
        accepted.job_id,
        setJob,
      );
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const calls: SnippetCall[] = [
    {
      id: "ocr",
      label: "Read one",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/ocr",
      json: single ?? { text: text || "hello" },
      ...(file
        ? {
            json: undefined,
            form: [{ name: "file", value: file.name, file: true }],
          }
        : {}),
    },
    {
      id: "ocr-batch",
      label: "Batch",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/ocr/batch",
      json: batch ?? { documents: [{ text: "one" }, { text: "two" }] },
    },
  ];

  return (
    <>
      <PageHeader
        title="OCR"
        subtitle="POST /v1/core/ocr reads one document on this request. POST /v1/core/ocr/batch returns job_id."
      />
      <p className="hint">{SURFACE_NOTES.ocr}</p>
      <PanelProjectField id="ocr-project" />
      {err ? <p className="error">{err}</p> : null}
      <div className="grid cols-2">
        <div className="card">
          <h2>One document</h2>
          <div className="field">
            <label htmlFor="ocr-text">Text</label>
            <textarea id="ocr-text" rows={6} value={text} onChange={(event) => setText(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="ocr-url">URL</label>
            <input
              id="ocr-url"
              value={url}
              placeholder="https://… text or PDF"
              onChange={(event) => setUrl(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="ocr-file">File</label>
            <input
              id="ocr-file"
              type="file"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
          </div>
          <button className="btn" type="button" disabled={busy} onClick={() => void readOne()}>
            {busy ? "Reading…" : "Read"}
          </button>
        </div>
        <div className="card">
          <h2>Result</h2>
          {result ? (
            <>
              <p>
                <span className={`pill ${result.engine === "none" ? "warn" : "ok"}`}>{result.engine}</span>{" "}
                <span className="meta">
                  source {result.source || "—"} · pixel_ocr {String(result.pixel_ocr)} · live_model{" "}
                  {String(result.live_model)}
                </span>
              </p>
              <p className="hint">{result.message}</p>
              {(result.pages || []).map((page) => (
                <div key={page.page}>
                  <div className="snippet-label">Page {page.page}</div>
                  <div className="pre">{page.text || "—"}</div>
                </div>
              ))}
            </>
          ) : (
            <p className="hint">The engine name on the response is the one that ran.</p>
          )}
        </div>
      </div>
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Batch</h2>
        <p className="hint">
          Each box is one document. The worker uses the same text and PDF engine. Watch the id on{" "}
          <Link to="/jobs">Jobs</Link>.
        </p>
        <div className="field">
          <label htmlFor="ocr-batch-a">Document 1</label>
          <textarea id="ocr-batch-a" rows={3} value={batchA} onChange={(event) => setBatchA(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="ocr-batch-b">Document 2</label>
          <textarea id="ocr-batch-b" rows={3} value={batchB} onChange={(event) => setBatchB(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="ocr-webhook">Webhook URL</label>
          <input id="ocr-webhook" value={webhook} placeholder="optional" onChange={(event) => setWebhook(event.target.value)} />
        </div>
        <button className="btn" type="button" disabled={busy} onClick={() => void readBatch()}>
          Queue batch
        </button>
        <div style={{ marginTop: "0.8rem" }}>
          <CoreJobView job={job} />
        </div>
      </div>
      <CopyCode hint="Samples use the text or URL in the form. A chosen file is sent as multipart." calls={calls} />
    </>
  );
}
