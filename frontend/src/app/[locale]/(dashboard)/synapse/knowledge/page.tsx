"use client";

import { useState, useCallback, useDeferredValue, useMemo } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { PageHeader } from "@/components/synapse/shared/page-header";
import { FilterBar } from "@/components/synapse/shared/filter-bar";
import { ErrorState } from "@/components/synapse/shared/error-state";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CardDescription,
  Badge,
  Input,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Label,
} from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Share2,
  Search,
  LayoutGrid,
  GitFork,
  RefreshCw,
  GitMerge,
  Terminal,
  Play,
  ShieldCheck,
  Split,
} from "lucide-react";
import { GraphVisualization } from "@/components/synapse/knowledge-graph/graph-visualization";
import {
  useEntitiesList,
  useRelationshipsList,
  useMergeEntities,
  useQueryGraph,
} from "@/hooks/synapse";
import { ROUTES } from "@/lib/constants";
import type { EntityRead, RelationshipRead } from "@/lib/api";
import { toast } from "sonner";
import React from "react";

const entityTypeColors: Record<string, string> = {
  person: "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  project: "bg-green-100 text-green-700 dark:bg-green-950 dark:text-green-300",
  technology: "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300",
  decision: "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  document: "bg-slate-100 text-slate-700 dark:bg-slate-950 dark:text-slate-300",
  system: "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  team: "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300",
  tool: "bg-teal-100 text-teal-700 dark:bg-teal-950 dark:text-teal-300",
};

