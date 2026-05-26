"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { PageHeader } from "@/components/synapse/shared/page-header";
import { useCreateDecision } from "@/hooks/synapse";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ArrowLeft, ArrowRight, Plus, Trash2, CheckCircle2 } from "lucide-react";
import { ROUTES } from "@/lib/constants";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";

interface OptionInput {
  title: string;
  description: string;
  pros: string;
  cons: string;
}

export default function NewDecisionPage() {
  const router = useRouter();
  const createMutation = useCreateDecision();

  // Form Step State
  const [step, setStep] = useState(1);

  // Form Fields State
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [context, setContext] = useState("");
  const [decisionType, setDecisionType] = useState("general");
  const [status, setStatus] = useState("proposed");
  const [decidedAt, setDecidedAt] = useState("");
  const [effectiveAt, setEffectiveAt] = useState("");
  const [tags, setTags] = useState("");

  const [options, setOptions] = useState<OptionInput[]>([
    { title: "", description: "", pros: "", cons: "" },
  ]);

  const [submitting, setSubmitting] = useState(false);

  const addOption = () => {
    setOptions([...options, { title: "", description: "", pros: "", cons: "" }]);
  };

  const removeOption = (idx: number) => {
    setOptions(options.filter((_, i) => i !== idx));
  };

  const updateOption = (idx: number, field: keyof OptionInput, value: string) => {
    const updated = [...options];
    updated[idx] = { ...updated[idx], [field]: value } as OptionInput;
    setOptions(updated);
  };

  const nextStep = () => {
    if (step === 1 && !title.trim()) {
      toast.error("Please enter a title for the decision.");
      return;
    }
    if (step === 2 && !description.trim()) {
      toast.error("Please enter a description for the decision.");
      return;
    }
    setStep((s) => s + 1);
  };

  const prevStep = () => {
    setStep((s) => s - 1);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !description.trim()) {
      toast.error("Title and description are required.");
      return;
    }

    setSubmitting(true);

    try {
      // Step 1: Create Decision
      const decisionData = {
        title: title.trim(),
        description: description.trim(),
        context: context.trim() || undefined,
        decision_type: decisionType,
        status: status,
        decided_at: decidedAt || undefined,
        effective_at: effectiveAt || undefined,
        tags: tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      };

      const result = await createMutation.mutateAsync(decisionData);
      const decisionId = result.id;

      // Step 2: Create Options sequentially
      const validOptions = options.filter((o) => o.title.trim());
      for (const option of validOptions) {
        await apiClient.post(`/v1/decisions/${decisionId}/options`, {
          title: option.title.trim(),
          description: option.description.trim() || undefined,
          pros: option.pros
            .split("\n")
            .map((p) => p.trim())
            .filter(Boolean),
          cons: option.cons
            .split("\n")
            .map((c) => c.trim())
            .filter(Boolean),
        });
      }

      toast.success("Decision recorded successfully!");
      router.push(`/synapse/decisions/${decisionId}`);
    } catch (err: any) {
      toast.error(err.message || "Failed to record decision.");
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6 pb-8 select-none">
      {/* Back Button */}
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="icon" asChild className="h-8 w-8 hover:bg-secondary">
          <Link href={ROUTES.SYNAPSE_DECISIONS}>
            <ArrowLeft className="h-4.5 w-4.5" />
          </Link>
        </Button>
        <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
          Cancel & Back
        </span>
      </div>

      <PageHeader
        title="Record ADR"
        subtitle="Log an Architectural Decision Record to align your development stack."
      />

      {/* Progress Steps Indicator */}
      <div className="flex items-center gap-4 bg-secondary/25 border p-3 rounded-lg text-xs font-bold text-muted-foreground justify-around">
        <div className={cn("flex items-center gap-1.5", step === 1 && "text-brand")}>
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-secondary border text-[10px]">1</span>
          <span>Details</span>
        </div>
        <div className="h-px w-8 bg-zinc-300 dark:bg-zinc-700" />
        <div className={cn("flex items-center gap-1.5", step === 2 && "text-brand")}>
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-secondary border text-[10px]">2</span>
          <span>Narrative</span>
        </div>
        <div className="h-px w-8 bg-zinc-300 dark:bg-zinc-700" />
        <div className={cn("flex items-center gap-1.5", step === 3 && "text-brand")}>
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-secondary border text-[10px]">3</span>
          <span>Options</span>
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        {/* Step 1: Basic Details */}
        {step === 1 && (
          <Card className="animate-fade-in-up">
            <CardHeader>
              <CardTitle className="text-base font-bold">Step 1: General Details</CardTitle>
              <CardDescription>Enter decision title, status, and classification type.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="title">Title *</Label>
                <Input
                  id="title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g., Adopt Turborepo for monorepo tooling"
                  required
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="type">Decision Type</Label>
                  <Select value={decisionType} onValueChange={setDecisionType}>
                    <SelectTrigger id="type">
                      <SelectValue placeholder="Select type" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="general">General Architecture</SelectItem>
                      <SelectItem value="infrastructure">Infrastructure & Ops</SelectItem>
                      <SelectItem value="database">Database & Cache</SelectItem>
                      <SelectItem value="frontend">Frontend Stack</SelectItem>
                      <SelectItem value="security">Security & Compliance</SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="status">Status</Label>
                  <Select value={status} onValueChange={setStatus}>
                    <SelectTrigger id="status">
                      <SelectValue placeholder="Select status" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="proposed">Proposed (Draft)</SelectItem>
                      <SelectItem value="accepted">Accepted (Active)</SelectItem>
                      <SelectItem value="rejected">Rejected (Discarded)</SelectItem>
                      <SelectItem value="superseded">Superseded</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="decidedAt">Decided Date</Label>
                  <Input
                    id="decidedAt"
                    type="date"
                    value={decidedAt}
                    onChange={(e) => setDecidedAt(e.target.value)}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="effectiveAt">Effective Date</Label>
                  <Input
                    id="effectiveAt"
                    type="date"
                    value={effectiveAt}
                    onChange={(e) => setEffectiveAt(e.target.value)}
                  />
                </div>
              </div>

              <div className="space-y-2">
                <Label htmlFor="tags">Tags (comma separated)</Label>
                <Input
                  id="tags"
                  value={tags}
                  onChange={(e) => setTags(e.target.value)}
                  placeholder="infra, scale, nextjs"
                />
              </div>
            </CardContent>
          </Card>
        )}

        {/* Step 2: Description & Context */}
        {step === 2 && (
          <Card className="animate-fade-in-up">
            <CardHeader>
              <CardTitle className="text-base font-bold">Step 2: Context & Narrative</CardTitle>
              <CardDescription>Document the background context and details of the decision.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="description">Description (Core Choice) *</Label>
                <Textarea
                  id="description"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="What is the decision we are making? Formulate the exact choice."
                  rows={4}
                  required
                />
              </div>

              <div className="space-y-2">
                <Label htmlFor="context">Narrative Context (Background)</Label>
                <Textarea
                  id="context"
                  value={context}
                  onChange={(e) => setContext(e.target.value)}
                  placeholder="What context or problem statement led to this decision? What are the constraints?"
                  rows={4}
                />
              </div>
            </CardContent>
          </Card>
        )}

        {/* Step 3: Alternatives / Options */}
        {step === 3 && (
          <Card className="animate-fade-in-up">
            <CardHeader className="flex flex-row items-center justify-between">
              <div>
                <CardTitle className="text-base font-bold">Step 3: Alternatives</CardTitle>
                <CardDescription>Document options considered, pros/cons, and which is chosen.</CardDescription>
              </div>
              <Button type="button" variant="outline" size="sm" onClick={addOption} className="h-8 gap-1">
                <Plus className="h-3.5 w-3.5" />
                <span>Add Option</span>
              </Button>
            </CardHeader>
            <CardContent className="space-y-6">
              {options.map((option, idx) => (
                <div key={idx} className="rounded-lg border bg-secondary/5 p-4 space-y-4 relative">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-muted-foreground uppercase tracking-wider">
                      Option #{idx + 1}
                    </span>
                    {options.length > 1 && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        onClick={() => removeOption(idx)}
                        className="h-8 w-8 text-rose-500 hover:text-rose-600 hover:bg-rose-500/5 rounded-full"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    )}
                  </div>

                  <div className="space-y-2">
                    <Label className="text-xs">Option Title *</Label>
                    <Input
                      value={option.title}
                      onChange={(e) => updateOption(idx, "title", e.target.value)}
                      placeholder="e.g., Turborepo"
                      required
                    />
                  </div>

                  <div className="space-y-2">
                    <Label className="text-xs">Description</Label>
                    <Textarea
                      value={option.description}
                      onChange={(e) => updateOption(idx, "description", e.target.value)}
                      placeholder="Brief summary of this alternative..."
                      rows={2}
                    />
                  </div>

                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label className="text-[10px] uppercase font-bold text-emerald-600 dark:text-emerald-400">
                        Pros (one per line)
                      </Label>
                      <Textarea
                        value={option.pros}
                        onChange={(e) => updateOption(idx, "pros", e.target.value)}
                        placeholder="Fast caching&#10;Easy migration"
                        rows={3}
                        className="text-xs"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label className="text-[10px] uppercase font-bold text-rose-600 dark:text-rose-400">
                        Cons (one per line)
                      </Label>
                      <Textarea
                        value={option.cons}
                        onChange={(e) => updateOption(idx, "cons", e.target.value)}
                        placeholder="Vercel lock-in&#10;Learning curve"
                        rows={3}
                        className="text-xs"
                      />
                    </div>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        )}

        {/* Buttons Controls */}
        <div className="flex justify-between border-t pt-4">
          <div>
            {step > 1 && (
              <Button type="button" variant="outline" onClick={prevStep} disabled={submitting}>
                <ArrowLeft className="mr-2 h-4 w-4" />
                <span>Previous Step</span>
              </Button>
            )}
          </div>

          <div className="flex gap-2">
            {step < 3 ? (
              <Button type="button" onClick={nextStep}>
                <span>Next Step</span>
                <ArrowRight className="ml-2 h-4 w-4" />
              </Button>
            ) : (
              <Button type="submit" disabled={submitting || !title.trim() || !description.trim()} className="bg-brand text-brand-foreground">
                <CheckCircle2 className="mr-1.5 h-4.5 w-4.5" />
                <span>{submitting ? "Saving ADR..." : "Record Decision"}</span>
              </Button>
            )}
          </div>
        </div>
      </form>
    </div>
  );
}
