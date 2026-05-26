"use client";

import { cn } from "@/lib/utils";

interface TimelineItemProps {
  date: string;
  title: string;
  description?: React.ReactNode;
  icon?: React.ReactNode;
  isLast?: boolean;
  status?: "default" | "success" | "warning" | "error";
  extra?: React.ReactNode;
}

export function TimelineItem({
  date,
  title,
  description,
  icon,
  isLast = false,
  status = "default",
  extra,
}: TimelineItemProps) {
  let dotColor = "bg-zinc-200 dark:bg-zinc-800 border-zinc-300 dark:border-zinc-700";
  let ringColor = "ring-zinc-100 dark:ring-zinc-900";

  if (status === "success") {
    dotColor = "bg-emerald-500 text-white border-emerald-600";
    ringColor = "ring-emerald-100 dark:ring-emerald-950/30";
  } else if (status === "warning") {
    dotColor = "bg-amber-500 text-white border-amber-600";
    ringColor = "ring-amber-100 dark:ring-amber-950/30";
  } else if (status === "error") {
    dotColor = "bg-rose-500 text-white border-rose-600";
    ringColor = "ring-rose-100 dark:ring-rose-950/30";
  }

  return (
    <div className="flex gap-4 group">
      {/* Vertical line and dot */}
      <div className="flex flex-col items-center shrink-0">
        <div
          className={cn(
            "flex h-8 w-8 items-center justify-center rounded-full border-2 ring-4 shadow-sm",
            dotColor,
            ringColor
          )}
        >
          {icon ? icon : <div className="h-2.5 w-2.5 rounded-full bg-current" />}
        </div>
        {!isLast && (
          <div className="w-0.5 flex-1 bg-zinc-200 dark:bg-zinc-800 min-h-[30px] my-1" />
        )}
      </div>

      {/* Content */}
      <div className="flex-1 pb-6 min-w-0">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 mb-1">
          <h4 className="text-sm font-semibold text-foreground truncate">{title}</h4>
          <span className="text-[11px] font-medium text-muted-foreground whitespace-nowrap bg-secondary px-2 py-0.5 rounded">
            {date}
          </span>
        </div>
        {description && (
          <div className="text-sm text-muted-foreground leading-relaxed break-words">
            {description}
          </div>
        )}
        {extra && <div className="mt-2.5">{extra}</div>}
      </div>
    </div>
  );
}
