"use client";

import React from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { AlertCircle, HelpCircle } from "lucide-react";
import { EmptyState } from "../shared/empty-state";

interface KnowledgeGap {
  topic: string;
  frequency: number;
}

interface GapHeatmapProps {
  gaps: KnowledgeGap[];
  totalUnanswered: number;
}

export function GapHeatmap({ gaps, totalUnanswered }: GapHeatmapProps) {
  // Find max frequency to compute relative percentages
  const maxFrequency = gaps.reduce((max, g) => Math.max(max, g.frequency), 1);

  if (gaps.length === 0) {
    return (
      <Card className="border bg-card">
        <CardHeader>
          <CardTitle className="text-sm font-bold text-foreground">Knowledge Gap Heatmap</CardTitle>
          <CardDescription>Visual mapping of unanswered user queries and system omissions</CardDescription>
        </CardHeader>
        <CardContent>
          <EmptyState
            title="No knowledge gaps found"
            description="Your semantic knowledge index is fully answering user questions. Excellent!"
            icon={<HelpCircle className="h-6 w-6" />}
          />
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className="border bg-card text-card-foreground select-none animate-fade-in-up">
      <CardHeader className="p-5 pb-3">
        <div className="flex items-center justify-between">
          <div>
            <CardTitle className="text-sm font-bold text-foreground">Knowledge Gap Heatmap</CardTitle>
            <CardDescription className="text-xs text-muted-foreground mt-0.5">
              High frequency topics that the AI agent could not answer successfully.
            </CardDescription>
          </div>
          <div className="bg-rose-500/10 border border-rose-500/20 text-rose-600 dark:text-rose-400 font-bold text-xs px-2.5 py-1 rounded-full flex items-center gap-1.5">
            <AlertCircle className="h-3.5 w-3.5 animate-pulse-dot" />
            <span>{totalUnanswered} Queries Unanswered</span>
          </div>
        </div>
      </CardHeader>
      <CardContent className="p-5 pt-0 space-y-4">
        <Separator />
        
        <div className="space-y-3.5">
          {gaps.map((gap) => {
            const percentage = (gap.frequency / maxFrequency) * 100;
            return (
              <div key={gap.topic} className="space-y-1">
                <div className="flex items-center justify-between text-xs font-semibold">
                  <span className="text-foreground truncate max-w-[280px]">{gap.topic}</span>
                  <span className="text-muted-foreground whitespace-nowrap bg-secondary px-1.5 py-0.5 rounded">
                    {gap.frequency}× Omissions
                  </span>
                </div>
                <div className="h-2 w-full rounded-full bg-secondary overflow-hidden">
                  <div
                    className="h-full rounded-full bg-rose-500 transition-all duration-500 ease-out"
                    style={{ width: `${percentage}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </CardContent>
    </Card>
  );
}

// Inline Separator just in case shadcn isn't ready
function Separator() {
  return <div className="h-px w-full bg-zinc-200 dark:bg-zinc-800" />;
}
