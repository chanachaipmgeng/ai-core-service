type Point = { epoch: number; loss?: number | null; accuracy?: number | null };

export function EpochChart({ points }: { points: Point[] }) {
  if (!points.length) {
    return <p className="hint">No epoch history yet. Stub jobs fill this when they complete. A GPU runner should write the same history array.</p>;
  }
  const losses = points.map((p) => p.loss).filter((n): n is number => typeof n === "number");
  const accs = points.map((p) => p.accuracy).filter((n): n is number => typeof n === "number");
  const lossPath = polyline(points, "loss", Math.min(...losses, 0), Math.max(...losses, 1));
  const accPath = polyline(points, "accuracy", Math.min(...accs, 0), Math.max(...accs, 1));
  return (
    <div>
      <svg className="chart-svg" viewBox="0 0 320 140" role="img" aria-label="Loss and accuracy by epoch">
        <line x1="28" y1="10" x2="28" y2="118" stroke="currentColor" opacity="0.25" />
        <line x1="28" y1="118" x2="310" y2="118" stroke="currentColor" opacity="0.25" />
        {lossPath ? <polyline fill="none" stroke="#e8a85a" strokeWidth="2" points={lossPath} /> : null}
        {accPath ? <polyline fill="none" stroke="#2ec4b6" strokeWidth="2" points={accPath} /> : null}
      </svg>
      <div className="row">
        <span className="meta" style={{ color: "#e8a85a" }}>
          loss
        </span>
        <span className="meta" style={{ color: "#2ec4b6" }}>
          accuracy
        </span>
        <span className="meta">
          last epoch {points[points.length - 1]?.epoch} · loss {fmt(points[points.length - 1]?.loss)} · acc{" "}
          {fmt(points[points.length - 1]?.accuracy)}
        </span>
      </div>
    </div>
  );
}

function fmt(value: number | null | undefined): string {
  return typeof value === "number" ? value.toFixed(3) : "—";
}

function polyline(points: Point[], key: "loss" | "accuracy", min: number, max: number): string {
  const usable = points.filter((p) => typeof p[key] === "number");
  if (!usable.length) return "";
  const span = max - min || 1;
  const width = 282;
  const height = 100;
  return usable
    .map((point, index) => {
      const x = 28 + (usable.length === 1 ? width / 2 : (index / (usable.length - 1)) * width);
      const value = point[key] as number;
      const y = 118 - ((value - min) / span) * height;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}
