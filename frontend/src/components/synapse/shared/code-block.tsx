"use client";

import { cn } from "@/lib/utils";
import { CopyButton } from "./copy-button";

interface CodeBlockProps {
  code: string;
  language?: string;
  className?: string;
  showLineNumbers?: boolean;
}

export function CodeBlock({
  code,
  language = "json",
  className,
  showLineNumbers = false,
}: CodeBlockProps) {
  const lines = code.trim().split("\n");

  return (
    <div
      className={cn(
        "relative rounded-md border bg-zinc-950 text-zinc-50 font-mono text-xs shadow-sm overflow-hidden select-text",
        className
      )}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2 border-b border-zinc-800 bg-zinc-900 select-none text-[10px] uppercase font-semibold tracking-wider text-zinc-400">
        <span>{language}</span>
        <CopyButton value={code} variant="ghost" size="icon" className="h-6 w-6 text-zinc-400 hover:text-zinc-50" />
      </div>

      {/* Code Area */}
      <div className="p-4 overflow-x-auto scrollbar-thin max-h-[300px]">
        <pre className="flex flex-col gap-0.5">
          <code>
            {lines.map((line, i) => (
              <div key={i} className="flex min-h-[16px] hover:bg-zinc-900/50">
                {showLineNumbers && (
                  <span className="w-8 shrink-0 text-zinc-600 text-right select-none pr-3">
                    {i + 1}
                  </span>
                )}
                <span className="text-zinc-300 break-all whitespace-pre-wrap flex-1">
                  {line || " "}
                </span>
              </div>
            ))}
          </code>
        </pre>
      </div>
    </div>
  );
}
