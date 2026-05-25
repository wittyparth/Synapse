"use client";

import { useEffect, useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Progress,
  Skeleton,
} from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { GraduationCap, CheckCircle2, Circle } from "lucide-react";
import type { OnboardingPath } from "@/types";

function PathCard({ path }: { path: OnboardingPath }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <Card
      className="cursor-pointer transition-colors hover:bg-accent/50"
      onClick={() => setExpanded(!expanded)}
    >
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="text-base">{path.title}</CardTitle>
          <span className="text-sm font-medium text-muted-foreground">
            {Math.round(path.progress * 100)}%
          </span>
        </div>
        <CardDescription>{path.description}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Progress value={path.progress * 100} className="h-2" />
        {expanded && path.steps.length > 0 && (
          <div className="space-y-2 pt-2">
            {path.steps.map((step) => (
              <div key={step.id} className="flex items-start gap-3">
                {step.completed ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-green-500" />
                ) : (
                  <Circle className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
                )}
                <div>
                  <p
                    className={`text-sm ${step.completed ? "text-muted-foreground line-through" : ""}`}
                  >
                    {step.title}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {step.description}
                  </p>
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default function OnboardingPage() {
  const [paths, setPaths] = useState<OnboardingPath[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      try {
        const result = await apiClient.get<OnboardingPath[]>("/v1/onboarding/paths");
        setPaths(result);
      } catch {
        // noop
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  if (loading) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">Onboarding</h1>
        {Array.from({ length: 3 }).map((_, i) => (
          <Card key={i}>
            <CardHeader>
              <Skeleton className="h-5 w-48" />
              <Skeleton className="h-4 w-64" />
            </CardHeader>
            <CardContent>
              <Skeleton className="h-2 w-full rounded-full" />
            </CardContent>
          </Card>
        ))}
      </div>
    );
  }

  if (paths.length === 0) {
    return (
      <div className="space-y-6 pb-8">
        <h1 className="text-2xl font-bold">Onboarding</h1>
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-12">
            <GraduationCap className="h-12 w-12 text-muted-foreground mb-4" />
            <p className="text-lg font-medium mb-1">No learning paths yet</p>
            <p className="text-sm text-muted-foreground">
              Onboarding paths will appear once your knowledge graph has enough entities
            </p>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-8">
      <div>
        <h1 className="text-2xl font-bold">Onboarding</h1>
        <p className="text-sm text-muted-foreground">
          Personalized learning paths based on your knowledge graph
        </p>
      </div>

      <div className="space-y-4">
        {paths.map((path) => (
          <PathCard key={path.id} path={path} />
        ))}
      </div>
    </div>
  );
}
