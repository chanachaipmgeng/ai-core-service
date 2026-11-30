import { useCallback, useEffect, useState } from "react";
import {
  SERVING_ENV_NAMES,
  SERVING_NOTE,
  servingConfigRows,
  type InferenceHealth,
} from "../services/core";
import { explain, mgmtJson } from "../services/ops";
import { useSettings } from "../state/SettingsContext";

export function ServingConfig({ health: provided }: { health?: InferenceHealth | null }) {
  const { settings } = useSettings();
  const [loaded, setLoaded] = useState<InferenceHealth | null>(null);
  const [err, setErr] = useState("");
  const health = provided === undefined ? loaded : provided;

  const load = useCallback(async () => {
    setErr("");
    setLoaded(await mgmtJson<InferenceHealth>(settings, "/v1/core/inference/health"));
  }, [settings]);

  useEffect(() => {
    if (provided !== undefined) return;
    void load().catch((error) => setErr(explain(error)));
  }, [provided, load]);

  const rows = servingConfigRows(health ?? null);

  return (
    <div className="card">
      <h2>GPU serving</h2>
      <p className="hint">{health?.note || SERVING_NOTE}</p>
      {err ? <p className="error">{err}</p> : null}
      {rows.map((row) => (
        <p key={row.name} className="meta">
          <code>{row.name}</code>{" "}
          <span className={`pill ${row.configured ? "ok" : "warn"}`}>
            {row.configured == null ? "unknown" : row.configured ? "configured" : "not configured"}
          </span>
        </p>
      ))}
      <p className="hint">
        Names: {SERVING_ENV_NAMES.join(", ")}. Set them on the BFF. When both VLLM_URL and TGI_URL are set, also set
        LLM_SERVING_BACKEND to vllm or tgi. This screen does not send a chat or infer request.
      </p>
    </div>
  );
}
