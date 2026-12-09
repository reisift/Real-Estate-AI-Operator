import type { ReactNode } from "react";

export function StatusPill({
  children,
  tone = "teal",
}: {
  children: ReactNode;
  tone?: "teal" | "neutral";
}) {
  return <span className={`pill ${tone === "neutral" ? "neutral" : ""}`}>{children}</span>;
}
