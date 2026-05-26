"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Textarea,
  Label,
} from "@/components/ui";
import { Button } from "@/components/ui";
import { apiClient, ApiError } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { ArrowLeft, Plus, Trash2 } from "lucide-react";

interface OptionInput {
  title: string;
  description: string;
  pros: string;
  cons: string;
}

export default function NewDecisionPage() {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [decidedBy, setDecidedBy] = useState("");
  const [chosenOption, setChosenOption] = useState("");
  const [tags, setTags] = useState("");
  const [options, setOptions] = useState<OptionInput[]>([
    { title: "", description: "", pros: "", cons: "" },
  ]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !description.trim()) return;

    setSubmitting(true);
    setError(null);

    try {
      const result = await apiClient.post<{ id: string }>("/v1/decisions", {
        title: title.trim(),
        description: description.trim(),
        tags: tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      });
      const decisionId = result.id;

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

      router.push(`${ROUTES.SYNAPSE_DECISIONS}/${decisionId}`);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Failed to create decision",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6 pb-8">
      <div className="flex items-center gap-4">
        <Link
          href={ROUTES.SYNAPSE_DECISIONS}
          className="text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <div>
          <h1 className="text-2xl font-bold">New Decision</h1>
          <p className="text-sm text-muted-foreground">
            Record an architectural or business decision
          </p>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Details</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="title">Title *</Label>
              <Input
                id="title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g., Replace PostgreSQL with CockroachDB"
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="description">Description *</Label>
              <Textarea
                id="description"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Why was this decision made? What context led to it?"
                rows={3}
                required
              />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label htmlFor="decidedBy">Decided By</Label>
                <Input
                  id="decidedBy"
                  value={decidedBy}
                  onChange={(e) => setDecidedBy(e.target.value)}
                  placeholder="Name or team"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="tags">Tags</Label>
                <Input
                  id="tags"
                  value={tags}
                  onChange={(e) => setTags(e.target.value)}
                  placeholder="Comma separated: infra, database"
                />
              </div>
            </div>
            <div className="space-y-2">
              <Label htmlFor="chosenOption">Chosen Option</Label>
              <Input
                id="chosenOption"
                value={chosenOption}
                onChange={(e) => setChosenOption(e.target.value)}
                placeholder="Which option was selected?"
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle className="text-lg">Options</CardTitle>
              <CardDescription>
                Alternatives that were considered
              </CardDescription>
            </div>
            <Button type="button" variant="outline" size="sm" onClick={addOption}>
              <Plus className="mr-1 h-4 w-4" />
              Add Option
            </Button>
          </CardHeader>
          <CardContent className="space-y-6">
            {options.map((option, idx) => (
              <div key={idx} className="rounded-lg border bg-card p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-sm font-medium">Option {idx + 1}</span>
                  {options.length > 1 && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => removeOption(idx)}
                      className="text-destructive"
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  )}
                </div>
                <div className="space-y-2">
                  <Input
                    value={option.title}
                    onChange={(e) => updateOption(idx, "title", e.target.value)}
                    placeholder="Option title"
                  />
                </div>
                <div className="space-y-2">
                  <Textarea
                    value={option.description}
                    onChange={(e) => updateOption(idx, "description", e.target.value)}
                    placeholder="Brief description"
                    rows={2}
                  />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="space-y-2">
                    <Label className="text-xs text-muted-foreground">Pros (one per line)</Label>
                    <Textarea
                      value={option.pros}
                      onChange={(e) => updateOption(idx, "pros", e.target.value)}
                      placeholder="Scalable&#10;Cost effective"
                      rows={3}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label className="text-xs text-muted-foreground">Cons (one per line)</Label>
                    <Textarea
                      value={option.cons}
                      onChange={(e) => updateOption(idx, "cons", e.target.value)}
                      placeholder="Complex migration&#10;New learning curve"
                      rows={3}
                    />
                  </div>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>

        <div className="flex justify-end gap-3">
          <Link href={ROUTES.SYNAPSE_DECISIONS}>
            <Button type="button" variant="outline">
              Cancel
            </Button>
          </Link>
          <Button type="submit" disabled={submitting || !title.trim() || !description.trim()}>
            {submitting ? "Creating..." : "Create Decision"}
          </Button>
        </div>
      </form>
    </div>
  );
}
