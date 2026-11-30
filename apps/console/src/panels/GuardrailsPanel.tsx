import { useMemo, useState } from "react";
import { CopyCode } from "../components/CopyCode";
import { PageHeader } from "../components/PageHeader";
import {
  SURFACE_NOTES,
  guardrailCheckBody,
  guardrailEvalBody,
  type GuardrailCheck,
  type GuardrailEval,
} from "../services/core";
import { explain, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { PanelProjectField } from "../shell/PanelProjectField";
import { useSettings } from "../state/SettingsContext";

export function GuardrailsPanel() {
  const { settings } = useSettings();
  const [text, setText] = useState("");
  const [check, setCheck] = useState<GuardrailCheck | null>(null);
  const [modelKey, setModelKey] = useState("");
  const [version, setVersion] = useState("");
  const [blockPromote, setBlockPromote] = useState(true);
  const [evaluation, setEvaluation] = useState<GuardrailEval | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const checkBody = useMemo(() => {
    try {
      return guardrailCheckBody(text);
    } catch {
      return null;
    }
  }, [text]);

  const evalBody = useMemo(() => {
    try {
      return guardrailEvalBody(modelKey, version, blockPromote);
    } catch {
      return null;
    }
  }, [blockPromote, modelKey, version]);

  async function runCheck() {
    setBusy(true);
    setErr("");
    try {
      setCheck(
        await mgmtJson<GuardrailCheck>(settings, "/v1/core/guardrails/check", {
          method: "POST",
          body: JSON.stringify(guardrailCheckBody(text)),
        }),
      );
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function runEval() {
    setBusy(true);
    setErr("");
    try {
      setEvaluation(
        await mgmtJson<GuardrailEval>(settings, "/v1/core/guardrails/eval", {
          method: "POST",
          body: JSON.stringify(guardrailEvalBody(modelKey, version, blockPromote)),
        }),
      );
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function loadEval() {
    setBusy(true);
    setErr("");
    try {
      const body = guardrailEvalBody(modelKey, version, blockPromote);
      const params = new URLSearchParams({ model_key: body.model_key, version: body.version });
      setEvaluation(await mgmtJson<GuardrailEval>(settings, `/v1/core/guardrails/eval?${params.toString()}`));
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const calls: SnippetCall[] = [
    {
      id: "guard-check",
      label: "Check",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/guardrails/check",
      json: checkBody ?? { text: text || "count the boxes" },
    },
    {
      id: "guard-eval",
      label: "Eval",
      origin: snippetOrigin(settings.mgmtUrl),
      process: "bff",
      method: "POST",
      path: "/v1/core/guardrails/eval",
      json: evalBody ?? { model_key: "people", version: "1", block_promote: true },
    },
  ];

  return (
    <>
      <PageHeader
        title="Guardrails"
        subtitle="Rule checks for PII and prompt injection, and the pre-promote eval stored for this project."
      />
      <p className="hint">{SURFACE_NOTES.guardrails}</p>
      <PanelProjectField id="guard-project" />
      {err ? <p className="error">{err}</p> : null}
      <div className="grid cols-2">
        <div className="card">
          <h2>Check text</h2>
          <div className="field">
            <label htmlFor="guard-text">Text</label>
            <textarea id="guard-text" rows={6} value={text} onChange={(event) => setText(event.target.value)} />
          </div>
          <button className="btn" type="button" disabled={busy} onClick={() => void runCheck()}>
            Check
          </button>
          {check ? (
            <>
              <p>
                <span className={`pill ${check.action === "allow" ? "ok" : "bad"}`}>{check.action}</span>{" "}
                <span className="meta">
                  engine {check.engine} · model_invoked {String(check.model_invoked)}
                </span>
              </p>
              <div className="snippet-label">Findings are spans</div>
              <div className="pre">
                {JSON.stringify({ pii: check.pii, injection: check.injection }, null, 2)}
              </div>
            </>
          ) : (
            <p className="hint">Findings are character spans. The secret itself is left out of the response.</p>
          )}
        </div>
        <div className="card">
          <h2>Pre-promote eval</h2>
          <p className="hint">Leave cases off the request to run the built-in suite. The model is not called.</p>
          <div className="field">
            <label htmlFor="guard-model">Model key</label>
            <input id="guard-model" value={modelKey} onChange={(event) => setModelKey(event.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="guard-version">Version</label>
            <input id="guard-version" value={version} onChange={(event) => setVersion(event.target.value)} />
          </div>
          <label className="hint" style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
            <input
              type="checkbox"
              checked={blockPromote}
              onChange={(event) => setBlockPromote(event.target.checked)}
            />
            block_promote
          </label>
          <div className="row" style={{ marginTop: "0.8rem" }}>
            <button className="btn" type="button" disabled={busy} onClick={() => void runEval()}>
              Run built-in eval
            </button>
            <button className="btn secondary" type="button" disabled={busy} onClick={() => void loadEval()}>
              Load stored
            </button>
          </div>
          {evaluation ? (
            <>
              <p>
                <span className={`pill ${evaluation.passed ? "ok" : "bad"}`}>{evaluation.passed ? "passed" : "failed"}</span>{" "}
                <span className="meta">
                  {evaluation.model_key}@{evaluation.version} · block_promote {String(evaluation.block_promote)}
                </span>
              </p>
              {evaluation.cases?.length ? (
                <table className="ops-table">
                  <thead>
                    <tr>
                      <th>Case</th>
                      <th>Expect</th>
                      <th>Action</th>
                      <th>Passed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evaluation.cases.map((item) => (
                      <tr key={`${item.name}-${item.expect}`}>
                        <td>{item.name || "—"}</td>
                        <td>{item.expect}</td>
                        <td>{item.action}</td>
                        <td>{String(item.passed)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : null}
            </>
          ) : null}
        </div>
      </div>
      <CopyCode hint="Check sends the text in the box. Eval sends model_key, version, and block_promote, and lets the BFF use its built-in cases." calls={calls} />
    </>
  );
}
