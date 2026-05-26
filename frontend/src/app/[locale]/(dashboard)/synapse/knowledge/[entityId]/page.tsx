"use client";

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Badge,
  Separator,
  Input,
  Button,
} from "@/components/ui";
import {
  ArrowLeft,
  Calendar,
  Layers,
  Plus,
  GitBranch,
  X,
  History,
  Network,
} from "lucide-react";
import { ROUTES } from "@/lib/constants";
import {
  useEntity,
  useEntityAliases,
  useEntityVersions,
  useEntityGraph,
  useEntityRelationships,
  useCreateAlias,
  useDeleteAlias,
} from "@/hooks/synapse";
import {
  EntityPill,
  CopyButton,
  ErrorState,
} from "@/components/synapse/shared";
import { GraphVisualization } from "@/components/synapse/knowledge-graph/graph-visualization";
import { Skeleton } from "@/components/ui/skeleton";

const entityTypeColors: Record<string, string> = {
  person: "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300 border-blue-200 dark:border-blue-800",
  project: "bg-green-100 text-green-700 dark:bg-green-950 dark:text-green-300 border-green-200 dark:border-green-800",
  technology: "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300 border-purple-200 dark:border-purple-800",
  decision: "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300 border-amber-200 dark:border-amber-800",
  document: "bg-slate-100 text-slate-700 dark:bg-slate-950 dark:text-slate-300 border-slate-200 dark:border-slate-800",
  system: "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300 border-rose-200 dark:border-rose-800",
  team: "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300 border-purple-200 dark:border-purple-800",
  tool: "bg-teal-100 text-teal-700 dark:bg-teal-950 dark:text-teal-300 border-teal-200 dark:border-teal-800",
};

