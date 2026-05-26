"use client";

import { useState, useRef, useEffect } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
  Skeleton,
  Badge,
} from "@/components/ui";
import { Button } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { Search, Send, BookOpen, ThumbsUp, ThumbsDown } from "lucide-react";
import type { EntityRead } from "@/lib/api";

interface SearchCitation {
  source_type?: string;
  relevance_score?: number;
  excerpt?: string;
}

interface SearchResponse {
  query: string;
  answer: string;
  citations: SearchCitation[];
  entities: EntityRead[];
}

function CitationBadge({ citation, index }: { citation: SearchCitation; index: number }) {
  return (
    <div className="rounded-lg border bg-card p-3 text-sm">
      <div className="flex items-start gap-2">
        <Badge variant="secondary" className="shrink-0 mt-0.5 text-xs">
          [{index + 1}]
        </Badge>
        <div>
          <p className="text-xs text-muted-foreground mb-1">
            {citation.source_type} &middot; Score: {((citation.relevance_score ?? 0) * 100).toFixed(0)}%
          </p>
          <p className="text-sm leading-relaxed">&ldquo;{citation.excerpt}&rdquo;</p>
        </div>
      </div>
    </div>
  );
}

function RelatedEntityCard({ entity }: { entity: EntityRead }) {
  return (
    <div className="flex items-center gap-2 rounded-lg border bg-card p-2 text-sm">
      <div className="h-8 w-8 rounded-full bg-secondary flex items-center justify-center text-xs font-bold text-muted-foreground">
        {entity.name.charAt(0)}
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{entity.name}</p>
        <p className="truncate text-xs text-muted-foreground">{entity.entity_type}</p>
      </div>
    </div>
  );
}

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<"up" | "down" | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const handleSearch = async () => {
    const trimmed = query.trim();
    if (!trimmed || loading) return;

    setLoading(true);
    setError(null);
    setResult(null);
    setFeedback(null);

    try {
      const data = await apiClient.post<SearchResponse>("/v1/search/ask", {
        query: trimmed,
      });
      setResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setLoading(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSearch();
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6 pb-8">
      <div>
        <h1 className="text-2xl font-bold">Knowledge Search</h1>
        <p className="text-sm text-muted-foreground">
          Ask questions about your organization&apos;s knowledge
        </p>
      </div>

      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask anything... e.g., What architecture decisions were made for auth?"
            className="pl-9 pr-4"
          />
        </div>
        <Button onClick={handleSearch} disabled={!query.trim() || loading}>
          {loading ? (
            <span className="flex items-center gap-2">
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
              Searching...
            </span>
          ) : (
            <>
              <Send className="mr-2 h-4 w-4" />
              Ask
            </>
          )}
        </Button>
      </div>

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive">
          {error}
        </div>
      )}

      {loading && (
        <Card>
          <CardContent className="space-y-3 p-4">
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-5/6" />
            <Skeleton className="h-4 w-2/3" />
          </CardContent>
        </Card>
      )}

      {result && (
        <>
          <Card>
            <CardHeader>
              <div className="flex items-center justify-between">
                <CardTitle className="text-lg">Answer</CardTitle>
                <div className="flex items-center gap-1">
                  <Button
                    variant="ghost"
                    size="sm"
                    className={feedback === "up" ? "text-green-500" : ""}
                    onClick={() => setFeedback(feedback === "up" ? null : "up")}
                  >
                    <ThumbsUp className="h-4 w-4" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className={feedback === "down" ? "text-red-500" : ""}
                    onClick={() => setFeedback(feedback === "down" ? null : "down")}
                  >
                    <ThumbsDown className="h-4 w-4" />
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent>
              <div className="prose prose-sm dark:prose-invert max-w-none">
                <p className="leading-relaxed whitespace-pre-wrap">{result.answer}</p>
              </div>
            </CardContent>
          </Card>

          {result.citations.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-lg flex items-center gap-2">
                  <BookOpen className="h-4 w-4" />
                  Sources
                </CardTitle>
                <CardDescription>
                  {result.citations.length} source{result.citations.length !== 1 ? "s" : ""} cited
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {result.citations.map((citation, i) => (
                  <CitationBadge key={i} citation={citation} index={i} />
                ))}
              </CardContent>
            </Card>
          )}

          {result.entities.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">Related Entities</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="flex flex-wrap gap-2">
                  {result.entities.map((entity) => (
                    <RelatedEntityCard key={entity.id} entity={entity} />
                  ))}
                </div>
              </CardContent>
            </Card>
          )}
        </>
      )}

      {!result && !loading && !error && (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-12 text-center">
            <BookOpen className="h-12 w-12 text-muted-foreground mb-4" />
            <p className="text-lg font-medium mb-1">Ask a question</p>
            <p className="text-sm text-muted-foreground max-w-md">
              Search across your connected knowledge sources — documents, decisions, architecture
              records, and more
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
