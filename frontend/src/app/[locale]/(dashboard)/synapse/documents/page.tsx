"use client";

import { useState, useEffect } from "react";
import { cn } from "@/lib/utils";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Button,
  Badge,
  Input,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import {
  RefreshCw,
  FolderOpen,
  Plus,
  Trash2,
  FileText,
  Upload,
  Layers,
  Database,
  ArrowDownToLine,
  Activity,
  History,
  Search,
} from "lucide-react";
import {
  useRAGDocuments,
  useRAGCollections,
  useDeleteRAGDocument,
  useRetryIngestion,
  useSyncSources,
  useTriggerSourceSync,
  useCreateSyncSource,
  useDeleteSyncSource,
  useSyncLogs,
  useIngestFile,
  useSearchDocuments,
} from "@/hooks/synapse";
import { PageHeader, ErrorState, FileDropZone } from "@/components/synapse/shared";
import { Skeleton } from "@/components/ui/skeleton";
import { getDocumentDownloadUrl } from "@/lib/rag-api";
import { toast } from "sonner";
import React from "react";

export default function DocumentLibraryPage() {
  const [selectedCollection, setSelectedCollection] = useState("default");
  const [isAddingSource, setIsAddingSource] = useState(false);
  const [activeMainTab, setActiveMainTab] = useState<"docs" | "sandbox">("docs");

  // Sync Source Form State
  const [sourceName, setSourceName] = useState("");
  const [sourceConnectorType, setSourceConnectorType] = useState("local_dir");
  const [sourceConfigPath, setSourceConfigPath] = useState("");
  const [sourceSchedule, setSourceSchedule] = useState<number | null>(null);

  // Vector Sandbox Form State
  const [sandboxQuery, setSandboxQuery] = useState("");
  const [sandboxLimit, setSandboxLimit] = useState(5);
  const [sandboxMinScore] = useState(0.0);

  // Ingestion SSE Status List
  const [ingestionStatuses, setIngestionStatuses] = useState<any[]>([]);

  // Queries
  const { data: collectionsData } = useRAGCollections();

  const {
    data: documentsData,
    isLoading: isDocsLoading,
    isError: isDocsError,
    error: docsError,
    refetch: refetchDocs,
  } = useRAGDocuments({ collection_name: selectedCollection });

  const {
    data: syncSourcesData,
    isLoading: isSourcesLoading,
    refetch: refetchSources,
  } = useSyncSources();

  const {
    data: syncLogsData,
    isLoading: isLogsLoading,
    refetch: refetchLogs,
  } = useSyncLogs(selectedCollection);

  // Mutations
  const ingestMutation = useIngestFile();
  const deleteDocMutation = useDeleteRAGDocument();
  const retryIngestionMutation = useRetryIngestion();
  const triggerSyncMutation = useTriggerSourceSync();
  const createSourceMutation = useCreateSyncSource();
  const deleteSourceMutation = useDeleteSyncSource();
  const searchDocsMutation = useSearchDocuments();

  // Normalize data lists
  const collections = Array.isArray(collectionsData) ? collectionsData : [];
  const documentsList = documentsData?.items || [];
  const syncSources = syncSourcesData?.items || [];
  const syncLogs = syncLogsData?.items || [];

  // Connect to SSE for ingestion status stream
  useEffect(() => {
    const eventSource = new EventSource("/api/v1/rag/status/stream");

    eventSource.addEventListener("status", (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data);
        if (data && data.id) {
          setIngestionStatuses((prev) => {
            const index = prev.findIndex((item) => item.id === data.id);
            if (index > -1) {
              const updated = [...prev];
              updated[index] = data;
              return updated;
            }
            return [data, ...prev];
          });

          // Refetch documents if status changes to terminal states
          if (data.status === "done" || data.status === "error") {
            refetchDocs();
            if (data.status === "done") {
              toast.success(`Ingested: ${data.filename}`);
            } else {
              toast.error(`Failed to ingest: ${data.filename}`);
            }
          }
        }
      } catch (err) {
        console.error("Failed to parse SSE event data", err);
      }
    });

    return () => {
      eventSource.close();
    };
  }, [refetchDocs]);

  const handleFilesSelected = (files: File[]) => {
    const file = files[0];
    if (!file) return;
    ingestMutation.mutate(
      { collectionName: selectedCollection, file },
      {
        onSuccess: () => {
          refetchDocs();
        },
      }
    );
  };

  const handleAddSourceSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!sourceName.trim()) return;

    createSourceMutation.mutate(
      {
        name: sourceName.trim(),
        connector_type: sourceConnectorType,
        collection_name: selectedCollection,
        config: { path: sourceConfigPath.trim() },
        sync_mode: "full",
        schedule_minutes: sourceSchedule,
      },
      {
        onSuccess: () => {
          setSourceName("");
          setSourceConfigPath("");
          setSourceSchedule(null);
          setIsAddingSource(false);
          refetchSources();
        },
      }
    );
  };

  const handleDeleteDocument = (docId: string) => {
    if (confirm("Are you sure you want to delete this document from RAG index?")) {
      deleteDocMutation.mutate(docId, {
        onSuccess: () => {
          refetchDocs();
        },
      });
    }
  };

  const handleRetryIngestion = (docId: string) => {
    retryIngestionMutation.mutate(docId, {
      onSuccess: () => {
        refetchDocs();
      },
    });
  };

  const handleTriggerSync = (sourceId: string) => {
    triggerSyncMutation.mutate(sourceId, {
      onSuccess: () => {
        refetchLogs();
      },
    });
  };

  const handleDeleteSource = (sourceId: string) => {
    if (confirm("Are you sure you want to delete this sync source?")) {
      deleteSourceMutation.mutate(sourceId, {
        onSuccess: () => {
          refetchSources();
        },
      });
    }
  };

  const handleSandboxSearch = (e: React.FormEvent) => {
    e.preventDefault();
    if (!sandboxQuery.trim()) return;
    searchDocsMutation.mutate({
      query: sandboxQuery.trim(),
      collection_name: selectedCollection,
      limit: sandboxLimit,
      min_score: sandboxMinScore,
    });
  };

  const docStatusBadge = (status: string) => {
    switch (status) {
      case "done":
        return "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-250";
      case "error":
        return "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border-rose-250";
      case "processing":
        return "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300 border-blue-250 animate-pulse";
      default:
        return "bg-zinc-100 text-zinc-700 dark:bg-zinc-900 text-muted-foreground border-zinc-200";
    }
  };

  return (
    <div className="space-y-6 pb-12 max-w-7xl mx-auto">
      {/* Top Page Header */}
      <PageHeader
        title="Document Library & Ingestion"
        subtitle="Manage and ingest documents to support organization-wide RAG research workflows."
        action={
          <div className="flex items-center gap-2">
            <span className="text-2xs font-bold text-muted-foreground uppercase shrink-0">Collection:</span>
            <Select value={selectedCollection} onValueChange={setSelectedCollection}>
              <SelectTrigger className="w-[140px] h-9 text-xs">
                <SelectValue placeholder="Select collection" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="default" className="text-xs">default</SelectItem>
                {collections
                  .filter((c) => c !== "default")
                  .map((col) => (
                    <SelectItem key={col} value={col} className="text-xs">
                      {col}
                    </SelectItem>
                  ))}
              </SelectContent>
            </Select>
          </div>
        }
      />

      {/* Main Split Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column: Main views */}
        <div className="lg:col-span-2 space-y-6">
          
          {/* Sub navigation Tabs */}
          <div className="flex gap-2 bg-secondary/35 p-1 rounded-xl border border-zinc-200/50 dark:border-zinc-800/50 max-w-xs text-xs font-semibold">
            <button
              onClick={() => setActiveMainTab("docs")}
              className={`flex-1 py-1.5 rounded-lg text-center transition-all ${
                activeMainTab === "docs"
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Document Grid
            </button>
            <button
              onClick={() => setActiveMainTab("sandbox")}
              className={`flex-1 py-1.5 rounded-lg text-center transition-all ${
                activeMainTab === "sandbox"
                  ? "bg-background text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Vector Sandbox
            </button>
          </div>

          {activeMainTab === "docs" ? (
            <>
              {/* File Upload Zone */}
              <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm bg-gradient-to-br from-card to-zinc-50/20 dark:to-zinc-950/10 animate-fade-in-up">
                <CardHeader className="p-5 pb-2">
                  <CardTitle className="text-sm font-bold flex items-center gap-2">
                    <Upload className="h-4 w-4 text-brand" />
                    Ingest New Document
                  </CardTitle>
                  <CardDescription className="text-xs">
                    Upload local documents to the selected RAG collection index.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-5 pt-0">
                  <FileDropZone
                    onFilesSelected={handleFilesSelected}
                    multiple={false}
                    className="border-dashed"
                  />

                  {ingestMutation.isPending && (
                    <div className="mt-3 flex items-center gap-2 text-xs font-semibold text-brand animate-pulse">
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                      <span>Ingesting file and parsing vector embeddings...</span>
                    </div>
                  )}
                </CardContent>
              </Card>

              {/* Document list */}
              <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm animate-fade-in-up">
                <CardHeader className="p-6 pb-2 flex flex-row items-center justify-between">
                  <div>
                    <CardTitle className="text-base font-bold flex items-center gap-2">
                      <FolderOpen className="h-4 w-4 text-brand" />
                      Documents List
                    </CardTitle>
                    <CardDescription className="text-xs">
                      Review indexed documents in collection &ldquo;{selectedCollection}&rdquo;.
                    </CardDescription>
                  </div>

                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => refetchDocs()}
                    className="h-8 w-8 p-0 text-muted-foreground hover:text-foreground"
                    title="Refresh Documents"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                  </Button>
                </CardHeader>
                <CardContent className="p-6">
                  {isDocsLoading ? (
                    <div className="space-y-3">
                      <Skeleton className="h-10 w-full" />
                      <Skeleton className="h-12 w-full" />
                      <Skeleton className="h-12 w-full" />
                    </div>
                  ) : isDocsError ? (
                    <ErrorState
                      title="Failed to load documents"
                      message={docsError?.message || "There was a problem retrieving the documents list."}
                      onRetry={refetchDocs}
                    />
                  ) : documentsList.length === 0 ? (
                    <div className="text-center py-10 text-xs text-muted-foreground italic border rounded-lg border-dashed">
                      No documents in this collection. Drag and drop a file above to begin ingestion.
                    </div>
                  ) : (
                    <div className="divide-y divide-zinc-200/50 dark:divide-zinc-800/50 border rounded-lg bg-background overflow-hidden">
                      {documentsList.map((doc: any) => {
                        const fileSizeKB = doc.filesize ? (doc.filesize / 1024).toFixed(1) : "0.0";
                        return (
                          <div
                            key={doc.id}
                            className="flex flex-col sm:flex-row sm:items-center justify-between p-4 gap-3 hover:bg-zinc-50/50 dark:hover:bg-zinc-950/20 transition-colors"
                          >
                            <div className="flex items-center gap-3 min-w-0">
                              <div className="h-8.5 w-8.5 rounded-lg border bg-zinc-50 dark:bg-zinc-900 flex items-center justify-center shrink-0">
                                <FileText className="h-4.5 w-4.5 text-muted-foreground" />
                              </div>
                              <div className="min-w-0 space-y-0.5">
                                <h4 className="text-xs font-bold text-foreground truncate max-w-[280px]">
                                  {doc.filename}
                                </h4>
                                <p className="text-[10px] text-muted-foreground font-semibold flex items-center gap-1.5">
                                  <span>{fileSizeKB} KB</span>
                                  <span>&bull;</span>
                                  <span className="uppercase">{doc.filetype || "unknown"}</span>
                                  {doc.chunk_count && (
                                    <>
                                      <span>&bull;</span>
                                      <span>{doc.chunk_count} Chunks</span>
                                    </>
                                  )}
                                </p>
                              </div>
                            </div>

                            <div className="flex items-center gap-2 shrink-0 self-end sm:self-auto">
                              <Badge className={`text-4xs font-bold px-2 py-0 border ${docStatusBadge(doc.status)}`}>
                                {doc.status}
                              </Badge>

                              {doc.status === "error" && (
                                <Button
                                  variant="outline"
                                  size="sm"
                                  onClick={() => handleRetryIngestion(doc.id)}
                                  className="h-7 text-3xs font-semibold px-2 border-brand/20 text-brand"
                                >
                                  Retry
                                </Button>
                              )}

                              {doc.status === "done" && (
                                <a
                                  href={getDocumentDownloadUrl(doc.id)}
                                  download
                                  className="inline-flex items-center justify-center h-7 w-7 rounded-md border bg-card text-muted-foreground hover:text-foreground hover:bg-secondary/40 transition-colors"
                                  title="Download Original File"
                                >
                                  <ArrowDownToLine className="h-3.5 w-3.5" />
                                </a>
                              )}

                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => handleDeleteDocument(doc.id)}
                                className="h-7 w-7 p-0 text-rose-500 hover:text-rose-600 hover:bg-rose-500/5 rounded-md"
                                title="Delete Document"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </CardContent>
              </Card>
            </>
          ) : (
            /* Vector Sandbox View */
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm animate-fade-in-up">
              <CardHeader className="p-5">
                <CardTitle className="text-sm font-bold flex items-center gap-2">
                  <Database className="h-4 w-4 text-brand" />
                  Vector Query Sandbox
                </CardTitle>
                <CardDescription className="text-xs">
                  Run raw vector searches on &ldquo;{selectedCollection}&rdquo; to inspect index matching and scores.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-5 pt-0 space-y-4">
                <form onSubmit={handleSandboxSearch} className="flex gap-2 items-end border-b pb-4">
                  <div className="flex-1 space-y-1.5">
                    <Label htmlFor="sand-q" className="text-xs font-bold">Search Query</Label>
                    <Input
                      id="sand-q"
                      value={sandboxQuery}
                      onChange={(e) => setSandboxQuery(e.target.value)}
                      placeholder="Type query to check vector similarity..."
                      className="text-xs h-8.5"
                    />
                  </div>

                  <div className="w-[80px] space-y-1.5 shrink-0">
                    <Label htmlFor="sand-lim" className="text-xs font-bold">Limit</Label>
                    <Input
                      id="sand-lim"
                      type="number"
                      value={sandboxLimit}
                      onChange={(e) => setSandboxLimit(Number(e.target.value))}
                      className="text-xs h-8.5"
                    />
                  </div>

                  <Button
                    type="submit"
                    size="sm"
                    disabled={searchDocsMutation.isPending || !sandboxQuery.trim()}
                    className="h-8.5 px-3 font-semibold text-2xs uppercase tracking-wide gap-1 bg-brand text-brand-foreground"
                  >
                    <Search className="h-3.5 w-3.5" />
                    Query
                  </Button>
                </form>

                {searchDocsMutation.isPending ? (
                  <div className="py-8 text-center flex flex-col items-center gap-2">
                    <RefreshCw className="h-5 w-5 animate-spin text-brand" />
                    <span className="text-xs text-muted-foreground">Running similarity search...</span>
                  </div>
                ) : searchDocsMutation.data?.results ? (
                  <div className="space-y-3">
                    <div className="text-xs font-bold text-muted-foreground uppercase select-none">
                      Search Results ({searchDocsMutation.data.results.length})
                    </div>
                    {searchDocsMutation.data.results.length === 0 ? (
                      <p className="text-xs text-muted-foreground italic py-4 text-center">
                        No matches found above similarity threshold.
                      </p>
                    ) : (
                      <div className="space-y-2 max-h-[400px] overflow-y-auto pr-1">
                        {searchDocsMutation.data.results.map((res: any, idx: number) => (
                          <div
                            key={idx}
                            className="p-3.5 border rounded-xl bg-secondary/10 space-y-2 hover:bg-secondary/20 transition-all text-xs"
                          >
                            <div className="flex justify-between items-center gap-2">
                              <span className="font-bold text-foreground truncate max-w-[250px]">
                                {res.metadata?.title || res.metadata?.filename || "Unknown Source"}
                              </span>
                              <Badge className="text-4xs font-bold px-1.5 py-0">
                                Score: {res.score.toFixed(3)}
                              </Badge>
                            </div>
                            <p className="font-mono text-3xs text-muted-foreground italic leading-relaxed pl-2 border-l border-zinc-300 dark:border-zinc-700">
                              "{res.content}"
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="py-12 text-center text-xs text-muted-foreground italic border border-dashed rounded-xl">
                    Type a query above and hit query to see vector search chunks.
                  </div>
                )}
              </CardContent>
            </Card>
          )}

        </div>

        {/* Right Column: Ingestion Status SSE, Sync Configuration & Logs */}
        <div className="space-y-6">
          {/* Real-time Ingestion Stream (SSE) */}
          {ingestionStatuses.length > 0 && (
            <Card className="border border-brand/20 shadow-sm bg-brand/5 animate-fade-in-up">
              <CardHeader className="p-4 pb-1">
                <CardTitle className="text-xs font-extrabold uppercase tracking-wider text-brand flex items-center gap-1.5">
                  <Activity className="h-3.5 w-3.5 animate-pulse" />
                  Active Ingestions
                </CardTitle>
              </CardHeader>
              <CardContent className="p-4 pt-1 space-y-2">
                {ingestionStatuses.map((item) => (
                  <div key={item.id} className="text-xs p-2.5 bg-background border rounded-xl space-y-1.5 shadow-2xs">
                    <div className="flex justify-between items-center font-bold">
                      <span className="truncate max-w-[150px]">{item.filename}</span>
                      <Badge className={cn("text-[9px] font-bold py-0.5", item.status === "done" ? "bg-emerald-500" : item.status === "error" ? "bg-rose-500" : "bg-blue-500 animate-pulse")}>
                        {item.status}
                      </Badge>
                    </div>
                    {item.status === "processing" && (
                      <div className="h-1 w-full bg-secondary rounded-full overflow-hidden">
                        <div className="h-full bg-brand animate-pulse-progress" style={{ width: "60%" }} />
                      </div>
                    )}
                    {item.error_message && (
                      <p className="text-[10px] text-rose-500 font-semibold mt-0.5">{item.error_message}</p>
                    )}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {/* Sync Sources Section */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
            <CardHeader className="p-5 pb-2 flex flex-row items-center justify-between">
              <div>
                <CardTitle className="text-sm font-bold flex items-center gap-2">
                  <Layers className="h-4 w-4 text-brand" />
                  Sync Connectors
                </CardTitle>
                <CardDescription className="text-xs">
                  Automate imports from directories or integrations.
                </CardDescription>
              </div>

              <Button
                variant="outline"
                size="sm"
                onClick={() => setIsAddingSource(!isAddingSource)}
                className={`h-8 w-8 p-0 border-brand/20 text-brand bg-brand/5 hover:bg-brand/10 transition-transform ${isAddingSource && "rotate-45"}`}
              >
                <Plus className="h-4.5 w-4.5" />
              </Button>
            </CardHeader>
            <CardContent className="p-5 pt-0 space-y-3">
              {isAddingSource && (
                <form onSubmit={handleAddSourceSubmit} className="p-3 border rounded-lg bg-secondary/20 space-y-3 animate-fade-in-up text-xs">
                  <h4 className="text-3xs font-bold uppercase tracking-wider text-muted-foreground select-none">
                    Configure Sync Source
                  </h4>
                  
                  <div className="space-y-1.5">
                    <Label htmlFor="src-name" className="text-xs font-bold">Source Name</Label>
                    <Input
                      id="src-name"
                      placeholder="e.g. Engineering Docs"
                      value={sourceName}
                      onChange={(e) => setSourceName(e.target.value)}
                      className="h-8 text-xs"
                      required
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1.5">
                      <Label htmlFor="src-type" className="text-xs font-bold">Connector</Label>
                      <Select value={sourceConnectorType} onValueChange={setSourceConnectorType}>
                        <SelectTrigger id="src-type" className="h-8 text-xs">
                          <SelectValue placeholder="Select type" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="local_dir" className="text-xs">Local Directory</SelectItem>
                          <SelectItem value="notion" className="text-xs">Notion</SelectItem>
                          <SelectItem value="github" className="text-xs">GitHub</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="src-schedule" className="text-xs font-bold">Schedule (Min)</Label>
                      <Input
                        id="src-schedule"
                        type="number"
                        placeholder="Minutes (optional)"
                        value={sourceSchedule || ""}
                        onChange={(e) => setSourceSchedule(e.target.value ? Number(e.target.value) : null)}
                        className="h-8 text-xs"
                      />
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="src-path" className="text-xs font-bold">Configuration / Directory Path</Label>
                    <Input
                      id="src-path"
                      placeholder="e.g. /Users/shared/docs"
                      value={sourceConfigPath}
                      onChange={(e) => setSourceConfigPath(e.target.value)}
                      className="h-8 text-xs"
                    />
                  </div>

                  <div className="flex gap-2 justify-end pt-1">
                    <Button
                      type="submit"
                      size="sm"
                      className="h-8 px-4 text-xs font-semibold"
                      disabled={createSourceMutation.isPending || !sourceName.trim()}
                    >
                      Save
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setIsAddingSource(false);
                        setSourceName("");
                        setSourceConfigPath("");
                        setSourceSchedule(null);
                      }}
                      className="h-8 px-3 text-xs text-muted-foreground"
                    >
                      Cancel
                    </Button>
                  </div>
                </form>
              )}

              {isSourcesLoading ? (
                <div className="p-4 flex flex-col items-center justify-center gap-2">
                  <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                </div>
              ) : syncSources.length === 0 ? (
                <p className="text-3xs text-muted-foreground py-4 text-center italic border rounded-lg border-dashed">
                  No sync sources configured. Configure automated sync connector using the plus button above.
                </p>
              ) : (
                <div className="divide-y divide-zinc-200/50 dark:divide-zinc-800/50 border rounded-lg bg-background overflow-hidden">
                  {syncSources.map((source: any) => (
                    <div key={source.id} className="p-3 hover:bg-zinc-50/50 dark:hover:bg-zinc-950/20 transition-all text-xs space-y-2">
                      <div className="flex items-center justify-between w-full min-w-0 gap-2">
                        <span className="font-bold text-foreground truncate max-w-[130px]" title={source.name}>
                          {source.name}
                        </span>
                        <div className="flex items-center gap-1 shrink-0">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => handleTriggerSync(source.id)}
                            disabled={triggerSyncMutation.isPending}
                            className="h-7 px-2 text-3xs font-bold gap-1"
                          >
                            <RefreshCw className={`h-3 w-3 ${triggerSyncMutation.isPending && triggerSyncMutation.variables === source.id && "animate-spin"}`} />
                            Sync
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleDeleteSource(source.id)}
                            className="h-7 w-7 p-0 text-rose-500 hover:text-rose-600 hover:bg-rose-500/5"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </div>
                      <div className="flex items-center justify-between text-3xs text-muted-foreground font-semibold">
                        <span className="lowercase bg-secondary/50 border px-1.5 py-0 rounded">
                          {source.connector_type}
                        </span>
                        <span>
                          {source.last_sync_status
                            ? `Status: ${source.last_sync_status}`
                            : "Never synced"}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Sync Logs Section */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
            <CardHeader className="p-5 pb-2">
              <CardTitle className="text-sm font-bold flex items-center gap-2">
                <History className="h-4 w-4 text-brand" />
                Sync Audit History
              </CardTitle>
              <CardDescription className="text-xs">
                History of recent document sync and collection runs.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 pt-0">
              {isLogsLoading ? (
                <div className="p-4 flex flex-col items-center justify-center">
                  <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
                </div>
              ) : syncLogs.length === 0 ? (
                <p className="text-3xs text-muted-foreground py-4 text-center italic border rounded-lg border-dashed">
                  No sync runs logged yet. Trigger sync to execute collection runs.
                </p>
              ) : (
                <div className="divide-y divide-zinc-200/50 dark:divide-zinc-800/50 max-h-[300px] overflow-y-auto">
                  {syncLogs.map((log: any) => (
                    <div key={log.id} className="py-2.5 first:pt-0 last:pb-0 text-3xs space-y-1">
                      <div className="flex justify-between w-full min-w-0 gap-2">
                        <span className="font-bold text-foreground truncate max-w-[140px]" title={log.source}>
                          Source: {log.source}
                        </span>
                        <Badge
                          variant="outline"
                          className={`text-4xs uppercase tracking-wide px-1.5 py-0 border shrink-0 ${
                            log.status === "completed"
                              ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300 border-emerald-250"
                              : log.status === "failed"
                              ? "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border-rose-250"
                              : "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300 border-blue-250 animate-pulse"
                          }`}
                        >
                          {log.status}
                        </Badge>
                      </div>
                      <p className="text-muted-foreground font-medium flex items-center justify-between">
                        <span>
                          Ingested: {log.ingested} &middot; Failed: {log.failed} &middot; Skipped: {log.skipped}
                        </span>
                        <span className="text-3xs font-semibold text-muted-foreground">
                          {log.completed_at ? new Date(log.completed_at).toLocaleDateString() : ""}
                        </span>
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

// Simple Loader component definition
function Loader2({ className }: { className?: string }) {
  return <RefreshCw className={`animate-spin ${className}`} />;
}
