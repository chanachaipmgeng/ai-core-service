import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type { BentoAccentTone } from "./BentoCard";

export function BentoStat({
  label,
  value,
  unit,
  subText,
  badge,
  icon,
  tone = "cyan",
  colSpan = "col-span-6 md:col-span-4 xl:col-span-3",
  to,
}: {
  label: string;
  value: string | number;
  unit?: string;
  subText?: string;
  badge?: string;
  icon?: ReactNode;
  tone?: BentoAccentTone;
  colSpan?: string;
  to?: string;
}) {
  const inner = (
    <>
      <div className="sv-bento-stat__head">
        <span className="sv-bento-stat__label">{label}</span>
        {icon ? (
          <div className="sv-bento-stat__icon" data-tone={tone} aria-hidden="true">
            {icon}
          </div>
        ) : null}
      </div>
      <div className="sv-bento-stat__value-wrap">
        <span className="sv-bento-stat__value" data-tone={tone}>
          {value}
        </span>
        {unit ? <span className="sv-bento-stat__unit">{unit}</span> : null}
      </div>
      {subText || badge ? (
        <div className="sv-bento-stat__meta">
          {badge ? (
            <span className="sv-bento-stat__badge" data-tone={tone}>
              {badge}
            </span>
          ) : null}
          {subText ? <span className="sv-bento-stat__subtext">{subText}</span> : null}
        </div>
      ) : null}
    </>
  );

  if (to) {
    return (
      <Link to={to} className={`sv-bento-stat card-surface ${colSpan}`.trim()} data-tone={tone}>
        {inner}
      </Link>
    );
  }

  return (
    <div className={`sv-bento-stat card-surface ${colSpan}`.trim()} data-tone={tone}>
      {inner}
    </div>
  );
}
