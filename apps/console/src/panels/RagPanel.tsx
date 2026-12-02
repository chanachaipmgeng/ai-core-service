import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { CopyCode } from "../components/CopyCode";
import { CopyToProject } from "../components/CopyToProject";
import { CoreJobView } from "../components/CoreJobView";
import { PageHeader } from "../components/PageHeader";
import {
  JOB_WATCH_STORAGE_KEY,
  SURFACE_NOTES,
  followJob,
  ragDocumentBody,
  ragIngestBody,
  ragQueryBody,
  readWatchedJobIds,
  rememberJobId,
  type CoreJob,
  type RagDocument,
  type RagQueryResult,
} from "../services/core";
import { explain, mgmtJson, type ProjectRow } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

function remember(id: string) {
  const current = readWatchedJobIds(sessionStorage.getItem(JOB_WATCH_STORAGE_KEY));
  sessionStorage.setItem(JOB_WATCH_STORAGE_KEY, JSON.stringify(rememberJobId(current, id)));
}

export function RagPanel() {
  const { settings } = useSettings();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [documents, setDocuments] = useState<RagDocument[]>([]);
  const [index, setIndex] = useState("memory");
  const [projectId, setProjectId] = useState("");
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [matches, setMatches] = useState<RagQueryResult | null>(null);
  const [batchTitle, setBatchTitle] = useState("");
  const [batchText, setBatchText] = useState("");
  const [job, setJob] = useState<CoreJob | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  // Copy targets come from /v1/mgmt/projects, which only a service key can read.
  // With a project key this stays empty and the copy control is hidden.
  const [projects, setProjects] = useState<ProjectRow[]>([]);

  const load = useCallback(async () => {
    const body = await mgmtJson<{ project_id: string; index: string; documents: RagDocument[] }>(
      settings,
      "/v1/core/rag/documents",
    );
    setDocuments(body.documents || []);
    setIndex(body.index || "memory");
    setProjectId(body.project_id || "");
  }, [settings]);

  useEffect(() => {
    void load().catch((error) => setErr(explain(error)));
  }, [load]);

  useEffect(() => {
    mgmtJson<{ items: ProjectRow[] }>(settings, "/v1/mgmt/projects")
      .then((body) => setProjects(body.items || []))
      .catch(() => setProjects([]));
  }, [settings]);

  const ingest = useMemo(() => {
    try {
      return ragDocumentBody(title, text);
    } catch {
      return null;
    }
  }, [title, text]);

  const queryBody = useMemo(() => {
    try {
      return ragQueryBody(query, topK);
    } catch {
      return null;
    }
  }, [query, topK]);

  async function addDocument() {
    setBusy(true);
    setErr("");
    try {
      await mgmtJson(settings, "/v1/core/rag/documents", {
        method: "POST",
        body: JSON.stringify(ragDocumentBody(title, text)),
      });
      setText("");
      await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function remove(documentId: string) {
    setBusy(true);
    setErr("");
    try {
      await mgmtJson(settings, `/v1/core/rag/documents/${encodeURIComponent(documentId)}`, { method: "DELETE" });
      await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function runQuery() {
    setBusy(true);
    setErr("");
    try {
      setMatches(
        await mgmtJson<RagQueryResult>(settings, "/v1/core/rag/query", {
          method: "POST",
          body: JSON.stringify(ragQueryBody(query, topK)),
        }),
      );
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function queueIngest() {
    setBusy(true);
    setErr("");
    try {
      const accepted = await mgmtJson<CoreJob>(settings, "/v1/core/rag/ingest", {
        method: "POST",
        body: JSON.stringify(ragIngestBody([{ title: batchTitle, text: batchText }], "")),
      });
      remember(accepted.job_id);
      setJob(accepted);
      await followJob(
        (id) => mgmtJson<CoreJob>(settings, `/v1/core/jobs/${encodeURIComponent(id)}`),
        accepted.job_id,
        setJob,
      );
      await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const calls: SnippetCall[] = [
    {
      id: "rag-doc",
      label: "Ingest one",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/rag/documents",
      json: ingest ?? { title, text: text || "boxes on the dock" },
    },
    {
      id: "rag-query",
      label: "Query",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/rag/query",
      json: queryBody ?? { query: query || "boxes", top_k: topK },
    },
  ];

  return (
    <>
      <PageHeader
        title="RAG"
        subtitle={`Index ${index}${projectId ? ` · project ${projectId}` : ""}. Embed, chunk, and cosine-plus-lexical rerank for this key.`}
        actions={
          <button className="btn" type="button" disabled={busy} onClick={() => void load().catch((error) => setErr(explain(error)))}>
            Refresh
          </button>
        }
      />
      <p className="hint">{SURFACE_NOTES.rag}</p>
      <PanelProjectField id="rag-project" />
      {err ? <p className="error">{err}</p> : null}
      <div className="grid cols-2">
        <div className="card">
          <h2>Ingest one document</h2>
          <div className="field">
            <label htmlFor="rag-title">Title</label>
            <input id="rag-title" value={title} onChange={(event) => setTitle(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="rag-text">Text</label>
            <textarea id="rag-text" rows={6} value={text} onChange={(event) => setText(event.target.value)} />
          </div>
          <button className="btn" type="button" disabled={busy} onClick={() => void addDocument()}>
            Store
          </button>
        </div>
        <div className="card">
          <h2>Query</h2>
          <div className="field">
            <label htmlFor="rag-query">Query</label>
            <textarea id="rag-query" rows={3} value={query} onChange={(event) => setQuery(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="rag-topk">top_k</label>
            <input
              id="rag-topk"
              type="number"
              min={1}
              max={20}
              value={topK}
              onChange={(event) => setTopK(Number(event.target.value))}
            />
          </div>
          <button className="btn" type="button" disabled={busy} onClick={() => void runQuery()}>
            Search
          </button>
          {matches ? (
            <>
              <p className="hint">
                reranker {matches.reranker}
                {matches.embed?.engine ? ` · embed ${matches.embed.engine}` : ""}
                {matches.warning ? ` · ${matches.warning}` : ""}
              </p>
              {matches.matches.length === 0 ? <p className="hint">No chunks matched this project.</p> : null}
              {matches.matches.map((match) => (
                <div key={`${match.document_id}-${match.chunk_id || match.score}`}>
                  <div className="snippet-label">
                    {match.title || match.document_id} · {match.score}
                  </div>
                  <div className="pre">{match.text}</div>
                </div>
              ))}
            </>
          ) : null}
        </div>
      </div>
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Documents</h2>
        {documents.length === 0 ? <p className="hint">This project has no documents in the index.</p> : null}
        {documents.length > 0 ? (
          <table className="ops-table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Chunks</th>
                <th>Engine</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {documents.map((row) => (
                <tr key={row.document_id}>
                  <td>
                    {row.title || "—"}
                    <div className="meta">{row.document_id}</div>
                  </td>
                  <td>{row.chunks ?? "—"}</td>
                  <td>{row.engine || "—"}</td>
                  <td>
                    <button className="btn secondary" type="button" disabled={busy} onClick={() => void remove(row.document_id)}>
                      Delete
                    </button>
                    <CopyToProject
                      settings={settings}
                      kind="rag"
                      fromProjectId={projectId}
                      id={row.document_id}
                      projects={projects}
                      label={row.title || row.document_id}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </div>
      <div className="card" style={{ marginTop: "1rem" }}>
        <h2>Queued ingest</h2>
        <p className="hint">
          POST /v1/core/rag/ingest returns job_id and requires the rag scope. The same index is updated. See{" "}
          <Link to="/jobs">Jobs</Link>.
        </p>
        <div className="field">
          <label htmlFor="rag-batch-title">Title</label>
          <input id="rag-batch-title" value={batchTitle} onChange={(event) => setBatchTitle(event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="rag-batch-text">Text</label>
          <textarea id="rag-batch-text" rows={4} value={batchText} onChange={(event) => setBatchText(event.target.value)} />
        </div>
        <button className="btn" type="button" disabled={busy} onClick={() => void queueIngest()}>
          Queue ingest
        </button>
        <div style={{ marginTop: "0.8rem" }}>
          <CoreJobView job={job} />
        </div>
      </div>
      <CopyCode hint="Samples call the BFF RAG routes with the form text." calls={calls} />
    </>
  );
}
