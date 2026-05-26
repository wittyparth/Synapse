"use client";

import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { AlertCircle, RefreshCw } from "lucide-react";

interface ErrorStateProps {
  title?: string;
  message?: string;
  onRetry?: () => void;
  className?: string;
}

export function ErrorState({
  title = "Something went wrong",
  message = "An error occurred while loading this data. Please check your connection and try again.",
  onRetry,
  className,
}: ErrorStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center text-center p-6 border border-rose-500/10 rounded-lg bg-rose-500/5 backdrop-blur-sm min-h-[160px] animate-fade-in-up",
        className
      )}
    >
      <div className="flex h-10 w-10 items-center justify-center rounded-full bg-rose-500/10 text-rose-500 mb-3.5 border border-rose-500/20 shadow-sm animate-pulse-dot">
        <AlertCircle className="h-5 w-5" />
      </div>
      <h3 className="text-sm font-semibold text-rose-900 dark:text-rose-400 mb-1 leading-tight">
        {title}
      </h3>
      <p className="text-xs text-rose-600 dark:text-rose-500/80 max-w-sm mb-4 leading-relaxed">
        {message}
      </p>
      {onRetry && (
        <Button
          variant="outline"
          size="sm"
          onClick={onRetry}
          className="h-8 gap-1.5 border-rose-500/20 text-rose-700 hover:text-rose-800 hover:bg-rose-500/10 dark:text-rose-400 dark:hover:bg-rose-500/10 font-medium"
        >
          <RefreshCw className="h-3 w-3 shrink-0" />
          <span>Try again</span>
        </Button>
      )}
    </div>
  );
}
