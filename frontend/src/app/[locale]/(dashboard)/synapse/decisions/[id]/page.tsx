"use client";

import { useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Badge,
  Button,
  Separator,
  Input,
  Textarea,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Label,
  Checkbox,
} from "@/components/ui";
import {
  ArrowLeft,
  Calendar,
  Check,
  Plus,
  AlertTriangle,
  CheckCircle2,
  User,
  Tag,
  ThumbsUp,
  ThumbsDown,
  GitBranch,
  Sparkles,
} from "lucide-react";
import { ROUTES } from "@/lib/constants";
import {
  useDecisionDetail,
  useUpdateDecision,
  useAddDecisionOption,
  useAddDecisionOutcome,
} from "@/hooks/synapse";
import { ErrorState, CopyButton, ConfidenceBar } from "@/components/synapse/shared";

const statusColors: Record<string, string> = {
  proposed: "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-800",
  accepted: "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800",
  rejected: "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border-rose-200 dark:border-rose-800",
  deprecated: "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300 border-amber-200 dark:border-amber-800",
};

const ratingColors: Record<string, string> = {
  satisfied: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-emerald-500/20",
  warning: "bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/20",
  critical: "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-rose-500/20",
};

export default function DecisionDetailPage() {
  const params = useParams();
  const decisionId = params.id as string;

  // Modals / forms state
  const [isAddingOption, setIsAddingOption] = useState(false);
  const [isLoggingOutcome, setIsLoggingOutcome] = useState(false);

  // Add Option Form State
  const [optionTitle, setOptionTitle] = useState("");
  const [optionDesc, setOptionDesc] = useState("");
  const [optionPros, setOptionPros] = useState("");
  const [optionCons, setOptionCons] = useState("");
  const [optionIsChosen, setOptionIsChosen] = useState(false);

  // Add Outcome Form State
  const [outcomeRating, setOutcomeRating] = useState("satisfied");
  const [outcomeSummary, setOutcomeSummary] = useState("");
  const [outcomeEvidence, setOutcomeEvidence] = useState("");

  // Queries
  const {
    data: decision,
    isLoading,
    isError,
    error,
    refetch,
  } = useDecisionDetail(decisionId);

  // Mutations
  const updateDecisionMutation = useUpdateDecision();
  const addOptionMutation = useAddDecisionOption();
  const addOutcomeMutation = useAddDecisionOutcome();

  const handleStatusChange = (newStatus: string) => {
    if (!decision) return;
    updateDecisionMutation.mutate({
      decisionId,
      data: { status: newStatus },
    });
  };

  const handleAddOptionSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!optionTitle.trim()) return;

    const prosArray = optionPros
      .split(",")
      .map((p) => p.trim())
      .filter((p) => p !== "");
    const consArray = optionCons
      .split(",")
      .map((c) => c.trim())
      .filter((c) => c !== "");

    addOptionMutation.mutate(
      {
        decisionId,
        data: {
          title: optionTitle.trim(),
          description: optionDesc.trim() || undefined,
          pros: prosArray,
          cons: consArray,
          is_chosen: optionIsChosen,
        },
      },
      {
        onSuccess: () => {
          setOptionTitle("");
          setOptionDesc("");
          setOptionPros("");
          setOptionCons("");
          setOptionIsChosen(false);
          setIsAddingOption(false);
        },
      }
    );
  };

  const handleAddOutcomeSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!outcomeSummary.trim()) return;

    addOutcomeMutation.mutate(
      {
        decisionId,
        data: {
          rating: outcomeRating,
          summary: outcomeSummary.trim(),
          evidence: outcomeEvidence.trim() || undefined,
          documented_at: new Date().toISOString(),
        },
      },
      {
        onSuccess: () => {
          setOutcomeSummary("");
          setOutcomeEvidence("");
          setOutcomeRating("satisfied");
          setIsLoggingOutcome(false);
        },
      }
    );
  };

  if (isLoading) {
    return (
      <div className="space-y-6 animate-pulse max-w-7xl mx-auto">
        <div className="h-6 w-32 bg-muted rounded" />
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-6">
            <Card>
              <CardHeader>
                <div className="h-6 w-3/4 bg-muted rounded mb-2" />
                <div className="h-4 w-1/4 bg-muted rounded" />
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="h-4 w-full bg-muted rounded" />
                <div className="h-4 w-full bg-muted rounded" />
                <div className="h-4 w-2/3 bg-muted rounded" />
              </CardContent>
            </Card>
          </div>
          <div className="space-y-6">
            <Card>
              <CardHeader>
                <div className="h-5 w-24 bg-muted rounded" />
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="h-8 w-full bg-muted rounded" />
                <div className="h-8 w-full bg-muted rounded" />
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    );
  }

  if (isError || !decision) {
    return (
      <div className="space-y-6 pb-8 max-w-7xl mx-auto">
        <Link
          href={ROUTES.SYNAPSE_DECISIONS}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Decisions
        </Link>
        <ErrorState
          title="Decision details failed to load"
          message={error?.message || "There was a problem retrieving the decision records."}
          onRetry={() => { refetch(); }}
        />
      </div>
    );
  }

  const currentUrl = typeof window !== "undefined" ? window.location.href : "";
  const statusColor = statusColors[decision.status] || "bg-secondary text-secondary-foreground";

  return (
    <div className="space-y-6 pb-12 max-w-7xl mx-auto">
      {/* Top Navigation & Share Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <Link
          href={ROUTES.SYNAPSE_DECISIONS}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Decisions
        </Link>

        <div className="flex items-center gap-2">
          <CopyButton value={currentUrl} showText variant="outline" size="sm" />
        </div>
      </div>

      {/* Main Grid Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left 2/3: Title, Narrative description, Options & Outcomes */}
        <div className="lg:col-span-2 space-y-6">
          {/* Decision ADR Card */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
            <CardHeader className="p-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1.5 flex-1 min-w-[250px]">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <CardTitle className="text-xl sm:text-2xl font-bold tracking-tight text-foreground">
                      {decision.title}
                    </CardTitle>
                    <Badge variant="outline" className={`text-2xs font-extrabold uppercase py-0.5 px-2 rounded-full tracking-wider shrink-0 ${statusColor}`}>
                      {decision.status}
                    </Badge>
                    <Badge className="bg-brand/10 border border-brand/20 text-brand text-2xs font-extrabold uppercase py-0.5 px-2 rounded-full tracking-wider shrink-0 hover:bg-brand/10">
                      {decision.decision_type || "general"}
                    </Badge>
                  </div>
                  <CardDescription className="text-xs font-semibold text-muted-foreground flex items-center gap-1">
                    <Calendar className="h-3.5 w-3.5" />
                    Decided on {decision.decided_at ? new Date(decision.decided_at).toLocaleDateString(undefined, { dateStyle: "medium" }) : "Unspecified date"}
                  </CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent className="p-6 pt-0 space-y-5">
              {decision.description && (
                <div className="space-y-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                    Description & Narrative
                  </h3>
                  <p className="text-sm leading-relaxed text-foreground/90 whitespace-pre-wrap">
                    {decision.description}
                  </p>
                </div>
              )}

              {decision.context && (
                <div className="space-y-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                    Technical Context & Constraints
                  </h3>
                  <div className="p-4 bg-zinc-50 dark:bg-zinc-950/40 rounded-xl border border-zinc-200/50 dark:border-zinc-800/50 text-sm leading-relaxed text-foreground/80 whitespace-pre-wrap">
                    {decision.context}
                  </div>
                </div>
              )}

              {/* Stakeholders list */}
              {decision.stakeholders && decision.stakeholders.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                    Involved Stakeholders
                  </h3>
                  <div className="flex flex-wrap gap-1.5">
                    {decision.stakeholders.map((s: any, idx: number) => (
                      <Badge
                        key={idx}
                        variant="outline"
                        className="bg-secondary/40 border border-zinc-200 dark:border-zinc-800 text-muted-foreground text-xs font-semibold py-0.5 px-2 rounded-full gap-1 flex items-center select-none"
                      >
                        <User className="h-3 w-3" />
                        {s}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Options Section */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 flex flex-row items-center justify-between pb-3">
              <div>
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <GitBranch className="h-4 w-4 text-brand" />
                  Options Evaluated
                </CardTitle>
                <CardDescription className="text-xs">
                  Tradeoffs and details of solutions examined during deciding.
                </CardDescription>
              </div>

              {!isAddingOption && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setIsAddingOption(true)}
                  className="h-8 gap-1.5 text-xs font-semibold"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add Option
                </Button>
              )}
            </CardHeader>
            <CardContent className="p-6 pt-0 space-y-6">
              {isAddingOption && (
                <form onSubmit={handleAddOptionSubmit} className="space-y-4 p-4 border border-dashed rounded-xl bg-zinc-50/50 dark:bg-zinc-950/20 border-zinc-300 dark:border-zinc-800 animate-fade-in-up">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="opt-title" className="text-xs font-bold">Option Title *</Label>
                      <Input
                        id="opt-title"
                        placeholder="e.g. PostgreSQL with JSONB"
                        value={optionTitle}
                        onChange={(e) => setOptionTitle(e.target.value)}
                        className="h-8 text-xs"
                        required
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="opt-desc" className="text-xs font-bold">Short Description</Label>
                      <Input
                        id="opt-desc"
                        placeholder="Core persistence strategy"
                        value={optionDesc}
                        onChange={(e) => setOptionDesc(e.target.value)}
                        className="h-8 text-xs"
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="opt-pros" className="text-xs font-bold">Pros (comma separated)</Label>
                      <Input
                        id="opt-pros"
                        placeholder="easy migrations, strong consistency"
                        value={optionPros}
                        onChange={(e) => setOptionPros(e.target.value)}
                        className="h-8 text-xs"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="opt-cons" className="text-xs font-bold">Cons (comma separated)</Label>
                      <Input
                        id="opt-cons"
                        placeholder="no strict schema validation, complex analytics"
                        value={optionCons}
                        onChange={(e) => setOptionCons(e.target.value)}
                        className="h-8 text-xs"
                      />
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    <Checkbox
                      id="opt-chosen"
                      checked={optionIsChosen}
                      onCheckedChange={(checked: any) => setOptionIsChosen(!!checked)}
                      className="rounded h-4.5 w-4.5"
                    />
                    <Label htmlFor="opt-chosen" className="text-xs font-semibold select-none cursor-pointer">
                      Mark as chosen/selected option for this decision
                    </Label>
                  </div>

                  <div className="flex gap-2 justify-end">
                    <Button
                      type="submit"
                      size="sm"
                      className="h-8 px-4 text-xs font-semibold"
                      disabled={addOptionMutation.isPending || !optionTitle.trim()}
                    >
                      Add Option
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setIsAddingOption(false);
                        setOptionTitle("");
                        setOptionDesc("");
                        setOptionPros("");
                        setOptionCons("");
                        setOptionIsChosen(false);
                      }}
                      className="h-8 px-3 text-xs text-muted-foreground"
                    >
                      Cancel
                    </Button>
                  </div>
                </form>
              )}

              {decision.options && decision.options.length > 0 ? (
                <div className="grid grid-cols-1 gap-4">
                  {decision.options.map((opt: any) => (
                    <Card
                      key={opt.id}
                      className={`overflow-hidden border transition-all duration-200 ${
                        opt.is_chosen
                          ? "border-emerald-500/50 bg-emerald-500/5 dark:bg-emerald-950/10 shadow-sm"
                          : "border-zinc-200/60 dark:border-zinc-800/60"
                      }`}
                    >
                      <CardHeader className="p-4 flex flex-row items-start justify-between pb-2 bg-zinc-50/50 dark:bg-zinc-950/40 border-b">
                        <div className="space-y-0.5">
                          <CardTitle className="text-sm font-bold text-foreground">
                            {opt.title}
                          </CardTitle>
                          {opt.description && (
                            <CardDescription className="text-2xs">
                              {opt.description}
                            </CardDescription>
                          )}
                        </div>

                        {opt.is_chosen && (
                          <Badge className="bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 border border-emerald-500/35 hover:bg-emerald-500/20 text-3xs font-extrabold flex items-center gap-1 uppercase rounded-full px-2 py-0.5 select-none">
                            <Check className="h-3 w-3" />
                            Chosen
                          </Badge>
                        )}
                      </CardHeader>
                      <CardContent className="p-4 grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
                        {/* Pros */}
                        <div className="space-y-2 border-r pr-2 last:border-0 dark:border-zinc-800">
                          <span className="text-3xs font-extrabold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 flex items-center gap-1 select-none">
                            <ThumbsUp className="h-3 w-3 shrink-0" />
                            Advantages / Pros
                          </span>
                          {opt.pros && opt.pros.length > 0 ? (
                            <ul className="space-y-1.5 list-none pl-0">
                              {opt.pros.map((pro: string, idx: number) => (
                                <li key={idx} className="flex items-start gap-1.5 text-foreground/80 leading-relaxed">
                                  <span className="text-emerald-500 font-bold mt-0.5 shrink-0 select-none">+</span>
                                  <span>{pro}</span>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <p className="text-2xs text-muted-foreground italic">No pros listed.</p>
                          )}
                        </div>

                        {/* Cons */}
                        <div className="space-y-2">
                          <span className="text-3xs font-extrabold uppercase tracking-wider text-rose-600 dark:text-rose-400 flex items-center gap-1 select-none">
                            <ThumbsDown className="h-3 w-3 shrink-0" />
                            Drawbacks / Cons
                          </span>
                          {opt.cons && opt.cons.length > 0 ? (
                            <ul className="space-y-1.5 list-none pl-0">
                              {opt.cons.map((con: string, idx: number) => (
                                <li key={idx} className="flex items-start gap-1.5 text-foreground/80 leading-relaxed">
                                  <span className="text-rose-500 font-bold mt-0.5 shrink-0 select-none">&minus;</span>
                                  <span>{con}</span>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <p className="text-2xs text-muted-foreground italic">No cons listed.</p>
                          )}
                        </div>
                      </CardContent>
                    </Card>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground py-6 text-center italic border rounded-lg border-dashed">
                  No decision options logged. Click "Add Option" to record alternatives.
                </p>
              )}
            </CardContent>
          </Card>

          {/* Outcomes Section */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 flex flex-row items-center justify-between pb-3">
              <div>
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <CheckCircle2 className="h-4 w-4 text-brand" />
                  Logged Outcomes
                </CardTitle>
                <CardDescription className="text-xs">
                  Evidence and observations logged post-implementation.
                </CardDescription>
              </div>

              {!isLoggingOutcome && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setIsLoggingOutcome(true)}
                  className="h-8 gap-1.5 text-xs font-semibold"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Log Outcome
                </Button>
              )}
            </CardHeader>
            <CardContent className="p-6 pt-0 space-y-6">
              {isLoggingOutcome && (
                <form onSubmit={handleAddOutcomeSubmit} className="space-y-4 p-4 border border-dashed rounded-xl bg-zinc-50/50 dark:bg-zinc-950/20 border-zinc-300 dark:border-zinc-800 animate-fade-in-up">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                    <div className="space-y-1.5 sm:col-span-1">
                      <Label htmlFor="out-rating" className="text-xs font-bold">Outcome Status *</Label>
                      <Select value={outcomeRating} onValueChange={setOutcomeRating}>
                        <SelectTrigger id="out-rating" className="h-8 text-xs">
                          <SelectValue placeholder="Select outcome rating" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="satisfied" className="text-xs">Satisfied</SelectItem>
                          <SelectItem value="warning" className="text-xs">Warning / Concern</SelectItem>
                          <SelectItem value="critical" className="text-xs">Critical Issue</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="space-y-1.5 sm:col-span-2">
                      <Label htmlFor="out-summary" className="text-xs font-bold">Outcome Summary *</Label>
                      <Input
                        id="out-summary"
                        placeholder="e.g. Reduced query response times by 35%."
                        value={outcomeSummary}
                        onChange={(e) => setOutcomeSummary(e.target.value)}
                        className="h-8 text-xs"
                        required
                      />
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="out-evidence" className="text-xs font-bold">Evidence / Notes</Label>
                    <Textarea
                      id="out-evidence"
                      placeholder="e.g. Grafana dashboards show average response of 23ms down from 40ms."
                      value={outcomeEvidence}
                      onChange={(e) => setOutcomeEvidence(e.target.value)}
                      className="text-xs min-h-[70px]"
                    />
                  </div>

                  <div className="flex gap-2 justify-end">
                    <Button
                      type="submit"
                      size="sm"
                      className="h-8 px-4 text-xs font-semibold"
                      disabled={addOutcomeMutation.isPending || !outcomeSummary.trim()}
                    >
                      Log Outcome
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setIsLoggingOutcome(false);
                        setOutcomeSummary("");
                        setOutcomeEvidence("");
                        setOutcomeRating("satisfied");
                      }}
                      className="h-8 px-3 text-xs text-muted-foreground"
                    >
                      Cancel
                    </Button>
                  </div>
                </form>
              )}

              {decision.outcomes && decision.outcomes.length > 0 ? (
                <div className="relative border-l border-zinc-200 dark:border-zinc-850 ml-3 pl-6 space-y-6 pt-2">
                  {decision.outcomes.map((out: any) => {
                    const formattedDate = out.documented_at
                      ? new Date(out.documented_at).toLocaleDateString(undefined, { dateStyle: "medium" })
                      : "Recently";

                    let outcomeIcon = <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />;
                    if (out.rating === "warning") {
                      outcomeIcon = <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />;
                    } else if (out.rating === "critical") {
                      outcomeIcon = <AlertTriangle className="h-3.5 w-3.5 text-rose-500" />;
                    }

                    return (
                      <div key={out.id} className="relative group">
                        {/* Dot indicator */}
                        <div
                          className={`absolute -left-[31px] top-1 flex h-4.5 w-4.5 items-center justify-center rounded-full border-2 bg-background ${
                            ratingColors[out.rating] || "border-zinc-300 dark:border-zinc-700"
                          }`}
                        >
                          {outcomeIcon}
                        </div>

                        {/* Outcome detail */}
                        <div className="space-y-1 min-w-0">
                          <div className="flex flex-col sm:flex-row sm:items-center gap-1.5 justify-between">
                            <h4 className="text-sm font-semibold text-foreground truncate max-w-md">
                              {out.summary}
                            </h4>
                            <span className="text-[10px] font-semibold text-muted-foreground bg-secondary px-2 py-0.5 rounded whitespace-nowrap">
                              {formattedDate}
                            </span>
                          </div>

                          {out.evidence && (
                            <p className="text-xs text-muted-foreground leading-relaxed">
                              {out.evidence}
                            </p>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground py-6 text-center italic border rounded-lg border-dashed">
                  No post-decisional outcomes recorded yet. Log observations using the button above.
                </p>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right 1/3: Decision properties, Status changer, Tags */}
        <div className="space-y-6">
          {/* Status Change Card */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
            <CardHeader className="p-5 pb-3">
              <CardTitle className="text-sm font-bold flex items-center gap-2">
                <GitBranch className="h-4 w-4 text-brand" />
                Align Status
              </CardTitle>
              <CardDescription className="text-xs">
                Update ADR lifecycle status across the workspace.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 pt-0 space-y-3">
              <div className="space-y-1.5">
                <Select value={decision.status} onValueChange={handleStatusChange}>
                  <SelectTrigger className="h-9 text-xs">
                    <SelectValue placeholder="Update status" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="proposed" className="text-xs">Proposed</SelectItem>
                    <SelectItem value="accepted" className="text-xs">Accepted</SelectItem>
                    <SelectItem value="rejected" className="text-xs">Rejected</SelectItem>
                    <SelectItem value="deprecated" className="text-xs">Deprecated</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              {updateDecisionMutation.isPending && (
                <div className="text-3xs text-muted-foreground animate-pulse text-center">
                  Propagating status change to knowledge graph...
                </div>
              )}
            </CardContent>
          </Card>

          {/* Decision Properties Card */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
            <CardHeader className="p-5 pb-3">
              <CardTitle className="text-sm font-bold flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-brand" />
                ADR Intelligence
              </CardTitle>
              <CardDescription className="text-xs">
                System properties extracted from the document source.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 pt-0 space-y-5 text-xs">
              <div className="space-y-1.5">
                <span className="text-3xs font-extrabold uppercase tracking-wider text-muted-foreground">Confidence Score</span>
                <div className="space-y-1">
                  <ConfidenceBar value={decision.extraction_confidence ?? 1.0} />
                  <div className="flex justify-between text-3xs font-semibold text-muted-foreground mt-1">
                    <span>Low Confidence</span>
                    <span className="text-foreground">{( (decision.extraction_confidence ?? 1.0) * 100 ).toFixed(0)}%</span>
                  </div>
                </div>
              </div>

              <Separator className="bg-zinc-200/60 dark:bg-zinc-800/60" />

              <div className="space-y-2">
                <span className="text-3xs font-extrabold uppercase tracking-wider text-muted-foreground block">Curriculum Dates</span>
                <div className="space-y-1.5">
                  <div className="flex justify-between">
                    <span className="text-muted-foreground font-medium">Decided:</span>
                    <span className="font-bold text-foreground">
                      {decision.decided_at ? new Date(decision.decided_at).toLocaleDateString() : "n/a"}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground font-medium">Effective:</span>
                    <span className="font-bold text-foreground">
                      {decision.effective_at ? new Date(decision.effective_at).toLocaleDateString() : "n/a"}
                    </span>
                  </div>
                </div>
              </div>

              {/* Tags Section */}
              {decision.tags && decision.tags.length > 0 && (
                <>
                  <Separator className="bg-zinc-200/60 dark:bg-zinc-800/60" />
                  <div className="space-y-2">
                    <span className="text-3xs font-extrabold uppercase tracking-wider text-muted-foreground block flex items-center gap-1">
                      <Tag className="h-3.5 w-3.5" />
                      Associated Tags
                    </span>
                    <div className="flex flex-wrap gap-1">
                      {decision.tags.map((tag: string, idx: number) => (
                        <Badge
                          key={idx}
                          variant="secondary"
                          className="bg-secondary/45 border text-muted-foreground hover:bg-secondary/60 text-3xs font-semibold px-2 py-0"
                        >
                          {tag}
                        </Badge>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
