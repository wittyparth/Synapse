"use client";

import { cn } from "@/lib/utils";

interface ConfidenceBarProps {
  value: number; // 0 to 1 or 0 to 100
  className?: string;
  showText?: boolean;
}

export function ConfidenceBar({ value, className, showText = true }: ConfidenceBarProps) {
  // Normalize value to 0-100 range
  const percent = value <= 1 ? value * 100 : Math.min(value, 100);
  const roundedPercent = Math.round(percent);

  // Pick color scale based on value
  let barColor = "bg-rose-500";
  let textColor = "text-rose-600 dark:text-rose-400";
  
  if (percent >= 80) {
    barColor = "bg-emerald-500";
    textColor = "text-emerald-600 dark:text-emerald-400";
  } else if (percent >= 50) {
    barColor = "bg-amber-500";
    textColor = "text-amber-600 dark:text-amber-400";
  }

  return (
    <div className={cn("flex flex-col gap-1.5 w-full", className)}>
      <div className="flex items-center justify-between text-[11px] font-semibold">
        {showText && <span className="text-muted-foreground">Confidence</span>}
        {showText && <span className={textColor}>{roundedPercent}%</span>}
      </div>
      <div className="h-1.5 w-full rounded-full bg-secondary overflow-hidden">
        <div
          className={cn("h-full rounded-full transition-all duration-500 ease-out", barColor)}
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
}
