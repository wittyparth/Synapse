"use client";

import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";

export type FilterTab = {
  id: string;
  label: string;
  count?: number;
};

interface FilterBarProps {
  tabs: FilterTab[];
  activeTabId: string;
  onTabChange: (tabId: string) => void;
  className?: string;
}

export function FilterBar({
  tabs,
  activeTabId,
  onTabChange,
  className,
}: FilterBarProps) {
  return (
    <div
      className={cn(
        "flex items-center gap-1.5 border-b overflow-x-auto pb-px scrollbar-none",
        className
      )}
    >
      {tabs.map((tab) => {
        const isActive = tab.id === activeTabId;
        return (
          <button
            key={tab.id}
            onClick={() => onTabChange(tab.id)}
            className={cn(
              "flex items-center gap-2 px-3 py-2 text-xs sm:text-sm font-semibold border-b-2 -mb-px transition-all duration-200 whitespace-nowrap focus:outline-none",
              isActive
                ? "border-brand text-brand font-bold"
                : "border-transparent text-muted-foreground hover:text-foreground hover:border-zinc-300 dark:hover:border-zinc-700"
            )}
          >
            <span>{tab.label}</span>
            {tab.count !== undefined && (
              <Badge
                variant="secondary"
                className={cn(
                  "rounded-full px-1.5 py-0 text-[10px] font-semibold transition-colors duration-200",
                  isActive
                    ? "bg-brand/10 text-brand dark:bg-brand/20"
                    : "bg-secondary text-muted-foreground"
                )}
              >
                {tab.count}
              </Badge>
            )}
          </button>
        );
      })}
    </div>
  );
}
