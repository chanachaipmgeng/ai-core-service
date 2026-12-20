import { useCallback, useEffect, useState } from "react";
import { CopyCode } from "../components/CopyCode";
import { PageHeader } from "../components/PageHeader";
import { explain, mgmtBlob, mgmtJson } from "../services/ops";
import { snippetOrigin, type SnippetCall } from "../services/snippets";
import { useSettings } from "../state/SettingsContext";

type GeneratedImage = {
  imageId: string;
  projectId: string;
  kind: string;
  label: string;
  filename: string;
  contentType: string;
  bytes: number;
};

type GenerateResult = {
  projectId: string;
  imageBase64: string;
  mimeType: string;
  text: string;
  model: string;
  stored: boolean;
  image: GeneratedImage | null;
};

export function ImagesPanel() {
  const { settings } = useSettings();
  const [prompt, setPrompt] = useState("App icon of a brass compass, transparent background, crisp silhouette.");
  const [label, setLabel] = useState("compass-icon");
  const [aspectRatio, setAspectRatio] = useState("1:1");
  const [imageSize, setImageSize] = useState("1K");
  const [background, setBackground] = useState("transparent");
  const [store, setStore] = useState(true);
  const [result, setResult] = useState<GenerateResult | null>(null);
  const [preview, setPreview] = useState("");
  const [items, setItems] = useState<GeneratedImage[]>([]);
  const [thumbs, setThumbs] = useState<Record<string, string>>({});
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const listed = await mgmtJson<{ items: GeneratedImage[] }>(settings, "/v1/core/images");
    setItems(listed.items || []);
  }, [settings]);

  useEffect(() => {
    void load().catch((error) => setErr(explain(error)));
  }, [load]);

  useEffect(() => {
    let cancelled = false;
    const created: string[] = [];
    void (async () => {
      const next: Record<string, string> = {};
      for (const image of items) {
        try {
          const blob = await mgmtBlob(settings, `/v1/core/images/${encodeURIComponent(image.imageId)}/content`);
          const url = URL.createObjectURL(blob);
          created.push(url);
          next[image.imageId] = url;
        } catch {
          /* metadata still lists the image when the blob is gone */
        }
      }
      if (!cancelled) setThumbs(next);
    })();
    return () => {
      cancelled = true;
      for (const url of created) URL.revokeObjectURL(url);
    };
  }, [items, settings]);

  useEffect(() => {
    return () => {
      if (preview) URL.revokeObjectURL(preview);
    };
  }, [preview]);

  async function generate() {
    setBusy(true);
    setErr("");
    try {
      const body = {
        prompt,
        label,
        aspectRatio,
        imageSize,
        background,
        store,
      };
      const generated = await mgmtJson<GenerateResult>(settings, "/v1/core/images/generate", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setResult(generated);
      const bytes = Uint8Array.from(atob(generated.imageBase64), (ch) => ch.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: generated.mimeType }));
      setPreview((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return url;
      });
      if (generated.stored) await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  async function remove(image: GeneratedImage) {
    setBusy(true);
    setErr("");
    try {
      await mgmtJson(settings, `/v1/core/images/${encodeURIComponent(image.imageId)}`, { method: "DELETE" });
      await load();
    } catch (error) {
      setErr(explain(error));
    } finally {
      setBusy(false);
    }
  }

  const call: SnippetCall = {
    id: "images-generate",
    label: "Generate and store",
    origin: snippetOrigin(settings.mgmtUrl),
    process: "bff",
    method: "POST",
    path: "/v1/core/images/generate",
    json: { prompt, label, aspectRatio, imageSize, background, store },
  };

  return (
    <>
      <PageHeader
        title="Image generate"
        subtitle="Nano Banana 3 on the gateway. Stored files use media kind generated for this key's project."
      />
      {err ? <p className="error">{err}</p> : null}
      <div className="card" style={{ marginBottom: "1rem" }}>
        <div className="field">
          <label htmlFor="image-prompt">Prompt</label>
          <textarea
            id="image-prompt"
            value={prompt}
            rows={4}
            onChange={(event) => setPrompt(event.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="image-label">Label</label>
          <input id="image-label" value={label} onChange={(event) => setLabel(event.target.value)} />
        </div>
        <div className="row">
          <div className="field">
            <label htmlFor="image-aspect">Aspect</label>
            <select id="image-aspect" value={aspectRatio} onChange={(event) => setAspectRatio(event.target.value)}>
              {["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="image-size">Size</label>
            <select id="image-size" value={imageSize} onChange={(event) => setImageSize(event.target.value)}>
              {["1K", "2K", "4K"].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="image-bg">Background</label>
            <select id="image-bg" value={background} onChange={(event) => setBackground(event.target.value)}>
              <option value="auto">auto</option>
              <option value="opaque">opaque</option>
              <option value="transparent">transparent</option>
            </select>
          </div>
        </div>
        <label className="row" htmlFor="image-store">
          <input
            id="image-store"
            type="checkbox"
            checked={store}
            onChange={(event) => setStore(event.target.checked)}
          />
          Store in this project
        </label>
        <div className="row">
          <button className="btn" type="button" disabled={busy || !prompt.trim()} onClick={() => void generate()}>
            Generate
          </button>
        </div>
        <p className="hint">
          Needs GOOGLE_API_KEY on the gateway and a store project that matches this key. Default size 1K stays under
          the 8 MB media cap. 4K may need store off.
        </p>
        <CopyCode hint="Same call a product repo sends to the BFF." calls={[call]} />
      </div>
      {preview ? (
        <div className="card" style={{ marginBottom: "1rem" }}>
          <h2>Latest</h2>
          <img src={preview} alt={label || "Generated image"} style={{ maxWidth: "100%", background: "repeating-conic-gradient(#ddd 0% 25%, #fff 0% 50%) 50% / 16px 16px" }} />
          {result ? (
            <p className="hint">
              {result.model} · {result.stored ? `stored ${result.image?.imageId}` : "not stored"}
              {result.text ? ` · ${result.text}` : ""}
            </p>
          ) : null}
        </div>
      ) : null}
      <section className="card">
        <h2>Stored generated images ({items.length})</h2>
        {items.length === 0 ? <p className="hint">No generated images for this project yet.</p> : null}
        {items.length > 0 ? (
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
              {items.map((image) => (
                <tr key={image.imageId}>
                  <td>
                    {thumbs[image.imageId] ? (
                      <img className="media-thumb" src={thumbs[image.imageId]} alt={image.label || image.filename} />
                    ) : (
                      <span className="hint">no preview</span>
                    )}
                  </td>
                  <td>
                    <strong>{image.label || image.filename}</strong>
                    <div className="meta">{image.imageId}</div>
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
    </>
  );
}
