import type { ReactNode } from "react";

export function BentoGrid({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return <div className={`sv-bento-grid ${className}`.trim()}>{children}</div>;
}
