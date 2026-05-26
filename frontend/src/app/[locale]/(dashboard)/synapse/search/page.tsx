"use client";

import { useState, useRef, useEffect } from "react";
import { cn } from "@/lib/utils";
import { PageHeader } from "@/components/synapse/shared/page-header";
import { EntityPill } from "@/components/synapse/shared/entity-pill";
import { SourceBadge } from "@/components/synapse/shared/source-badge";
import { ConfidenceBar } from "@/components/synapse/shared/confidence-bar";
import { ErrorState } from "@/components/synapse/shared/error-state";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Badge,
  Input,
  Button,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { Skeleton } from "@/components/ui/skeleton";
import { useSearchStream, useSearchModels, useRelatedDocuments } from "@/hooks/synapse";
import {
  Search,
  Send,
  BookOpen,
  ThumbsUp,
  ThumbsDown,
  HelpCircle,
  FileText,
  Sparkles,
} from "lucide-react";
import { toast } from "sonner";
import React from "react";

// Suggestions to jumpstart research
const SUGGESTED_QUERIES = [
  "How does token authentication work?",
  "What databases are currently used?",
  "Who leads the platform infrastructure?",
  "Are there any open schema conflicts?",
];

interface SearchCitation {
  title?: string;
  source_type?: string;
  source_id?: string;
  relevance_score?: number;
  excerpt?: string;
}

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [activeQuery, setActiveQuery] = useState("");
  const [feedback, setFeedback] = useState<"up" | "down" | null>(null);
  const [selectedModel, setSelectedModel] = useState("");
  const [searchMode, setSearchMode] = useState("hybrid");

  const askMutation = useSearchStream();
  const modelsQuery = useSearchModels();
  const inputRef = useRef<HTMLInputElement>(null);

  // Auto-select default model when loaded
  useEffect(() => {
    if (modelsQuery.data?.default && !selectedModel) {
      setSelectedModel(modelsQuery.data.default);
    }
  }, [modelsQuery.data, selectedModel]);

  // URL search query param check
  useEffect(() => {
    if (typeof window !== "undefined") {
      const urlParams = new URLSearchParams(window.location.search);
      const urlQuery = urlParams.get("q");
      if (urlQuery) {
        setQuery(urlQuery);
        // Wait briefly for models to load if needed, but search immediately
        setActiveQuery(urlQuery);
        setFeedback(null);
        askMutation.mutate({ query: urlQuery, mode: searchMode });
      }
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const handleSearch = (searchTerm: string) => {
    const trimmed = searchTerm.trim();
    if (!trimmed || askMutation.isPending) return;

    // Update query params in URL
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.searchParams.set("q", trimmed);
      window.history.replaceState({}, "", url.toString());
    }

    setActiveQuery(trimmed);
    setFeedback(null);
    askMutation.mutate({ query: trimmed, mode: searchMode });
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSearch(query);
    }
  };

  const handleSuggestClick = (q: string) => {
    setQuery(q);
    handleSearch(q);
  };

  const result = askMutation.data;
  const hasResult = !!result && (!!result.answer || askMutation.isSuccess);

  // Fetch related documents based on the first source citation
  const firstCitationId = result?.citations?.[0]?.source_id;
  const { data: relatedDocsData, isLoading: isRelatedLoading } = useRelatedDocuments(
    firstCitationId || "",
    3
  );
  const relatedDocs = (relatedDocsData as any)?.items || [];

  return (
    <div className="space-y-6 pb-8 select-none animate-fade-in-up">
      <PageHeader
        title="Knowledge Workspace"
        subtitle="Ask natural language questions to traverse your organization's entire knowledge graph."
      />

      {/* Query & Settings Bar */}
      <div className="flex flex-col sm:flex-row gap-3 relative z-10 max-w-4xl bg-secondary/25 p-3 rounded-xl border border-zinc-200/50 dark:border-zinc-800/50">
        <div className="relative flex-1">
          <Search className="absolute left-3.5 top-1/2 h-4.5 w-4.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Search documents, entities, decisions... e.g., How does auth work?"
            className="pl-10 h-10 border-zinc-200 dark:border-zinc-800 bg-background"
          />
        </div>

        <div className="flex gap-2">
          {/* Search Mode Select */}
          <Select value={searchMode} onValueChange={setSearchMode}>
            <SelectTrigger className="w-[120px] h-10 text-xs font-semibold bg-background border-zinc-200 dark:border-zinc-800">
              <SelectValue placeholder="Search Mode" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="dense" className="text-xs">Dense Vector</SelectItem>
              <SelectItem value="hybrid" className="text-xs">Hybrid RRF</SelectItem>
              <SelectItem value="multi_hop" className="text-xs">Multi-Hop AI</SelectItem>
            </SelectContent>
          </Select>

          {/* AI Model Select */}
          <Select value={selectedModel} onValueChange={setSelectedModel}>
            <SelectTrigger className="w-[140px] h-10 text-xs font-semibold bg-background border-zinc-200 dark:border-zinc-800">
              <SelectValue placeholder="AI Model" />
            </SelectTrigger>
            <SelectContent>
              {modelsQuery.data?.models ? (
                modelsQuery.data.models.map((model: string) => (
                  <SelectItem key={model} value={model} className="text-xs">
                    {model}
                  </SelectItem>
                ))
              ) : (
                <SelectItem value="default" className="text-xs">Default LLM</SelectItem>
              )}
            </SelectContent>
          </Select>

          <Button
            onClick={() => handleSearch(query)}
            disabled={!query.trim() || askMutation.isPending}
            className="bg-brand text-brand-foreground h-10 px-4 font-bold rounded-lg transition-transform active:scale-95 shrink-0"
          >
            {askMutation.isPending ? (
              <span className="flex items-center gap-1.5">
                <span className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
                <span>Thinking...</span>
              </span>
            ) : (
              <>
                <Send className="mr-1.5 h-3.5 w-3.5" />
                <span>Ask</span>
              </>
            )}
          </Button>
        </div>
      </div>

      {/* Main Workspace Panels */}
      {askMutation.error ? (
        <ErrorState
          title="Search Omission"
          message={askMutation.error.message || "Search failed. Please verify credentials/server connection."}
          onRetry={() => handleSearch(query)}
        />
      ) : askMutation.isPending && !hasResult ? (
        <Card className="max-w-2xl border shadow-sm">
          <CardContent className="space-y-4 p-5">
            <div className="flex items-center gap-2 text-xs font-bold text-muted-foreground animate-pulse">
              <Sparkles className="h-4 w-4 text-brand animate-spin" />
              <span>Retrieving relevant nodes and synthesizing response...</span>
            </div>
            <div className="h-4.5 w-3/4 rounded bg-secondary animate-pulse" />
            <div className="h-4.5 w-full rounded bg-secondary animate-pulse" />
            <div className="h-4.5 w-5/6 rounded bg-secondary animate-pulse" />
            <div className="h-4.5 w-2/3 rounded bg-secondary animate-pulse" />
          </CardContent>
        </Card>
      ) : result && hasResult ? (
        <div className="grid gap-6 grid-cols-1 lg:grid-cols-12">
          {/* Main Answer Panel */}
          <div className="lg:col-span-8 space-y-6">
            <Card className="border bg-card shadow-sm hover:shadow-md transition-shadow">
              <CardHeader className="p-5 pb-3 flex flex-row items-start justify-between gap-4">
                <div>
                  <CardTitle className="text-sm font-bold text-foreground flex items-center gap-1.5">
                    <Sparkles className="h-4 w-4 text-brand" />
                    AI Response Synthesis
                  </CardTitle>
                  <CardDescription className="text-xs text-muted-foreground mt-0.5">
                    Query: "{activeQuery}"
                  </CardDescription>
                </div>
                <div className="flex items-center gap-1 bg-secondary/35 border p-1 rounded-md shrink-0">
                  <Button
                    variant="ghost"
                    size="icon"
                    className={cn(
                      "h-7 w-7 text-muted-foreground hover:text-green-500 rounded-md",
                      feedback === "up" && "text-green-500 hover:bg-green-500/10"
                    )}
                    onClick={() => {
                      setFeedback(feedback === "up" ? null : "up");
                      toast.success("Feedback recorded!");
                    }}
                  >
                    <ThumbsUp className="h-3.5 w-3.5" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className={cn(
                      "h-7 w-7 text-muted-foreground hover:text-rose-500 rounded-md",
                      feedback === "down" && "text-rose-500 hover:bg-rose-500/10"
                    )}
                    onClick={() => {
                      setFeedback(feedback === "down" ? null : "down");
                      toast.success("Feedback recorded!");
                    }}
                  >
                    <ThumbsDown className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </CardHeader>
              <CardContent className="p-5 pt-0 text-sm font-medium leading-relaxed text-foreground">
                <div className="h-px w-full bg-zinc-200 dark:bg-zinc-800 mb-4" />
                <p className="whitespace-pre-wrap leading-normal font-sans">
                  {result.answer || "No response generated from knowledge base."}
                  {askMutation.isPending && (
                    <span className="inline-block h-3 w-1.5 ml-1 bg-brand animate-pulse" />
                  )}
                </p>
              </CardContent>
            </Card>

            {/* Citations List */}
            {result.citations && result.citations.length > 0 && (
              <div className="space-y-3">
                <h3 className="text-xs font-bold text-muted-foreground uppercase tracking-wider flex items-center gap-2">
                  <BookOpen className="h-4 w-4" />
                  <span>Referenced Sources ({result.citations.length})</span>
                </h3>
                <div className="grid gap-3 grid-cols-1 md:grid-cols-2">
                  {result.citations.map((citation: SearchCitation, i: number) => (
                    <div
                      key={i}
                      className="p-4 border rounded-xl bg-card text-card-foreground shadow-sm hover:shadow transition-shadow"
                    >
                      <div className="flex flex-col gap-2 mb-2">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-bold truncate max-w-[180px]">
                            [{i + 1}] {citation.title || "Untitled Document"}
                          </span>
                          <SourceBadge source={citation.source_type || "external"} />
                        </div>
                        {citation.relevance_score !== undefined && (
                          <div className="w-full">
                            <ConfidenceBar value={citation.relevance_score} showText={true} />
                          </div>
                        )}
                      </div>
                      <p className="text-[11px] font-medium leading-relaxed italic text-muted-foreground leading-normal pl-2.5 border-l-2 border-zinc-200 dark:border-zinc-800 truncate-3-lines">
                        "{citation.excerpt}"
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Right Rail: Related Entities & Related Documents */}
          <div className="lg:col-span-4 space-y-6">
            {/* Extracted Entities */}
            <Card className="border bg-card shadow-sm">
              <CardHeader className="p-4 border-b">
                <CardTitle className="text-xs font-extrabold text-muted-foreground uppercase tracking-wider">
                  Extracted Entities
                </CardTitle>
                <CardDescription className="text-[10px]">
                  Nodes extracted from context variables referenced in this query response.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-4 space-y-3">
                {result.entities && result.entities.length > 0 ? (
                  <div className="flex flex-col gap-2">
                    {result.entities.map((entity: any) => (
                      <div
                        key={entity.id}
                        className="flex items-center justify-between p-2 rounded-xl hover:bg-secondary/40 border transition-all duration-200"
                      >
                        <EntityPill id={entity.id} name={entity.name} type={entity.entity_type} />
                        <span className="text-[9px] uppercase font-bold text-muted-foreground bg-secondary px-1.5 py-0.5 rounded">
                          {entity.entity_type}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-muted-foreground italic py-4 text-center">
                    No related graph entities extracted.
                  </p>
                )}
              </CardContent>
            </Card>

            {/* Related Documents (Semantic Similarity) */}
            {firstCitationId && (
              <Card className="border bg-card shadow-sm">
                <CardHeader className="p-4 border-b">
                  <CardTitle className="text-xs font-extrabold text-muted-foreground uppercase tracking-wider flex items-center gap-1.5">
                    <FileText className="h-3.5 w-3.5 text-brand" />
                    Semantically Related
                  </CardTitle>
                  <CardDescription className="text-[10px]">
                    Documents matching vector similarity for citation [1] source.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-4 space-y-3">
                  {isRelatedLoading ? (
                    <div className="space-y-2">
                      <Skeleton className="h-10 w-full rounded-lg" />
                      <Skeleton className="h-10 w-full rounded-lg" />
                    </div>
                  ) : relatedDocs.length > 0 ? (
                    <div className="flex flex-col gap-2.5">
                      {relatedDocs.map((doc: any) => (
                        <div
                          key={doc.id}
                          className="flex flex-col gap-1 p-2.5 rounded-xl border border-zinc-200/50 dark:border-zinc-800/50 bg-secondary/10 hover:bg-secondary/40 transition-colors"
                        >
                          <div className="flex items-center justify-between gap-1.5">
                            <span className="text-xs font-bold truncate flex-1">
                              {doc.title}
                            </span>
                            <Badge variant="outline" className="text-[9px] font-bold py-0">
                              {Math.round(doc.score * 100)}% Match
                            </Badge>
                          </div>
                          {doc.excerpt && (
                            <p className="text-[10px] text-muted-foreground line-clamp-2 italic">
                              "{doc.excerpt}"
                            </p>
                          )}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-xs text-muted-foreground italic py-2 text-center">
                      No related documents found.
                    </p>
                  )}
                </CardContent>
              </Card>
            )}
          </div>
        </div>
      ) : (
        /* Empty State with Suggestions */
        <div className="max-w-2xl space-y-6 animate-fade-in-up">
          <Card className="border border-dashed bg-card/20 text-center p-8 flex flex-col items-center">
            <HelpCircle className="h-10 w-10 text-muted-foreground mb-3" />
            <h3 className="text-sm font-semibold text-foreground mb-1">What would you like to research?</h3>
            <p className="text-xs text-muted-foreground max-w-sm mb-5">
              Ask any natural language question. The agent will fetch context from indexed documentation and relationships.
            </p>
            <div className="flex flex-wrap gap-2 justify-center max-w-md">
              {SUGGESTED_QUERIES.map((q) => (
                <button
                  key={q}
                  onClick={() => handleSuggestClick(q)}
                  className="px-3 py-1.5 text-xs font-semibold rounded-full border bg-card hover:bg-secondary/80 hover:border-brand/40 text-muted-foreground hover:text-foreground transition-all duration-200 animate-fade-in-up"
                >
                  {q}
                </button>
              ))}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
