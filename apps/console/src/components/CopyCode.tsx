import { useEffect, useState } from "react";
import { buildSnippets, type SnippetCall, type Snippets } from "../services/snippets";

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to the selection copy */
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "true");
  area.style.position = "fixed";
  area.style.left = "-9999px";
  document.body.appendChild(area);
  area.select();
  const ok = document.execCommand("copy");
  area.remove();
  return ok;
}

export function CopyCode({ hint, calls }: { hint: string; calls: SnippetCall[] }) {
  const [active, setActive] = useState(calls[0]?.id ?? "");
  const [copied, setCopied] = useState("");
  useEffect(() => {
    if (!calls.some((call) => call.id === active)) {
      setActive(calls[0]?.id ?? "");
    }
  }, [active, calls]);
  const current = calls.find((call) => call.id === active) ?? calls[0];
  if (!current) return null;
  const snippets = buildSnippets(current);

  async function copy(lang: keyof Snippets) {
    const ok = await copyText(snippets[lang]);
    setCopied(ok ? lang : "failed");
  }

  return (
    <div className="card" style={{ marginTop: "1rem" }}>
      <h2>Copy code</h2>
      <p className="hint">{hint}</p>
      {calls.length > 1 ? (
        <div className="field">
          <label htmlFor={`copy-${current.process}-${current.id}`}>Request</label>
          <select
            id={`copy-${current.process}-${current.id}`}
            value={current.id}
            onChange={(event) => setActive(event.target.value)}
          >
            {calls.map((call) => (
              <option key={call.id} value={call.id}>
                {call.label}
              </option>
            ))}
          </select>
        </div>
      ) : null}
      <div className="row">
        <button className="btn secondary" type="button" onClick={() => void copy("curl")}>
          {copied === "curl" ? "Copied cURL" : "Copy cURL"}
        </button>
        <button className="btn secondary" type="button" onClick={() => void copy("python")}>
          {copied === "python" ? "Copied Python" : "Copy Python"}
        </button>
        <button className="btn secondary" type="button" onClick={() => void copy("javascript")}>
          {copied === "javascript" ? "Copied JS" : "Copy JS"}
        </button>
      </div>
      {copied === "failed" ? <p className="error">Clipboard was blocked. Select the sample below.</p> : null}
      <div className="snippet-label">cURL</div>
      <div className="pre">{snippets.curl}</div>
      <div className="snippet-label">Python</div>
      <div className="pre">{snippets.python}</div>
      <div className="snippet-label">JavaScript</div>
      <div className="pre">{snippets.javascript}</div>
    </div>
  );
}