function EntityCard({ entity }: { entity: EntityRead }) {
  const colorClass = entityTypeColors[entity.entity_type] || "bg-secondary text-secondary-foreground";

  return (
    <Link href={`${ROUTES.SYNAPSE_KNOWLEDGE}/${entity.id}`} className="group select-none">
      <Card className="h-full transition-all duration-300 border hover:shadow-md hover:border-brand/30 hover:-translate-y-0.5 bg-card text-card-foreground">
        <CardHeader className="p-4 sm:p-5 pb-2">
          <div className="flex items-start justify-between gap-3">
            <CardTitle className="text-sm font-bold text-foreground leading-snug group-hover:text-brand transition-colors duration-200 truncate max-w-[160px]">
              {entity.name}
            </CardTitle>
            <Badge variant="outline" className={`text-[9px] font-bold tracking-wider px-2 py-0.5 rounded-full uppercase ${colorClass}`}>
              {entity.entity_type}
            </Badge>
          </div>
        </CardHeader>
        <CardContent className="p-4 sm:p-5 pt-0">
          <p className="text-xs text-muted-foreground line-clamp-2 leading-relaxed">
            {entity.description || "No documentation narrative available."}
          </p>
          {entity.source_document_ids && entity.source_document_ids.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1">
              {entity.source_document_ids.slice(0, 2).map((docId: string) => (
                <span
                  key={docId}
                  className="rounded bg-secondary/80 border px-1.5 py-0.5 text-[9px] font-medium text-muted-foreground"
                >
                  Doc: {docId.slice(0, 6)}
                </span>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </Link>
  );
}

export default function KnowledgeGraphPage() {
  const router = useRouter();
  const [view, setView] = useState<"list" | "graph" | "resolution" | "cypher">("list");
  const [searchQuery, setSearchQuery] = useState("");
  const deferredSearch = useDeferredValue(searchQuery);
  const [typeFilter, setTypeFilter] = useState("all");

  // Cypher query sandbox state
  const [cypherQuery, setCypherQuery] = useState("");
  const [cypherDepth, setCypherDepth] = useState(2);

  // Dismissed resolution candidates
  const [dismissedPairs, setDismissedPairs] = useState<Set<string>>(new Set());

  // Queries
  const {
    data: entities,
    isLoading: isEntitiesLoading,
    isError: isEntitiesError,
    error: entitiesError,
    refetch: refetchEntities,
  } = useEntitiesList();

  const {
    data: relationships,
    isLoading: isRelsLoading,
    refetch: refetchRels,
  } = useRelationshipsList();

  // Mutations
  const mergeMutation = useMergeEntities();
  const queryGraphMutation = useQueryGraph();

  const handleRefresh = () => {
    refetchEntities();
    refetchRels();
  };

  const handleEntityClick = useCallback(
    (entityId: string) => {
      router.push(`${ROUTES.SYNAPSE_KNOWLEDGE}/${entityId}`);
    },
    [router]
  );

  const entityList = useMemo(() => entities || [], [entities]);
  const relList = relationships || [];

  // 1. Calculate resolution candidates from loaded entities
  const resolutionCandidates = useMemo(() => {
    const list: Array<{ entityA: EntityRead; entityB: EntityRead; key: string }> = [];
    const lowercaseNames = entityList.map((e) => ({ e, name: e.name.toLowerCase() }));

    for (let i = 0; i < lowercaseNames.length; i++) {
      for (let j = i + 1; j < lowercaseNames.length; j++) {
        const a = lowercaseNames[i];
        const b = lowercaseNames[j];
        if (!a || !b) continue;
        const key = `${a.e.id}-${b.e.id}`;
        if (dismissedPairs.has(key)) continue;

        // Similarity match heuristic
        const startsWithSamePrefix =
          a.name.slice(0, 4) === b.name.slice(0, 4) &&
          Math.abs(a.name.length - b.name.length) < 4;
        const containsSubstring =
          (a.name.includes(b.name) && a.name.length - b.name.length < 5) ||
          (b.name.includes(a.name) && b.name.length - a.name.length < 5);

        if (startsWithSamePrefix || containsSubstring) {
          list.push({ entityA: a.e, entityB: b.e, key });
        }
      }
    }
    return list;
  }, [entityList, dismissedPairs]);

  // Keep track of current resolution candidate index
  const [currentResolutionIdx] = useState(0);
  const activeCandidate = resolutionCandidates[currentResolutionIdx] || null;

  const handleDismissResolution = () => {
    if (!activeCandidate) return;
    setDismissedPairs((prev) => {
      const next = new Set(prev);
      next.add(activeCandidate.key);
      return next;
    });
    toast.info("Resolution candidate skipped");
  };

  const handleMergeResolution = () => {
    if (!activeCandidate) return;
    mergeMutation.mutate(
      {
        canonicalId: activeCandidate.entityA.id,
        aliasIds: [activeCandidate.entityB.id],
      },
      {
        onSuccess: () => {
          setDismissedPairs((prev) => {
            const next = new Set(prev);
            next.add(activeCandidate.key);
            return next;
          });
          handleRefresh();
        },
      }
    );
  };

  // 2. Format Cypher graph traverse results
  const cypherGraphData = useMemo(() => {
    const results = queryGraphMutation.data?.results || [];
    const flatEntities: EntityRead[] = [];
    const flatRels: RelationshipRead[] = [];

    const seenNodeIds = new Set<string>();
    const seenRelIds = new Set<string>();

    results.forEach((entry: any) => {
      const node = entry.entity;
      if (node && !seenNodeIds.has(node.id)) {
        seenNodeIds.add(node.id);
        flatEntities.push({
          id: node.id,
          name: node.name,
          entity_type: node.entity_type,
          description: node.description,
          organization_id: "",
          normalized_name: node.name.toLowerCase(),
          source_document_ids: [],
          created_at: "",
          updated_at: "",
        } as any);
      }

      const neighbors = entry.neighbors || [];
      neighbors.forEach((neighbor: any) => {
        if (!seenNodeIds.has(neighbor.id)) {
          seenNodeIds.add(neighbor.id);
          flatEntities.push({
            id: neighbor.id,
            name: neighbor.name,
            entity_type: neighbor.entity_type,
            description: "",
            organization_id: "",
            normalized_name: neighbor.name.toLowerCase(),
            source_document_ids: [],
            created_at: "",
            updated_at: "",
          } as any);
        }

        const edgeId = `${node.id}-${neighbor.id}`;
        if (!seenRelIds.has(edgeId)) {
          seenRelIds.add(edgeId);
          flatRels.push({
            id: edgeId,
            source_entity_id: node.id,
            target_entity_id: neighbor.id,
            relationship_type: neighbor.relationship_type || "connected_to",
            description: "",
            organization_id: "",
            created_at: "",
            updated_at: "",
          } as any);
        }
      });
    });

    return { entities: flatEntities, relationships: flatRels };
  }, [queryGraphMutation.data]);

  const handleCypherSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!cypherQuery.trim()) return;
    queryGraphMutation.mutate({
      query: cypherQuery.trim(),
      maxDepth: cypherDepth,
    });
  };

  // Filter elements
  const filteredEntities = entityList.filter((e) => {
    if (deferredSearch) {
      const q = deferredSearch.toLowerCase();
      if (!e.name.toLowerCase().includes(q) && !e.description?.toLowerCase().includes(q)) {
        return false;
      }
    }
    if (typeFilter !== "all" && e.entity_type !== typeFilter) return false;
    return true;
  });

  // Calculate entity counts per type
  const entityTypes = [...new Set(entityList.map((e) => e.entity_type))];
  const typeCounts = entityTypes.reduce((acc, type) => {
    acc[type] = entityList.filter((e) => e.entity_type === type).length;
    return acc;
  }, {} as Record<string, number>);

  const tabs = [
    { id: "all", label: "All Entities", count: entityList.length },
    ...entityTypes.map((type) => ({
      id: type,
      label: type.charAt(0).toUpperCase() + type.slice(1),
      count: typeCounts[type],
    })),
  ];

  const isLoading = isEntitiesLoading || isRelsLoading;

  return (
    <div className="space-y-6 pb-8 select-none">
      <PageHeader
        title="Knowledge Inventory"
        subtitle="Browse workspace entities and trace structural linkages across your organization."
        action={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={handleRefresh} className="h-8.5 gap-1.5">
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Sync Graph</span>
            </Button>
          </div>
        }
      />

      <Tabs value={view} onValueChange={(v) => setView(v as any)} className="w-full">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b pb-3">
          {view === "list" ? (
            <div className="relative w-full max-w-sm">
              <Search className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search entities by name/description..."
                className="pl-10 h-9.5 border-zinc-200 dark:border-zinc-800"
              />
            </div>
          ) : view === "graph" ? (
            <div className="text-xs text-muted-foreground font-semibold">
              Interactive 2D graph traversal network
            </div>
          ) : view === "resolution" ? (
            <div className="text-xs text-muted-foreground font-semibold flex items-center gap-1.5">
              <GitMerge className="h-4 w-4 text-brand animate-pulse" />
              AI-driven duplicate consolidation triage
            </div>
          ) : (
            <div className="text-xs text-muted-foreground font-semibold flex items-center gap-1.5">
              <Terminal className="h-4 w-4 text-brand" />
              Raw graph query analyzer
            </div>
          )}

          <TabsList className="h-9">
            <TabsTrigger value="list" className="gap-1.5 h-8">
              <LayoutGrid className="h-4 w-4" />
              <span>List View</span>
            </TabsTrigger>
            <TabsTrigger value="graph" className="gap-1.5 h-8">
              <GitFork className="h-4 w-4" />
              <span>Graph Network</span>
            </TabsTrigger>
            <TabsTrigger value="resolution" className="gap-1.5 h-8">
              <GitMerge className="h-4 w-4" />
              <span>Entity Resolution</span>
            </TabsTrigger>
            <TabsTrigger value="cypher" className="gap-1.5 h-8">
              <Terminal className="h-4 w-4" />
              <span>Graph Studio</span>
            </TabsTrigger>
          </TabsList>
        </div>

        {/* List Content */}
        <TabsContent value="list" className="space-y-6 mt-4">
          <FilterBar tabs={tabs} activeTabId={typeFilter} onTabChange={setTypeFilter} />

          {isEntitiesError ? (
            <ErrorState
              title="Graph Synchronization Failed"
              message={entitiesError?.message || "Verify your API services."}
              onRetry={handleRefresh}
            />
          ) : isLoading ? (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {Array.from({ length: 6 }).map((_, i) => (
                <Card key={i} className="h-[120px] p-5 flex flex-col justify-between">
                  <div className="flex items-center justify-between">
                    <Skeleton className="h-4 w-24" />
                    <Skeleton className="h-4 w-12" />
                  </div>
                  <Skeleton className="h-3 w-full" />
                </Card>
              ))}
            </div>
          ) : filteredEntities.length === 0 ? (
            <div className="flex flex-col items-center justify-center p-12 border border-dashed rounded-lg bg-card/20 text-center animate-fade-in-up">
              <Share2 className="h-10 w-10 text-muted-foreground mb-3" />
              <h3 className="text-sm font-semibold text-foreground mb-1">No entities found</h3>
              <p className="text-xs text-muted-foreground max-w-xs">
                {searchQuery
                  ? "Try adjusting your filters or search keywords."
                  : "Sync external sources to populate the graph network."}
              </p>
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 animate-fade-in-up">
              {filteredEntities.map((entity) => (
                <EntityCard key={entity.id} entity={entity} />
              ))}
            </div>
          )}
        </TabsContent>

        {/* Graph Content */}
        <TabsContent value="graph" className="mt-4">
          {isEntitiesError ? (
            <ErrorState
              title="Graph Generation Failed"
              message={entitiesError?.message || "Verify your database connection."}
              onRetry={handleRefresh}
            />
          ) : isLoading ? (
            <Card className="h-[500px] flex items-center justify-center">
              <RefreshCw className="h-6 w-6 text-muted-foreground animate-spin" />
            </Card>
          ) : entityList.length === 0 ? (
            <div className="flex flex-col items-center justify-center p-12 border border-dashed rounded-lg bg-card/20 text-center animate-fade-in-up">
              <Share2 className="h-10 w-10 text-muted-foreground mb-3" />
              <h3 className="text-sm font-semibold text-foreground mb-1">No graph nodes to visualize</h3>
            </div>
          ) : (
            <Card className="overflow-hidden border bg-card animate-fade-in-up">
              <CardContent className="p-0">
                <GraphVisualization
                  entities={entityList}
                  relationships={relList}
                  onEntityClick={handleEntityClick}
                  className="h-[560px]"
                />
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* AI Entity Resolution Content */}
        <TabsContent value="resolution" className="mt-4 max-w-3xl mx-auto space-y-6">
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
            <CardHeader className="p-6">
              <CardTitle className="text-base font-bold flex items-center gap-2">
                <GitMerge className="h-4.5 w-4.5 text-brand" />
                Duplicate Entity Consolidation
              </CardTitle>
              <CardDescription className="text-xs">
                Review and merge duplicate nodes identified by AI or heuristics to maintain graph integrity.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-6 pt-0">
              {resolutionCandidates.length === 0 ? (
                <div className="py-12 border border-dashed rounded-xl text-center space-y-3 bg-secondary/10 flex flex-col items-center">
                  <ShieldCheck className="h-10 w-10 text-emerald-500" />
                  <h4 className="text-sm font-bold text-foreground">Clean Graph Integrity!</h4>
                  <p className="text-xs text-muted-foreground max-w-sm">
                    No duplicate node candidates found. All structural definitions are fully consolidated.
                  </p>
                </div>
              ) : activeCandidate ? (
                <div className="space-y-6">
                  {/* Progress Indicator */}
                  <div className="flex justify-between items-center text-xs font-semibold text-muted-foreground select-none">
                    <span>TRIAGE QUEUE</span>
                    <span>
                      Candidate {currentResolutionIdx + 1} of {resolutionCandidates.length}
                    </span>
                  </div>

                  {/* Side-by-Side Tinder-style Cards */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {/* Canonical Entity (Left) */}
                    <Card className="border border-brand/20 bg-brand/5 shadow-sm p-4 space-y-2">
                      <div className="flex justify-between items-start">
                        <Badge className="text-3xs uppercase tracking-wide bg-brand text-brand-foreground font-bold">
                          A: Canonical Node
                        </Badge>
                        <Badge variant="outline" className="text-[10px] uppercase font-bold">
                          {activeCandidate.entityA.entity_type}
                        </Badge>
                      </div>
                      <h3 className="text-sm font-bold text-foreground">{activeCandidate.entityA.name}</h3>
                      <p className="text-xs text-muted-foreground line-clamp-4">
                        {activeCandidate.entityA.description || "No documentation narrative available."}
                      </p>
                    </Card>

                    {/* Alias Entity (Right) */}
                    <Card className="border border-zinc-200 dark:border-zinc-800 p-4 space-y-2 shadow-sm">
                      <div className="flex justify-between items-start">
                        <Badge variant="outline" className="text-3xs uppercase tracking-wide font-bold">
                          B: Duplicate Alias
                        </Badge>
                        <Badge variant="outline" className="text-[10px] uppercase font-bold">
                          {activeCandidate.entityB.entity_type}
                        </Badge>
                      </div>
                      <h3 className="text-sm font-bold text-foreground">{activeCandidate.entityB.name}</h3>
                      <p className="text-xs text-muted-foreground line-clamp-4">
                        {activeCandidate.entityB.description || "No documentation narrative available."}
                      </p>
                    </Card>
                  </div>

                  {/* Action Controls */}
                  <div className="flex gap-3 justify-center pt-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={handleDismissResolution}
                      className="h-9 font-semibold text-xs border-muted-foreground/20 text-muted-foreground"
                    >
                      <Split className="mr-1.5 h-3.5 w-3.5" />
                      Keep Separate
                    </Button>
                    <Button
                      size="sm"
                      onClick={handleMergeResolution}
                      disabled={mergeMutation.isPending}
                      className="h-9 font-bold text-xs bg-brand text-brand-foreground"
                    >
                      {mergeMutation.isPending ? (
                        <>
                          <RefreshCw className="mr-1.5 h-3.5 w-3.5 animate-spin" />
                          Merging...
                        </>
                      ) : (
                        <>
                          <GitMerge className="mr-1.5 h-3.5 w-3.5" />
                          Merge Node B &rarr; A
                        </>
                      )}
                    </Button>
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>
        </TabsContent>

        {/* Cypher Graph Query Studio Content */}
        <TabsContent value="cypher" className="mt-4 space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* Query Form Panel */}
            <div className="lg:col-span-1">
              <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
                <CardHeader className="p-5">
                  <CardTitle className="text-sm font-bold flex items-center gap-2">
                    <Terminal className="h-4 w-4 text-brand" />
                    Query Execution
                  </CardTitle>
                  <CardDescription className="text-xs">
                    Write natural language or graph traversal keywords to query the Neo4j/Cypher engine.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-5 pt-0">
                  <form onSubmit={handleCypherSubmit} className="space-y-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="cy-q" className="text-xs font-bold text-foreground">Graph Traversal Query</Label>
                      <Input
                        id="cy-q"
                        value={cypherQuery}
                        onChange={(e) => setCypherQuery(e.target.value)}
                        placeholder="e.g. Find all connections of Auth System"
                        className="text-xs h-9"
                        required
                      />
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="cy-dep" className="text-xs font-bold text-foreground">Max Depth</Label>
                      <Select value={String(cypherDepth)} onValueChange={(val) => setCypherDepth(Number(val))}>
                        <SelectTrigger id="cy-dep" className="h-9 text-xs">
                          <SelectValue placeholder="Max Depth" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="1" className="text-xs">1 Hop</SelectItem>
                          <SelectItem value="2" className="text-xs">2 Hops</SelectItem>
                          <SelectItem value="3" className="text-xs">3 Hops</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>

                    <Button
                      type="submit"
                      disabled={queryGraphMutation.isPending || !cypherQuery.trim()}
                      className="w-full h-9 font-bold text-xs uppercase tracking-wide gap-1 bg-brand text-brand-foreground"
                    >
                      {queryGraphMutation.isPending ? (
                        <>
                          <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                          Running...
                        </>
                      ) : (
                        <>
                          <Play className="h-3.5 w-3.5" />
                          Run Studio Query
                        </>
                      )}
                    </Button>
                  </form>
                </CardContent>
              </Card>
            </div>

            {/* Results Visualization Panel */}
            <div className="lg:col-span-2">
              <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md h-full min-h-[450px] overflow-hidden bg-card">
                <CardHeader className="p-5 border-b">
                  <CardTitle className="text-sm font-bold">Traversal Visualization</CardTitle>
                  <CardDescription className="text-xs">
                    Traverse output rendered as a interactive node-link relationship diagram.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-0 h-[450px]">
                  {queryGraphMutation.isPending ? (
                    <div className="h-full flex flex-col items-center justify-center gap-2">
                      <RefreshCw className="h-6 w-6 text-brand animate-spin" />
                      <span className="text-xs text-muted-foreground">Synthesizing subgraph view...</span>
                    </div>
                  ) : cypherGraphData.entities.length > 0 ? (
                    <GraphVisualization
                      entities={cypherGraphData.entities}
                      relationships={cypherGraphData.relationships}
                      onEntityClick={handleEntityClick}
                      className="h-full"
                    />
                  ) : (
                    <div className="h-full flex flex-col items-center justify-center p-12 text-center text-xs text-muted-foreground italic">
                      No query results visualized. Run a studio query on the left.
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}
