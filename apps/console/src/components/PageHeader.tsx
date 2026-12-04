import type { ReactNode } from "react";
import type { BentoAccentTone } from "./bento";

export function PageHeader({
  title,
  subtitle,
  eyebrow,
  tone = "cyan",
  actions,
}: {
  title: string;
  subtitle?: string;
  eyebrow?: string;
  tone?: BentoAccentTone;
  actions?: ReactNode;
}) {
  return (
    <div className="sv-command-topbar page-head card-surface" data-tone={tone}>
      <div className="sv-command-topbar__left">
        {eyebrow ? (
          <div className="sv-command-topbar__eyebrow" data-tone={tone}>
            <span className="sv-live-dot" data-tone={tone} aria-hidden="true" />
            <span>{eyebrow}</span>
          </div>
        ) : null}
        <h1>{title}</h1>
        {subtitle ? <p className="sub">{subtitle}</p> : null}
      </div>
      {actions ? <div className="sv-command-topbar__actions row">{actions}</div> : null}
    </div>
  );
}
