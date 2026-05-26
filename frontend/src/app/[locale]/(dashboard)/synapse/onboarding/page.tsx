"use client";

import { useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Progress,
  Button,
  Input,
  Checkbox,
  Badge,
} from "@/components/ui";
import {
  GraduationCap,
  Sparkles,
  BookOpen,
  Plus,
  Loader2,
  Bookmark,
  ArrowUpRight,
} from "lucide-react";
import {
  useOnboardingPathsList,
  useOnboardingPath,
  useGenerateOnboardingPath,
  useUpdateOnboardingPath,
} from "@/hooks/synapse";
import { EmptyState, ErrorState } from "@/components/synapse/shared";
import Link from "next/link";

interface Step {
  title: string;
  completed?: boolean;
  entity?: {
    name: string;
    entity_type: string;
  };
}

export default function OnboardingPage() {
  const [roleInput, setRoleInput] = useState("");
  const [selectedPathId, setSelectedPathId] = useState<string | null>(null);

  // Queries
  const {
    data: pathsData,
    isLoading: isPathsLoading,
    isError: isPathsError,
    error: pathsError,
    refetch: refetchPaths,
  } = useOnboardingPathsList();

  const {
    data: selectedPath,
    isLoading: isPathDetailsLoading,
  } = useOnboardingPath(selectedPathId || "");

  // Mutations
  const generatePathMutation = useGenerateOnboardingPath();
  const updatePathMutation = useUpdateOnboardingPath();

  // Normalize paths list data
  const pathsList = Array.isArray(pathsData)
    ? pathsData
    : (pathsData as any)?.items || [];

  const handleGeneratePath = (e: React.FormEvent) => {
    e.preventDefault();
    if (!roleInput.trim()) return;

    generatePathMutation.mutate(roleInput.trim(), {
      onSuccess: (newPath) => {
        setRoleInput("");
        if (newPath?.id) {
          setSelectedPathId(newPath.id);
        }
      },
    });
  };

  const handleToggleStep = (stepIndex: number) => {
    if (!selectedPath) return;

    const currentSteps = (selectedPath.steps || []) as Step[];
    const updatedSteps = currentSteps.map((step, idx) => {
      if (idx === stepIndex) {
        return { ...step, completed: !step.completed };
      }
      return step;
    });

    const completedStepsCount = updatedSteps.filter((s) => s.completed).length;
    const isCompleted = completedStepsCount === updatedSteps.length;

    updatePathMutation.mutate({
      pathId: selectedPath.id,
      data: {
        steps: updatedSteps,
        completed_steps: completedStepsCount,
        is_completed: isCompleted,
      },
    });
  };

  const handleSuggestionClick = (suggestion: string) => {
    setRoleInput(suggestion);
  };

  const roleSuggestions = [
    "Frontend developer",
    "Systems administrator",
    "Product designer",
    "Compliance officer",
  ];

  return (
    <div className="space-y-6 pb-12 max-w-7xl mx-auto">
      {/* Top Banner Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b pb-5">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-foreground flex items-center gap-2">
            <GraduationCap className="h-6 w-6 text-brand" />
            Onboarding & Training Paths
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Personalized role-based learning tracks generated dynamically from your knowledge graph assets.
          </p>
        </div>
      </div>

      {isPathsError ? (
        <ErrorState
          title="Onboarding paths failed to load"
          message={pathsError?.message || "There was a problem retrieving the onboarding paths."}
          onRetry={() => { refetchPaths(); }}
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
          {/* Left Column: Generate Path & Paths List */}
          <div className="space-y-6 lg:col-span-1">
            {/* Generate Path Form */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 bg-gradient-to-br from-card to-zinc-50/30 dark:to-zinc-950/20 shadow-sm">
              <CardHeader className="p-5 pb-3">
                <CardTitle className="text-sm font-bold flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-brand" />
                  Generate Training Path
                </CardTitle>
                <CardDescription className="text-xs">
                  Create a customized curriculum for any team role.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-5 pt-0 space-y-4">
                <form onSubmit={handleGeneratePath} className="space-y-3">
                  <div className="relative">
                    <Input
                      placeholder="e.g. DevOps Engineer..."
                      value={roleInput}
                      onChange={(e) => setRoleInput(e.target.value)}
                      disabled={generatePathMutation.isPending}
                      className="text-sm pr-10"
                    />
                    {generatePathMutation.isPending && (
                      <div className="absolute right-3 top-2.5">
                        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
                      </div>
                    )}
                  </div>

                  <Button
                    type="submit"
                    className="w-full text-xs font-semibold gap-1.5 h-9"
                    disabled={generatePathMutation.isPending || !roleInput.trim()}
                  >
                    <Plus className="h-4 w-4" />
                    Generate Path
                  </Button>
                </form>

                {/* Suggestions chips */}
                <div className="space-y-2">
                  <span className="text-3xs font-bold uppercase tracking-wider text-muted-foreground block">
                    Popular Suggestions
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {roleSuggestions.map((sug) => (
                      <button
                        key={sug}
                        type="button"
                        onClick={() => handleSuggestionClick(sug)}
                        disabled={generatePathMutation.isPending}
                        className="text-3xs px-2.5 py-1 border rounded-full hover:bg-accent hover:border-brand/40 text-muted-foreground hover:text-foreground font-medium transition-all"
                      >
                        {sug}
                      </button>
                    ))}
                  </div>
                </div>
              </CardContent>
            </Card>

            {/* List of Existing Paths */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
              <CardHeader className="p-5 pb-2">
                <CardTitle className="text-sm font-bold flex items-center gap-2">
                  <BookOpen className="h-4 w-4 text-brand" />
                  Existing Curriculums
                </CardTitle>
                <CardDescription className="text-xs">
                  Review and progress through current training tracks.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-0">
                {isPathsLoading ? (
                  <div className="p-6 flex flex-col items-center justify-center gap-2">
                    <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
                    <span className="text-xs text-muted-foreground">Loading curriculums...</span>
                  </div>
                ) : pathsList.length === 0 ? (
                  <div className="p-6 text-center text-xs text-muted-foreground italic">
                    No curriculums generated yet. Use the tool above to generate one.
                  </div>
                ) : (
                  <div className="divide-y divide-zinc-200/50 dark:divide-zinc-800/50 max-h-[350px] overflow-y-auto">
                    {pathsList.map((path: any) => {
                      const isActive = selectedPathId === path.id;
                      return (
                        <button
                          key={path.id}
                          type="button"
                          onClick={() => setSelectedPathId(path.id)}
                          className={`w-full text-left p-4 hover:bg-zinc-50/50 dark:hover:bg-zinc-950/20 transition-all flex flex-col gap-2 ${
                            isActive ? "bg-zinc-50 dark:bg-zinc-900 border-l-4 border-l-brand" : "border-l-4 border-l-transparent"
                          }`}
                        >
                          <div className="flex items-center justify-between w-full min-w-0">
                            <span className="text-xs font-bold text-foreground truncate max-w-[170px]">
                              {path.role}
                            </span>
                            {path.is_completed ? (
                              <Badge className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 text-3xs font-bold px-1.5 py-0.5 rounded-full uppercase hover:bg-emerald-500/10">
                                Completed
                              </Badge>
                            ) : (
                              <Badge className="bg-brand/10 text-brand border border-brand/20 text-3xs font-bold px-1.5 py-0.5 rounded-full uppercase hover:bg-brand/10">
                                In Progress
                              </Badge>
                            )}
                          </div>

                          <div className="flex items-center justify-between text-3xs font-medium text-muted-foreground">
                            <span>{path.step_count} step{path.step_count !== 1 ? "s" : ""}</span>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </CardContent>
            </Card>
          </div>

          {/* Right Column: Path Detail */}
          <div className="lg:col-span-2">
            {!selectedPathId ? (
              <EmptyState
                title="No training track selected"
                description="Choose an existing curriculum from the sidebar list or generate a new customized training path."
                icon={<GraduationCap className="h-6 w-6 text-muted-foreground" />}
                className="py-20 border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm"
              />
            ) : isPathDetailsLoading ? (
              <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm py-16">
                <CardContent className="flex flex-col items-center justify-center gap-3">
                  <Loader2 className="h-8 w-8 animate-spin text-brand" />
                  <span className="text-sm font-semibold text-muted-foreground">Retrieving steps from Knowledge Graph...</span>
                </CardContent>
              </Card>
            ) : selectedPath ? (
              <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
                <CardHeader className="p-6 border-b border-zinc-200/50 dark:border-zinc-800/50">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                    <div>
                      <div className="flex items-center gap-2">
                        <CardTitle className="text-lg font-bold text-foreground">
                          {selectedPath.role} Training Curriculum
                        </CardTitle>
                        {selectedPath.is_completed && (
                          <Badge className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 text-2xs font-bold py-0.5 rounded uppercase">
                            Finished
                          </Badge>
                        )}
                      </div>
                      <CardDescription className="text-xs">
                        Learn core entities and knowledge assets related to {selectedPath.role}.
                      </CardDescription>
                    </div>

                    {/* Progress indicator */}
                    <div className="flex items-center gap-3 bg-zinc-50 dark:bg-zinc-950/40 border p-3 rounded-xl min-w-[150px] justify-between">
                      <div className="space-y-0.5">
                        <span className="text-3xs font-bold uppercase tracking-wider text-muted-foreground">Progress</span>
                        <p className="text-xs font-bold text-foreground">
                          {selectedPath.completed_steps} / {selectedPath.steps?.length || 0} Steps
                        </p>
                      </div>
                      <div className="text-sm font-bold text-brand">
                        {selectedPath.steps?.length
                          ? Math.round((selectedPath.completed_steps / selectedPath.steps.length) * 100)
                          : 0}
                        %
                      </div>
                    </div>
                  </div>

                  <Progress
                    value={
                      selectedPath.steps?.length
                        ? (selectedPath.completed_steps / selectedPath.steps.length) * 100
                        : 0
                    }
                    className="h-1.5 mt-5 bg-zinc-100 dark:bg-zinc-800"
                  />
                </CardHeader>
                <CardContent className="p-6 space-y-4">
                  <div className="space-y-2">
                    <span className="text-2xs font-bold uppercase tracking-wider text-muted-foreground block mb-1">
                      Curriculum Modules
                    </span>

                    {(!selectedPath.steps || selectedPath.steps.length === 0) ? (
                      <p className="text-sm text-muted-foreground py-6 italic text-center">
                        This onboarding path has no modules.
                      </p>
                    ) : (
                      <div className="space-y-2.5">
                        {(selectedPath.steps as Step[]).map((step, idx) => (
                          <div
                            key={idx}
                            className={`flex items-start gap-4 p-4 border rounded-xl transition-all ${
                              step.completed
                                ? "bg-zinc-50/50 dark:bg-zinc-950/10 border-zinc-200 dark:border-zinc-800/80"
                                : "bg-background border-zinc-200 hover:border-zinc-300 dark:border-zinc-850 hover:dark:border-zinc-750"
                            }`}
                          >
                            <Checkbox
                              checked={!!step.completed}
                              onCheckedChange={() => handleToggleStep(idx)}
                              disabled={updatePathMutation.isPending}
                              id={`step-${idx}`}
                              className="mt-0.5 rounded h-4.5 w-4.5"
                            />

                            <div className="flex-1 space-y-1.5 min-w-0">
                              <label
                                htmlFor={`step-${idx}`}
                                className={`text-sm font-semibold select-none cursor-pointer leading-none ${
                                  step.completed
                                    ? "text-muted-foreground line-through decoration-muted-foreground/60"
                                    : "text-foreground"
                                }`}
                              >
                                {step.title}
                              </label>

                              {step.entity && (
                                <div className="flex items-center flex-wrap gap-2 text-xs">
                                  <span className="text-3xs text-muted-foreground font-semibold flex items-center gap-1">
                                    <Bookmark className="h-3 w-3 text-muted-foreground" />
                                    Related KG Entity:
                                  </span>

                                  <Link
                                    href={`/synapse/knowledge?q=${encodeURIComponent(step.entity.name)}`}
                                    className="inline-flex items-center gap-1 px-2.5 py-0.5 text-2xs font-bold rounded-full bg-brand/5 border border-brand/20 hover:border-brand/50 text-brand transition-all hover:bg-brand/10 select-none scale-95 origin-left"
                                  >
                                    {step.entity.name}
                                    <ArrowUpRight className="h-2.5 w-2.5" />
                                  </Link>

                                  <Badge variant="outline" className="text-3xs lowercase border-zinc-300 dark:border-zinc-700 bg-secondary/35 text-muted-foreground px-1.5 py-0">
                                    {step.entity.entity_type}
                                  </Badge>
                                </div>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </CardContent>
              </Card>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
