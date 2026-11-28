import { useCallback, useEffect, useState } from "react";
import { pingProcess } from "../services/api";
import { CORE_PROCESSES, type ProcessId } from "../services/catalog";
import { useSettings } from "../state/SettingsContext";

type Ping = { ok: boolean; health: unknown; ready: unknown; error?: string };

export function OverviewPanel() {
  const { settings } = useSettings();
  const [status, setStatus] = useState<Record<ProcessId, Ping | null>>({
    gateway: null,
    face: null,
    vision: null,
    registry: null,
  });
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    const entries = await Promise.all(
      CORE_PROCESSES.map(async (p) => [p.id, await pingProcess(settings, p.id)] as const),
    );
    setStatus(Object.fromEntries(entries) as Record<ProcessId, Ping>);
    setLoading(false);
  }, [settings]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <>
      <h1>Overview</h1>
      <p className="sub">Health and readiness for every registered core process.</p>
      <div className="row" style={{ marginBottom: "1rem" }}>
        <button className="btn" type="button" onClick={() => void refresh()} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      </div>
      <div className="grid cols-4">
        {CORE_PROCESSES.map((p) => {
          const s = status[p.id];
          const ok = s?.ok;
          return (
            <div className="card" key={p.id}>
              <h2>
                {p.name}{" "}
                <span className={`pill ${ok ? "ok" : "bad"}`}>
                  {s == null ? "…" : ok ? "up" : "down"}
                </span>
              </h2>
              <div className="pre">{JSON.stringify({ health: s?.health, ready: s?.ready, error: s?.error }, null, 2)}</div>
            </div>
          );
        })}
      </div>
    </>
  );
}
