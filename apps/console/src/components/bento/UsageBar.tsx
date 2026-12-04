import type { BentoAccentTone } from "./BentoCard";

export function UsageBar({
  value,
  max,
  tone = "cyan",
  label,
}: {
  value: number;
  max: number;
  tone?: BentoAccentTone;
  label?: string;
}) {
  const safeMax = max > 0 ? max : 1;
  const pct = Math.max(0, Math.min(100, Math.round((value / safeMax) * 100)));
  return (
    <div className="sv-usage-bar" title={label ?? `${pct}%`}>
      <div className="sv-usage-bar__track">
        <div
          className="sv-usage-bar__fill"
          data-tone={tone}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
