import type { ReactNode } from "react";
import type { BentoAccentTone } from "./BentoCard";

export type MetricRibbonItem = {
  id: string;
  label: string;
  value: string | number;
  unit?: string;
  chip?: string;
  tone?: BentoAccentTone;
  icon?: ReactNode;
};

export function MetricRibbon({
  items,
  className = "",
}: {
  items: MetricRibbonItem[];
  className?: string;
}) {
  const count = Math.min(Math.max(items.length, 3), 6);
  return (
    <div
      className={`sv-metric-ribbon card-surface sv-metric-ribbon--cols-${count} ${className}`.trim()}
      role="region"
      aria-label="Key metrics"
    >
      {items.map((item) => {
        const tone = item.tone ?? "cyan";
        return (
          <div className="sv-metric-ribbon__cell" key={item.id}>
            <div className="sv-metric-ribbon__top">
              <span className="sv-metric-ribbon__label">{item.label}</span>
              {item.icon ? (
                <span className="sv-metric-ribbon__icon" data-tone={tone} aria-hidden="true">
                  {item.icon}
                </span>
              ) : null}
            </div>
            <div className="sv-metric-ribbon__val-row">
              <span className="sv-metric-ribbon__value" data-tone={tone}>
                {item.value}
              </span>
              {item.unit ? <span className="sv-metric-ribbon__unit">{item.unit}</span> : null}
            </div>
            {item.chip ? (
              <span className="sv-metric-ribbon__chip" data-tone={tone}>
                {item.chip}
              </span>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
