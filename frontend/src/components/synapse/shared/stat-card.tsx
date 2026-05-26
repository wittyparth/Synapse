"use client";

import { cn } from "@/lib/utils";
import { Card, CardContent } from "@/components/ui/card";
import { TrendingUp, TrendingDown } from "lucide-react";

interface StatCardProps {
  title: string;
  value: string | number;
  icon?: React.ReactNode;
  description?: string;
  trend?: {
    value: number; // e.g. 12
    label: string; // e.g. "from last week"
    isPositive: boolean;
  };
  className?: string;
  glow?: boolean;
}

export function StatCard({
  title,
  value,
  icon,
  description,
  trend,
  className,
  glow = false,
}: StatCardProps) {
  return (
    <Card
      className={cn(
        "relative overflow-hidden transition-all duration-300 hover:shadow-md hover:-translate-y-0.5",
        glow && "before:absolute before:inset-0 before:bg-gradient-to-tr before:from-brand/5 before:to-transparent before:pointer-events-none border-brand/20",
        className
      )}
    >
      <CardContent className="p-5 flex flex-col justify-between h-full gap-4">
        <div className="flex items-center justify-between gap-3">
          <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
            {title}
          </span>
          {icon && (
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-secondary text-foreground shrink-0 shadow-sm border border-zinc-200 dark:border-zinc-800">
              {icon}
            </div>
          )}
        </div>

        <div className="flex flex-col gap-1.5">
          <span className="text-2xl font-bold tracking-tight text-foreground sm:text-3xl">
            {value}
          </span>
          
          {trend && (
            <div className="flex items-center gap-1.5 text-xs font-medium">
              <span
                className={cn(
                  "inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 font-semibold",
                  trend.isPositive
                    ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                    : "bg-rose-500/10 text-rose-600 dark:text-rose-400"
                )}
              >
                {trend.isPositive ? (
                  <TrendingUp className="h-3 w-3 shrink-0" />
                ) : (
                  <TrendingDown className="h-3 w-3 shrink-0" />
                )}
                {trend.value}%
              </span>
              <span className="text-muted-foreground">{trend.label}</span>
            </div>
          )}

          {!trend && description && (
            <span className="text-xs text-muted-foreground">{description}</span>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
