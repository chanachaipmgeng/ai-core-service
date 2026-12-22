import { useCallback, useEffect, useState } from "react";
import { ArrowDown, ArrowUp, KeySquare, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { PageHeader } from "../components/PageHeader";
import { BentoCard, BentoGrid, MetricRibbon } from "../components/bento";
import { explain } from "../services/ops";
import {
  addProviderKey,
  deleteProviderKey,
  keysFor,
  listProviderKeys,
  swapPriorities,
  testProviderKey,
  testSummary,
  updateProviderKey,
  type ProviderId,
  type ProviderInfo,
  type ProviderKeyRow,
} from "../services/providerKeys";
import { useSettings } from "../state/SettingsContext";

/**
 * Upstream provider keys for the gateway (ADR-026): several keys per provider, tried in order.
 * A 401/402/403/429 from the provider moves the gateway to the next key. Keys are write-only here.
 */
export function ProviderKeysPanel() {
  const { settings } = useSettings();
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [rows, setRows] = useState<ProviderKeyRow[]>([]);
  const [provider, setProvider] = useState<ProviderId>("google");
  const [label, setLabel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    const body = await listProviderKeys(settings);
    setProviders(body.providers || []);
    setRows(body.keys || []);
  }, [settings]);

  useEffect(() => {
    void load().catch((error) => setErr(explain(error)));
  }, [load]);

  async function run(action: () => Promise<unknown>, done?: string) {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      await action();
      await load();
      if (done) setMsg(done);
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  function add() {
    const value = apiKey.trim();
    if (!value) return;
    void run(async () => {
      await addProviderKey(settings, { provider, apiKey: value, label: label.trim() || undefined });
      setApiKey("");
      setLabel("");
    }, "Key stored. The gateway picks it up within about 30 seconds.");
  }

  function move(ordered: ProviderKeyRow[], keyId: string, direction: -1 | 1) {
    const patches = swapPriorities(ordered, keyId, direction);
    if (!patches.length) return;
    void run(async () => {
      for (const patch of patches) await updateProviderKey(settings, patch.keyId, { priority: patch.priority });
    });
  }

  function remove(row: ProviderKeyRow) {
    if (!window.confirm(`Delete "${row.label}" (${row.masked})? The gateway stops using it on its next refresh.`)) return;
    void run(() => deleteProviderKey(settings, row.keyId), "Key deleted.");
  }

  function replace(row: ProviderKeyRow) {
    const value = window.prompt(`New key for "${row.label}" (stored encrypted, shown masked):`)?.trim();
    if (!value) return;
    void run(() => updateProviderKey(settings, row.keyId, { apiKey: value }), "Key replaced.");
  }

  function rename(row: ProviderKeyRow) {
    const value = window.prompt("Label", row.label)?.trim();
    if (!value || value === row.label) return;
    void run(() => updateProviderKey(settings, row.keyId, { label: value }));
  }

  const total = rows.length;
  const enabled = rows.filter((row) => row.enabled).length;
  const failing = rows.filter((row) => row.lastTestOk === false).length;

  return (
    <>
      <PageHeader
        eyebrow="OPERATE"
        tone="cyan"
        title="Provider keys"
        subtitle="One place for upstream AI keys (Google Gemini, OpenAI, ElevenLabs). Every product that calls the gateway uses them. Keys are encrypted at rest and never shown again."
      />

      <MetricRibbon
        items={[
          { id: "total", label: "Stored keys", value: total, tone: "cyan" },
          { id: "enabled", label: "Enabled", value: enabled, tone: "emerald" },
          { id: "failing", label: "Last test failed", value: failing, tone: failing ? "rose" : "slate" },
          { id: "providers", label: "Providers", value: providers.length, tone: "violet" },
        ]}
      />

      {err ? (
        <p className="error" role="alert">
          {err}
        </p>
      ) : null}
      {msg ? (
        <p className="hint" role="status">
          {msg}
        </p>
      ) : null}

      <BentoGrid>
        <BentoCard
          colSpan="col-span-12 lg:col-span-5"
          tone="violet"
          title="Add a key"
          subtitle="Write-only: after saving, only the last four characters are shown"
          icon={<Plus size={17} />}
        >
          <div className="field">
            <label htmlFor="pk-provider">Provider</label>
            <select
              id="pk-provider"
              value={provider}
              onChange={(event) => setProvider(event.target.value as ProviderId)}
              disabled={busy}
            >
              {(providers.length ? providers : [{ id: "google", name: "Google Gemini" } as ProviderInfo]).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="pk-label">Label</label>
            <input
              id="pk-label"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              placeholder="e.g. Paid project, Backup free tier"
              maxLength={80}
              disabled={busy}
            />
          </div>
          <div className="field">
            <label htmlFor="pk-key">API key</label>
            <input
              id="pk-key"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") add();
              }}
              disabled={busy}
            />
          </div>
          <button className="btn" type="button" disabled={busy || !apiKey.trim()} onClick={add}>
            Save key
          </button>
          <p className="hint">
            New keys go to the end of the list. Use the arrows to choose which key the gateway tries first. The
            gateway env var (for example <code>GOOGLE_API_KEY</code>) is always tried last.
          </p>
        </BentoCard>

        <BentoCard
          colSpan="col-span-12 lg:col-span-7"
          tone="slate"
          title="How failover works"
          icon={<ShieldCheck size={17} />}
        >
          <ul className="hint mt-0">
            <li>The gateway tries enabled keys top to bottom for each call.</li>
            <li>
              A key that answers <code>401</code>, <code>402</code>, <code>403</code> or <code>429</code> cools down
              (1 minute for 429, 10 minutes otherwise) and the next key is used.
            </li>
            <li>Turning a key off or deleting it applies on the gateway&apos;s next refresh (about 30 seconds).</li>
            <li>Test calls the provider&apos;s cheapest authenticated endpoint; it uses no tokens.</li>
            <li>Every add, change and delete is in Audit under the service project, without the key.</li>
          </ul>
        </BentoCard>

        {(providers.length ? providers : []).map((info) => {
          const ordered = keysFor(rows, info.id);
          return (
            <BentoCard
              key={info.id}
              colSpan="col-span-12"
              tone="emerald"
              title={info.name}
              subtitle={`Used for ${info.usedFor.join(", ")} · env fallback ${info.env}`}
              badge={`${info.enabledKeys}/${info.keys} enabled`}
              badgeTone={info.enabledKeys ? "emerald" : "amber"}
              icon={<KeySquare size={17} />}
            >
              {ordered.length === 0 ? (
                <p className="hint mt-0">
                  No stored keys. The gateway uses <code>{info.env}</code> if it is set.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="ops-table">
                    <thead>
                      <tr>
                        <th>Order</th>
                        <th>Label</th>
                        <th>Key</th>
                        <th>Enabled</th>
                        <th>Last test</th>
                        <th></th>
                      </tr>
                    </thead>
                    <tbody>
                      {ordered.map((row, index) => {
                        const test = testSummary(row);
                        return (
                          <tr key={row.keyId}>
                            <td>
                              <div className="flex items-center gap-1">
                                <span className="meta">{index + 1}</span>
                                <button
                                  className="btn secondary"
                                  type="button"
                                  aria-label={`Move ${row.label} up`}
                                  disabled={busy || index === 0}
                                  onClick={() => move(ordered, row.keyId, -1)}
                                >
                                  <ArrowUp size={13} aria-hidden="true" />
                                </button>
                                <button
                                  className="btn secondary"
                                  type="button"
                                  aria-label={`Move ${row.label} down`}
                                  disabled={busy || index === ordered.length - 1}
                                  onClick={() => move(ordered, row.keyId, 1)}
                                >
                                  <ArrowDown size={13} aria-hidden="true" />
                                </button>
                              </div>
                            </td>
                            <td>
                              <strong>{row.label}</strong>
                            </td>
                            <td>
                              <code>{row.masked}</code>
                            </td>
                            <td>
                              <label className="check-row">
                                <input
                                  type="checkbox"
                                  checked={row.enabled}
                                  disabled={busy}
                                  aria-label={`Enable ${row.label}`}
                                  onChange={(event) =>
                                    void run(() =>
                                      updateProviderKey(settings, row.keyId, { enabled: event.target.checked }),
                                    )
                                  }
                                />
                              </label>
                            </td>
                            <td>
                              <span className={`pill ${test.tone === "ok" ? "ok" : test.tone === "bad" ? "bad" : "warn"}`}>
                                {test.text}
                              </span>
                              {row.lastTestedAt ? <div className="meta">{row.lastTestedAt}</div> : null}
                            </td>
                            <td>
                              <div className="row">
                                <button
                                  className="btn secondary"
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void run(() => testProviderKey(settings, row.keyId))}
                                >
                                  Test
                                </button>
                                <button className="btn secondary" type="button" disabled={busy} onClick={() => rename(row)}>
                                  Rename
                                </button>
                                <button className="btn secondary" type="button" disabled={busy} onClick={() => replace(row)}>
                                  Replace
                                </button>
                                <button
                                  className="btn secondary"
                                  type="button"
                                  aria-label={`Delete ${row.label}`}
                                  disabled={busy}
                                  onClick={() => remove(row)}
                                >
                                  <Trash2 size={13} aria-hidden="true" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </BentoCard>
          );
        })}
      </BentoGrid>
    </>
  );
}
