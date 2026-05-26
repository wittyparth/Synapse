"use client";

import { cn } from "@/lib/utils";

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  className?: string;
}

export function PageHeader({
  title,
  subtitle,
  action,
  className,
}: PageHeaderProps) {
  return (
    <div
      className={cn(
        "flex flex-col md:flex-row md:items-center md:justify-between gap-4 pb-5 border-b mb-6 select-none",
        className
      )}
    >
      <div className="flex flex-col gap-1 min-w-0">
        <h1 className="text-2xl font-extrabold tracking-tight text-foreground sm:text-3xl leading-none">
          {title}
        </h1>
        {subtitle && (
          <p className="text-sm text-muted-foreground leading-normal truncate">
            {subtitle}
          </p>
        )}
      </div>
      {action && (
        <div className="flex items-center gap-2.5 shrink-0 self-start md:self-center">
          {action}
        </div>
      )}
    </div>
  );
}
