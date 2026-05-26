"use client";

import { cn } from "@/lib/utils";

export type StatusType = "success" | "warning" | "error" | "info" | "pending" | string;

interface StatusDotProps {
  status: StatusType;
  pulse?: boolean;
  className?: string;
}

export function StatusDot({ status, pulse = true, className }: StatusDotProps) {
  const lowercaseStatus = status?.toLowerCase() || "";

  let dotColor = "bg-zinc-400";
  let pulseColor = "bg-zinc-400/30";

  if (lowercaseStatus === "success" || lowercaseStatus === "completed" || lowercaseStatus === "active" || lowercaseStatus === "healthy") {
    dotColor = "bg-emerald-500";
    pulseColor = "bg-emerald-500";
  } else if (lowercaseStatus === "warning" || lowercaseStatus === "partial" || lowercaseStatus === "review") {
    dotColor = "bg-amber-500";
    pulseColor = "bg-amber-500";
  } else if (lowercaseStatus === "error" || lowercaseStatus === "failed" || lowercaseStatus === "unhealthy") {
    dotColor = "bg-rose-500";
    pulseColor = "bg-rose-500";
  } else if (lowercaseStatus === "info" || lowercaseStatus === "running" || lowercaseStatus === "syncing") {
    dotColor = "bg-blue-500";
    pulseColor = "bg-blue-500";
  } else if (lowercaseStatus === "pending" || lowercaseStatus === "queued") {
    dotColor = "bg-yellow-500";
    pulseColor = "bg-yellow-500";
  }

  return (
    <span className={cn("relative flex h-2 w-2 shrink-0 select-none", className)}>
      {pulse && (
        <span
          className={cn(
            "animate-ping absolute inline-flex h-full w-full rounded-full opacity-75",
            pulseColor
          )}
        />
      )}
      <span className={cn("relative inline-flex rounded-full h-2 w-2", dotColor)} />
    </span>
  );
}