export default function EntityDetailPage() {
  const params = useParams();
  const router = useRouter();
  const entityId = params.entityId as string;

  const [newAliasName, setNewAliasName] = useState("");
  const [isAddingAlias, setIsAddingAlias] = useState(false);

  // Queries
  const {
    data: entityData,
    isLoading: isEntityLoading,
    isError: isEntityError,
    error: entityError,
    refetch: refetchEntity,
  } = useEntity(entityId);

  const {
    data: aliases,
    isLoading: isAliasesLoading,
  } = useEntityAliases(entityId);

  const {
    data: versions,
    isLoading: isVersionsLoading,
  } = useEntityVersions(entityId);

  const {
    data: graphData,
    isLoading: isGraphLoading,
  } = useEntityGraph(entityId, { depth: 2 });

  const {
    data: relationships,
    isLoading: isRelsLoading,
  } = useEntityRelationships(entityId);

  // Mutations
  const createAliasMutation = useCreateAlias();
  const deleteAliasMutation = useDeleteAlias();

  const handleAddAliasSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newAliasName.trim()) return;

    createAliasMutation.mutate(
      { entityId, name: newAliasName.trim() },
      {
        onSuccess: () => {
          setNewAliasName("");
          setIsAddingAlias(false);
        },
      }
    );
  };

  const handleDeleteAlias = (aliasId: string) => {
    deleteAliasMutation.mutate({ aliasId, entityId });
  };

  if (isEntityLoading) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-6 w-48 bg-muted rounded" />
        <Card className="border border-zinc-200/50 dark:border-zinc-800/50">
          <CardHeader className="flex flex-row items-center gap-4">
            <div className="h-16 w-16 rounded-full bg-muted" />
            <div className="space-y-2 flex-1">
              <div className="h-6 w-64 bg-muted rounded" />
              <div className="h-4 w-32 bg-muted rounded" />
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="h-4 w-full bg-muted rounded" />
            <div className="h-4 w-3/4 bg-muted rounded" />
            <div className="h-4 w-1/2 bg-muted rounded" />
          </CardContent>
        </Card>
      </div>
    );
  }

  if (isEntityError || !entityData || !entityData.entity) {
    return (
      <div className="space-y-6 pb-8">
        <Link
          href={ROUTES.SYNAPSE_KNOWLEDGE}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Knowledge Graph
        </Link>
        <ErrorState
          title="Entity details failed to load"
          message={entityError?.message || "The entity you are looking for may not exist or has been deleted."}
          onRetry={() => { refetchEntity(); }}
        />
      </div>
    );
  }

  const { entity } = entityData;
  const currentUrl = typeof window !== "undefined" ? window.location.href : "";
  const colorClass = entityTypeColors[entity.entity_type] || "bg-secondary text-secondary-foreground";

  // Map graph response to the D3/ReactFlow shape
  const mappedEntities = (graphData?.nodes || []).map((n: any) => ({
    id: n.id,
    name: n.name,
    entity_type: n.entity_type,
  }));

  const mappedRelationships = (graphData?.edges || []).map((e: any, index: number) => ({
    id: e.id || `${e.source}-${e.target}-${index}`,
    source_entity_id: e.source,
    target_entity_id: e.target,
    relationship_type: e.relationship_type || "related_to",
  }));

  return (
    <div className="space-y-6 pb-12 max-w-7xl mx-auto">
      {/* Navigation & Sharing Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <Link
          href={ROUTES.SYNAPSE_KNOWLEDGE}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Knowledge Graph
        </Link>

        <div className="flex items-center gap-2">
          <CopyButton value={currentUrl} showText variant="outline" size="sm" />
        </div>
      </div>

      {/* Main Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left 2 Columns: Details, Aliases, Relationships, Versions */}
        <div className="lg:col-span-2 space-y-6">
          {/* Entity Profile Overview */}
          <Card className="relative overflow-hidden border border-zinc-200/50 dark:border-zinc-800/50 bg-gradient-to-br from-card to-zinc-50/50 dark:to-zinc-950/20 shadow-md">
            <div className="absolute top-0 right-0 h-40 w-40 bg-brand/5 dark:bg-brand/10 rounded-bl-full filter blur-xl pointer-events-none" />
            <CardHeader className="p-6">
              <div className="flex flex-col sm:flex-row items-start gap-4">
                <div className={`flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl border text-2xl font-bold shadow-sm ${colorClass}`}>
                  {entity.name.charAt(0).toUpperCase()}
                </div>
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <CardTitle className="text-2xl font-bold tracking-tight text-foreground">
                      {entity.name}
                    </CardTitle>
                    <Badge variant="outline" className={`text-2xs font-bold tracking-wider uppercase ${colorClass}`}>
                      {entity.entity_type}
                    </Badge>
                  </div>
                  <CardDescription className="text-sm font-medium text-muted-foreground capitalize flex items-center gap-1.5">
                    <Calendar className="h-3.5 w-3.5" />
                    Indexed on {new Date(entity.created_at).toLocaleDateString(undefined, { dateStyle: "medium" })}
                  </CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent className="p-6 pt-0 space-y-5">
              {entity.description && (
                <div className="space-y-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                    Description
                  </h3>
                  <p className="text-sm leading-relaxed text-foreground/90 whitespace-pre-wrap">
                    {entity.description}
                  </p>
                </div>
              )}

              {/* Source Documents */}
              {entity.source_document_ids && entity.source_document_ids.length > 0 && (
                <div className="space-y-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                    Source Evidence Documents
                  </h3>
                  <div className="flex flex-wrap gap-1.5">
                    {entity.source_document_ids.map((docId: string) => (
                      <Badge
                        key={docId}
                        variant="secondary"
                        className="bg-secondary/70 hover:bg-secondary/100 border text-muted-foreground px-2 py-0.5 text-xs font-medium cursor-help"
                        title={`Source Document ID: ${docId}`}
                      >
                        Doc: {docId.slice(0, 8)}...
                      </Badge>
                    ))}
                  </div>
                </div>
              )}

              <Separator className="bg-zinc-200/60 dark:bg-zinc-800/60" />

              <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 text-sm">
                <div>
                  <span className="text-xs font-semibold text-muted-foreground">Confidence Score</span>
                  <p className="font-semibold text-foreground mt-0.5">
                    {(entity.extraction_confidence * 100).toFixed(0)}%
                  </p>
                </div>
                <div>
                  <span className="text-xs font-semibold text-muted-foreground">Version</span>
                  <p className="font-semibold text-foreground mt-0.5">v{entity.version}</p>
                </div>
                <div>
                  <span className="text-xs font-semibold text-muted-foreground">Verification Status</span>
                  <p className="font-semibold text-foreground mt-0.5 flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
                    Verified Live
                  </p>
                </div>
              </div>
            </CardContent>
          </Card>

          {/* Aliases Card */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 flex flex-row items-center justify-between pb-3">
              <div>
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Layers className="h-4 w-4 text-brand" />
                  Entity Aliases
                </CardTitle>
                <CardDescription className="text-xs">
                  Alternate names resolved to this entity.
                </CardDescription>
              </div>

              {!isAddingAlias && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setIsAddingAlias(true)}
                  className="h-8 gap-1 text-xs"
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add Alias
                </Button>
              )}
            </CardHeader>
            <CardContent className="p-6 pt-0 space-y-4">
              {isAddingAlias && (
                <form onSubmit={handleAddAliasSubmit} className="flex gap-2 p-3 bg-zinc-50 dark:bg-zinc-950/40 rounded-lg border border-dashed border-zinc-300 dark:border-zinc-800">
                  <Input
                    placeholder="Enter alias name..."
                    value={newAliasName}
                    onChange={(e) => setNewAliasName(e.target.value)}
                    disabled={createAliasMutation.isPending}
                    className="h-8 text-sm"
                    autoFocus
                  />
                  <div className="flex gap-1 shrink-0">
                    <Button
                      type="submit"
                      size="sm"
                      className="h-8 px-3 text-xs"
                      disabled={createAliasMutation.isPending || !newAliasName.trim()}
                    >
                      Save
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setIsAddingAlias(false);
                        setNewAliasName("");
                      }}
                      className="h-8 px-2 text-muted-foreground"
                    >
                      Cancel
                    </Button>
                  </div>
                </form>
              )}

              {isAliasesLoading ? (
                <div className="flex gap-1">
                  <Skeleton className="h-6 w-16 rounded" />
                  <Skeleton className="h-6 w-24 rounded" />
                </div>
              ) : aliases && aliases.length > 0 ? (
                <div className="flex flex-wrap gap-2">
                  {aliases.map((alias) => (
                    <Badge
                      key={alias.id}
                      variant="outline"
                      className="bg-background border border-zinc-200 dark:border-zinc-800 text-foreground py-0.5 pl-2.5 pr-1.5 gap-1 group/badge transition-colors hover:border-zinc-300"
                    >
                      <span className="text-xs font-medium">{alias.alias_name}</span>
                      <button
                        type="button"
                        onClick={() => handleDeleteAlias(alias.id)}
                        disabled={deleteAliasMutation.isPending}
                        className="text-muted-foreground hover:text-destructive hover:bg-destructive/10 rounded-full p-0.5 transition-colors shrink-0"
                        title="Remove alias"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </Badge>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground py-2 italic text-center">
                  No alias names defined for this entity yet.
                </p>
              )}
            </CardContent>
          </Card>

          {/* Relationships Card */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 pb-3">
              <CardTitle className="text-base font-bold flex items-center gap-2">
                <GitBranch className="h-4 w-4 text-brand" />
                Semantic Relationships
              </CardTitle>
              <CardDescription className="text-xs">
                Connections discovered in documents linking this entity to others.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-6 pt-0">
              {isRelsLoading ? (
                <div className="space-y-2">
                  <Skeleton className="h-10 w-full" />
                  <Skeleton className="h-10 w-full" />
                </div>
              ) : relationships && relationships.length > 0 ? (
                <div className="divide-y divide-zinc-200/50 dark:divide-zinc-800/50 border rounded-lg bg-background overflow-hidden">
                  {relationships.map((rel) => {
                    const isOutgoing = rel.source_entity_id === entityId;
                    return (
                      <div
                        key={rel.id}
                        className="flex flex-col sm:flex-row sm:items-center justify-between p-4 gap-3 hover:bg-zinc-50/50 dark:hover:bg-zinc-950/20 transition-colors"
                      >
                        <div className="flex items-center gap-2.5 flex-wrap min-w-0">
                          {isOutgoing ? (
                            <>
                              <span className="text-xs font-bold text-muted-foreground uppercase bg-zinc-100 dark:bg-zinc-900 border px-1.5 py-0.5 rounded shrink-0">
                                Outgoing
                              </span>
                              <span className="text-xs font-semibold text-foreground/80 shrink-0">This Entity</span>
                            </>
                          ) : (
                            <>
                              <span className="text-xs font-bold text-muted-foreground uppercase bg-zinc-100 dark:bg-zinc-900 border px-1.5 py-0.5 rounded shrink-0">
                                Incoming
                              </span>
                              <EntityPill
                                id={rel.source_entity_id}
                                name={`Source: ${rel.source_entity_id.slice(0, 8)}`}
                                type="component"
                              />
                            </>
                          )}

                          <span className="text-xs font-semibold text-brand px-2 py-0.5 rounded-full border border-brand/20 bg-brand/5 select-none lowercase">
                            {rel.relationship_type}
                          </span>

                          {isOutgoing ? (
                            <EntityPill
                              id={rel.target_entity_id}
                              name={`Target: ${rel.target_entity_id.slice(0, 8)}`}
                              type="component"
                            />
                          ) : (
                            <span className="text-xs font-semibold text-foreground/80 shrink-0">This Entity</span>
                          )}
                        </div>

                        {rel.description && (
                          <p className="text-xs text-muted-foreground italic sm:text-right max-w-sm truncate">
                            &ldquo;{rel.description}&rdquo;
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground py-6 text-center italic">
                  No relationships currently documented.
                </p>
              )}
            </CardContent>
          </Card>

          {/* Versions Timeline */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 pb-3">
              <CardTitle className="text-base font-bold flex items-center gap-2">
                <History className="h-4 w-4 text-brand" />
                Evolution History
              </CardTitle>
              <CardDescription className="text-xs">
                History of updates to this entity via SCD Type 2 tracking.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-6 pt-2">
              {isVersionsLoading ? (
                <div className="space-y-4">
                  <Skeleton className="h-12 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : versions && versions.length > 0 ? (
                <div className="relative border-l border-zinc-200 dark:border-zinc-850 ml-3 pl-6 space-y-6 pt-2">
                  {versions.map((ver, idx) => {
                    const formattedDate = new Date(ver.valid_from).toLocaleDateString(undefined, {
                      dateStyle: "medium",
                    });
                    const isLatest = idx === 0;

                    return (
                      <div key={ver.version} className="relative group">
                        {/* Dot indicator */}
                        <div
                          className={`absolute -left-[31px] top-1.5 flex h-4.5 w-4.5 items-center justify-center rounded-full border-2 bg-background ${
                            isLatest
                              ? "border-emerald-500 ring-4 ring-emerald-500/10"
                              : "border-zinc-300 dark:border-zinc-700"
                          }`}
                        >
                          <div
                            className={`h-1.5 w-1.5 rounded-full ${
                              isLatest ? "bg-emerald-500" : "bg-zinc-400 dark:bg-zinc-650"
                            }`}
                          />
                        </div>

                        {/* Version info */}
                        <div className="space-y-1">
                          <div className="flex flex-col sm:flex-row sm:items-center gap-1.5 justify-between">
                            <h4 className="text-sm font-bold text-foreground flex items-center gap-2">
                              Version {ver.version}
                              {isLatest && (
                                <Badge className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 font-bold hover:bg-emerald-500/10 text-2xs py-0.5 rounded uppercase">
                                  Current
                                </Badge>
                              )}
                            </h4>
                            <span className="text-[11px] font-medium text-muted-foreground whitespace-nowrap bg-secondary px-2 py-0.5 rounded">
                              {formattedDate}
                            </span>
                          </div>

                          {ver.description && (
                            <p className="text-xs text-muted-foreground leading-relaxed">
                              {ver.description}
                            </p>
                          )}

                          {ver.properties && Object.keys(ver.properties).length > 0 && (
                            <div className="mt-2 text-2xs font-mono bg-zinc-50 dark:bg-zinc-950/40 border border-zinc-200/50 dark:border-zinc-800/50 p-2 rounded max-h-24 overflow-y-auto">
                              {JSON.stringify(ver.properties, null, 2)}
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p className="text-xs text-muted-foreground py-6 text-center italic">
                  No version history found.
                </p>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right 1 Column: Graph Visualization */}
        <div className="space-y-6">
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md h-full flex flex-col min-h-[500px]">
            <CardHeader className="p-6 pb-2 shrink-0">
              <CardTitle className="text-base font-bold flex items-center gap-2">
                <Network className="h-4 w-4 text-brand" />
                1-Hop Subgraph
              </CardTitle>
              <CardDescription className="text-xs">
                Direct entities and relations centered on {entity.name}.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-6 pt-0 flex-1 flex flex-col justify-between min-h-0">
              <div className="relative flex-1 border border-zinc-200/60 dark:border-zinc-800/60 rounded-xl bg-zinc-50/50 dark:bg-zinc-950/20 overflow-hidden min-h-[350px]">
                {isGraphLoading ? (
                  <div className="absolute inset-0 flex flex-col items-center justify-center gap-3">
                    <Skeleton className="h-10 w-10 rounded-full" />
                    <span className="text-xs text-muted-foreground">Drawing network...</span>
                  </div>
                ) : mappedEntities.length > 0 ? (
                  <GraphVisualization
                    entities={mappedEntities as any}
                    relationships={mappedRelationships as any}
                    onEntityClick={(clickedId) => {
                      if (clickedId !== entityId) {
                        router.push(`${ROUTES.SYNAPSE_KNOWLEDGE}/${clickedId}`);
                      }
                    }}
                    className="absolute inset-0 w-full h-full"
                  />
                ) : (
                  <div className="absolute inset-0 flex flex-col items-center justify-center text-center p-4">
                    <Network className="h-10 w-10 text-muted-foreground/35 mb-2" />
                    <span className="text-xs font-semibold text-muted-foreground">No neighbors found</span>
                    <span className="text-2xs text-muted-foreground/80 mt-1 max-w-[200px]">
                      This entity does not have any relationships documented to populate the graph view.
                    </span>
                  </div>
                )}
              </div>

              {/* Subgraph helper tip */}
              <div className="mt-4 p-3 bg-brand/5 border border-brand/10 rounded-lg shrink-0">
                <p className="text-2xs leading-relaxed text-muted-foreground/90">
                  <span className="font-semibold text-brand">Interact:</span> Scroll to zoom. Drag to pan nodes. Click on neighboring nodes to explore their respective details page.
                </p>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
