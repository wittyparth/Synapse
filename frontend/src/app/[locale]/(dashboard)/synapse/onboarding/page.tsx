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
import type { OnboardingPathListItem } from "@/lib/api";

function PathCard({ path }: { path: OnboardingPathListItem }) {
  const progress = path.is_completed ? 1 : 0;

  return (
    <Card className="transition-colors hover:bg-accent/50">
      <CardHeader>
        <div className="flex items-center justify-between">
          <CardTitle className="text-base">{path.role}</CardTitle>
          <span className="text-sm font-medium text-muted-foreground">
            {Math.round(progress * 100)}%
          </span>
        </div>
        <CardDescription>
          {path.step_count} step{path.step_count !== 1 ? "s" : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Progress value={progress * 100} className="h-2" />
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          {path.is_completed ? (
            <>
              <CheckCircle2 className="h-4 w-4 text-green-500" />
              Completed
            </>
          ) : (
            <>
              <Circle className="h-4 w-4" />
              In progress
            </>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

export default function OnboardingPage() {
  const [paths, setPaths] = useState<OnboardingPathListItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      try {
        const result = await apiClient.get<OnboardingPathListItem[]>("/v1/onboarding");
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
