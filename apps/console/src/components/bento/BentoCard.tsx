import type { ReactNode } from "react";

export type BentoAccentTone = "cyan" | "sky" | "emerald" | "violet" | "amber" | "rose" | "slate";

export function BentoCard({
  title,
  subtitle,
  badge,
  badgeTone,
  icon,
  tone = "cyan",
  colSpan = "col-span-12",
  compact = false,
  hoverGlow = false,
  headerExtra,
  footer,
  className = "",
  children,
}: {
  title?: string;
  subtitle?: string;
  badge?: string;
  badgeTone?: BentoAccentTone;
  icon?: ReactNode;
  tone?: BentoAccentTone;
  colSpan?: string;
  compact?: boolean;
  hoverGlow?: boolean;
  headerExtra?: ReactNode;
  footer?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section
      className={`sv-bento-card card-surface ${colSpan} ${compact ? "is-compact" : ""} ${hoverGlow ? "has-hover-glow" : ""} ${className}`.trim()}
      data-tone={tone}
    >
      <div className="sv-bento-card__accent-line" data-tone={tone} aria-hidden="true" />
      {title || icon || headerExtra ? (
        <header className="sv-bento-card__header">
          <div className="sv-bento-card__title-group">
            {icon ? (
              <div className="sv-bento-card__icon" data-tone={tone} aria-hidden="true">
                {icon}
              </div>
            ) : null}
            <div className="sv-bento-card__titles">
              {title ? (
                <div className="sv-bento-card__title">
                  <h2 className="sv-bento-card__title-text">{title}</h2>
                  {badge ? (
                    <span className="sv-bento-card__badge" data-tone={badgeTone ?? tone}>
                      {badge}
                    </span>
                  ) : null}
                </div>
              ) : null}
              {subtitle ? <p className="sv-bento-card__subtitle">{subtitle}</p> : null}
            </div>
          </div>
          {headerExtra ? <div className="sv-bento-card__header-extra">{headerExtra}</div> : null}
        </header>
      ) : null}
      <div className="sv-bento-card__body">{children}</div>
      {footer ? <footer className="sv-bento-card__footer">{footer}</footer> : null}
    </section>
  );
}
