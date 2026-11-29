import { useEffect, useState } from "react";
import { historyError, listHistory, type PlaygroundEvent, type PlaygroundLab } from "../services/history";
import { useSettings } from "../state/SettingsContext";

export function LabHistory({ lab, tick }: { lab?: PlaygroundLab; tick: number }) {
  const { settings } = useSettings();
  const [items, setItems] = useState<PlaygroundEvent[]>([]);
  const [err, setErr] = useState("");
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");

  useEffect(() => {
    let cancelled = false;
    void listHistory(settings, lab)
      .then((rows) => {
        if (cancelled) return;
        setItems(rows);
        setErr("");
        setLeft((cur) => cur || rows[1]?.id || rows[0]?.id || "");
        setRight((cur) => cur || rows[0]?.id || "");
      })
      .catch((e) => {
        if (!cancelled) setErr(historyError(e));
      });
    return () => {
      cancelled = true;
    };
  }, [settings, lab, tick]);

  const a = items.find((item) => item.id === left);
  const b = items.find((item) => item.id === right);

  return (
    <div className="card" style={{ marginTop: "1rem" }}>
      <h2>Test history{lab ? ` · ${lab}` : ""}</h2>
      <p className="hint">
        Saved on the registry for ops comparison. Prompts and short responses only — not a tenant gallery or dataset.
      </p>
      {err ? <p className="error">{err}</p> : null}
      {items.length === 0 && !err ? <p className="hint">No saved runs yet.</p> : null}
      {items.length > 0 ? (
        <div className="history-list">
          {items.map((item) => (
            <div className="history-item" key={item.id}>
              <div className="row" style={{ gap: "0.45rem", alignItems: "center" }}>
                <span className={`pill ${item.ok ? "ok" : "bad"}`}>{item.ok ? "ok" : "fail"}</span>
                <span className="pill">{item.lab}</span>
                <strong>{item.action}</strong>
                <span className="meta">{item.createdAt}</span>
              </div>
              <div className="meta" style={{ marginTop: "0.35rem" }}>
                {item.summary}
              </div>
            </div>
          ))}
        </div>
      ) : null}
      {items.length >= 1 ? (
        <div style={{ marginTop: "0.9rem" }}>
          <h2>Compare</h2>
          <div className="row">
            <label className="field" style={{ flex: 1 }}>
              A
              <select value={left} onChange={(e) => setLeft(e.target.value)}>
                {items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.createdAt} · {item.action}
                  </option>
                ))}
              </select>
            </label>
            <label className="field" style={{ flex: 1 }}>
              B
              <select value={right} onChange={(e) => setRight(e.target.value)}>
                {items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.createdAt} · {item.action}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="compare-grid">
            <ComparePane title="A" event={a} />
            <ComparePane title="B" event={b} />
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ComparePane({ title, event }: { title: string; event?: PlaygroundEvent }) {
  if (!event) return <div className="pre">—</div>;
  return (
    <div>
      <div className="meta">
        {title} · {event.summary}
      </div>
      <div className="pre" style={{ marginTop: "0.35rem" }}>
        {event.requestPreview ? `request\n${event.requestPreview}\n\n` : ""}
        {event.responsePreview || "—"}
      </div>
    </div>
  );
}
