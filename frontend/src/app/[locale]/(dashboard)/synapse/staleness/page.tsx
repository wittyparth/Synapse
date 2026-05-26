"use client";

import { useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Button,
  Badge,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
  Textarea,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Checkbox,
  Label,
} from "@/components/ui";
import {
  RefreshCw,
  Clock,
  CheckCircle2,
  FileText,
  Activity,
  Eye,
  AlertOctagon,
} from "lucide-react";
import {
  useStalenessReviews,
  useStalenessDashboard,
  useUpdateStalenessReview,
  useRunStalenessScan,
} from "@/hooks/synapse";
import { PageHeader, ErrorState, StatCard } from "@/components/synapse/shared";
import { Skeleton } from "@/components/ui/skeleton";

export default function StalenessPage() {
  const [activeTab, setActiveTab] = useState<string>("all");
  const [selectedReviewId, setSelectedReviewId] = useState<string | null>(null);
  const [isReviewOpen, setIsReviewOpen] = useState(false);

  // Detail Modal Form State
  const [reviewStatus, setReviewStatus] = useState("pending_review");
  const [reviewNote, setReviewNote] = useState("");
  const [hasContradiction, setHasContradiction] = useState(false);

  // Queries
  const {
    data: dashboardData,
    isLoading: isDashLoading,
    refetch: refetchDash,
  } = useStalenessDashboard();

  const dashboard = (dashboardData || {}) as any;

  const {
    data: reviewsData,
    isLoading: isReviewsLoading,
    isError: isReviewsError,
    error: reviewsError,
    refetch: refetchReviews,
  } = useStalenessReviews({
    status: activeTab === "all" ? undefined : activeTab,
  });

  // Mutations
  const scanMutation = useRunStalenessScan();
  const updateMutation = useUpdateStalenessReview();

  const reviewsList = reviewsData?.items || [];

  const handleRunScan = () => {
    scanMutation.mutate(undefined, {
      onSuccess: () => {
        refetchDash();
        refetchReviews();
      },
    });
  };

  const handleQuickResolve = (reviewId: string) => {
    updateMutation.mutate({
      reviewId,
      data: { status: "resolved", review_note: "Quick resolved from queue" },
    });
  };

  const handleOpenReview = (review: any) => {
    setSelectedReviewId(review.id);
    setReviewStatus(review.status);
    setReviewNote("");
    setHasContradiction(false);
    setIsReviewOpen(true);
  };

  const handleReviewSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedReviewId) return;

    updateMutation.mutate(
      {
        reviewId: selectedReviewId,
        data: {
          status: reviewStatus,
          review_note: reviewNote.trim() || undefined,
          has_contradiction: hasContradiction,
        },
      },
      {
        onSuccess: () => {
          setIsReviewOpen(false);
          setSelectedReviewId(null);
        },
      }
    );
  };

  const scoreColor = (score: number | null) => {
    if (score === null || score === undefined) return "bg-zinc-100 text-zinc-700 dark:bg-zinc-900 border-zinc-200";
    if (score >= 0.7) return "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border-rose-200 dark:border-rose-800";
    if (score >= 0.4) return "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300 border-amber-200 dark:border-amber-800";
    return "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-200 dark:border-emerald-800";
  };

  return (
    <div className="space-y-6 pb-12 max-w-7xl mx-auto">
      {/* Top Page Header */}
      <PageHeader
        title="Staleness Triage Queue"
        subtitle="Analyze and review outdated knowledge assets and potential contradictions."
        action={
          <Button
            onClick={handleRunScan}
            disabled={scanMutation.isPending}
            className="gap-1.5 h-9 font-semibold text-xs bg-brand text-brand-foreground"
          >
            <RefreshCw className={`h-4 w-4 ${scanMutation.isPending && "animate-spin"}`} />
            <span>{scanMutation.isPending ? "Scanning graph..." : "Scan Knowledge"}</span>
          </Button>
        }
      />

      {/* Staleness Dashboard Overview */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-6">
        <StatCard
          title="Total Triage Items"
          value={isDashLoading ? "..." : String(dashboard.total || 0)}
          description="Total items tracked in review queue"
          icon={<Activity className="h-4 w-4 text-zinc-500" />}
          className="border-zinc-200/50 dark:border-zinc-800/50"
        />
        <StatCard
          title="Pending Attention"
          value={isDashLoading ? "..." : String(dashboard.pending_review || 0)}
          description="Awaiting manual audit verification"
          icon={<Clock className="h-4 w-4 text-zinc-500" />}
          trend={
            (dashboard.pending_review || 0) > 0
              ? { value: Number(dashboard.pending_review), isPositive: false, label: "items pending review" }
              : undefined
          }
          className="border-zinc-200/50 dark:border-zinc-800/50"
        />
        <StatCard
          title="High Staleness"
          value={isDashLoading ? "..." : String(dashboard.high_staleness || 0)}
          description="Assets with score >= 0.7"
          icon={<AlertOctagon className="h-4 w-4 text-rose-500" />}
          glow={(dashboard.high_staleness || 0) > 0}
          className="border-zinc-200/50 dark:border-zinc-800/50"
        />
      </div>

      {/* Main Review Queue */}
      <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
        <CardHeader className="p-6 pb-2">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="space-y-0.5">
              <CardTitle className="text-base font-bold flex items-center gap-2">
                <Clock className="h-4 w-4 text-brand" />
                Review Queue
              </CardTitle>
              <CardDescription className="text-xs">
                List of assets scored by age, contradictions, and data pattern analysis.
              </CardDescription>
            </div>

            {/* Filter Tabs */}
            <div className="flex flex-wrap gap-1 bg-secondary/35 p-1 border rounded-lg">
              {[
                { id: "all", label: "All" },
                { id: "pending_review", label: "Pending" },
                { id: "under_review", label: "Under Review" },
                { id: "resolved", label: "Resolved" },
              ].map((t) => (
                <button
                  key={t.id}
                  onClick={() => setActiveTab(t.id)}
                  className={`text-2xs font-semibold px-3 py-1.5 rounded-md transition-all ${
                    activeTab === t.id
                      ? "bg-background text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>
        </CardHeader>
        <CardContent className="p-6">
          {isReviewsLoading ? (
            <div className="space-y-4">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-12 w-full" />
              <Skeleton className="h-12 w-full" />
            </div>
          ) : isReviewsError ? (
            <ErrorState
              title="Review list failed to load"
              message={reviewsError?.message || "There was a problem retrieving review queue items."}
              onRetry={refetchReviews}
            />
          ) : reviewsList.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-12 text-center">
              <CheckCircle2 className="h-10 w-10 text-emerald-500 mb-3" />
              <p className="text-sm font-semibold text-foreground">Clean queue! No stale assets found</p>
              <p className="text-xs text-muted-foreground mt-1 max-w-[280px]">
                Your organizational knowledge base is fresh. Click "Scan Knowledge" to look for updates.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-zinc-200/50 dark:divide-zinc-800/50 border rounded-lg bg-background overflow-hidden">
              {reviewsList.map((review: any) => (
                <div
                  key={review.id}
                  className="flex flex-col sm:flex-row sm:items-center justify-between p-4 gap-3 hover:bg-zinc-50/50 dark:hover:bg-zinc-950/20 transition-colors"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="h-8.5 w-8.5 rounded-lg border bg-zinc-50 dark:bg-zinc-900 flex items-center justify-center shrink-0">
                      <FileText className="h-4.5 w-4.5 text-muted-foreground" />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-bold text-foreground truncate max-w-[200px]">
                          Asset: {review.id.slice(0, 8)}...
                        </span>
                        <Badge variant="outline" className="text-[10px] font-semibold tracking-wide lowercase px-1.5 py-0 bg-secondary/50 text-muted-foreground border-zinc-200">
                          {review.resource_type}
                        </Badge>
                      </div>
                      <p className="text-[10px] text-muted-foreground mt-0.5 capitalize">
                        Status: {review.status.replace("_", " ")}
                      </p>
                    </div>
                  </div>

                  <div className="flex items-center gap-4 flex-wrap shrink-0">
                    {/* Score badge */}
                    <div className="flex items-center gap-1.5">
                      <span className="text-3xs font-bold uppercase tracking-wider text-muted-foreground">Staleness Score:</span>
                      <Badge variant="outline" className={`text-2xs font-extrabold border py-0.5 px-2 rounded-md ${scoreColor(review.score)}`}>
                        {review.score !== null ? review.score.toFixed(2) : "n/a"}
                      </Badge>
                    </div>

                    {/* Actions */}
                    <div className="flex items-center gap-1.5">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handleOpenReview(review)}
                        className="h-8 gap-1 text-2xs font-bold"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Audit
                      </Button>

                      {review.status !== "resolved" && (
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => handleQuickResolve(review.id)}
                          className="h-8 text-emerald-500 hover:text-emerald-600 hover:bg-emerald-500/5 px-2"
                          title="Quick Resolve"
                        >
                          <CheckCircle2 className="h-4 w-4" />
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Review Dialog */}
      <Dialog open={isReviewOpen} onOpenChange={setIsReviewOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-1.5 text-base font-bold">
              <Clock className="h-5 w-5 text-brand" />
              Perform Staleness Audit
            </DialogTitle>
            <DialogDescription className="text-xs">
              Evaluate and document status changes for this asset.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleReviewSubmit} className="space-y-4 py-2">
            <div className="space-y-1.5">
              <Label htmlFor="rev-status" className="text-xs font-bold">Review Status</Label>
              <Select value={reviewStatus} onValueChange={setReviewStatus}>
                <SelectTrigger id="rev-status" className="h-8.5 text-xs">
                  <SelectValue placeholder="Select status" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="pending_review" className="text-xs">Pending Review</SelectItem>
                  <SelectItem value="under_review" className="text-xs">Under Review</SelectItem>
                  <SelectItem value="resolved" className="text-xs">Resolved (Uptodate)</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="rev-note" className="text-xs font-bold">Audit / Review Notes</Label>
              <Textarea
                id="rev-note"
                placeholder="Document verify details or actions needed..."
                value={reviewNote}
                onChange={(e) => setReviewNote(e.target.value)}
                className="text-xs min-h-[80px]"
              />
            </div>

            <div className="flex items-center gap-2 pt-1.5">
              <Checkbox
                id="rev-contra"
                checked={hasContradiction}
                onCheckedChange={(checked) => setHasContradiction(!!checked)}
                className="rounded h-4.5 w-4.5"
              />
              <Label htmlFor="rev-contra" className="text-xs font-semibold select-none cursor-pointer">
                Confirm this asset has direct structural contradictions
              </Label>
            </div>

            <DialogFooter className="gap-2 pt-2 border-t mt-4">
              <Button
                type="submit"
                size="sm"
                className="h-8.5 px-4 font-semibold text-xs"
                disabled={updateMutation.isPending}
              >
                Submit Audit
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setIsReviewOpen(false)}
                className="h-8.5 px-3 text-xs"
              >
                Cancel
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
