"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  Input,
  Badge,
  Skeleton,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui";
import { Button } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { Share2, Search, LayoutGrid, GitFork } from "lucide-react";
import { GraphVisualization } from "@/components/synapse/knowledge-graph/graph-visualization";
import type { EntityRead, RelationshipRead } from "@/lib/api";

const entityTypeColors: Record<string, string> = {
  person: "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  project: "bg-green-100 text-green-700 dark:bg-green-950 dark:text-green-300",
  technology: "bg-purple-100 text-purple-700 dark:bg-purple-950 dark:text-purple-300",
  decision: "bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  document: "bg-slate-100 text-slate-700 dark:bg-slate-950 dark:text-slate-300",
  system: "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
};

function EntityCard({ entity }: { entity: EntityRead }) {
  const colorClass = entityTypeColors[entity.entity_type] || "bg-secondary text-secondary-foreground";

  return (
    <Link href={`${ROUTES.SYNAPSE_KNOWLEDGE}/${entity.id}`}>
      <Card className="h-full transition-colors hover:bg-accent/50 cursor-pointer">
        <CardHeader className="pb-2">
          <div className="flex items-start justify-between">
            <CardTitle className="text-sm font-medium">{entity.name}</CardTitle>
            <Badge variant="secondary" className={`text-[10px] ${colorClass}`}>
              {entity.entity_type}
            </Badge>
          </div>
        </CardHeader>
        <CardContent>
          <p className="text-xs text-muted-foreground line-clamp-2">
            {entity.description || "No description available"}
          </p>
          {entity.source_document_ids && entity.source_document_ids.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
                {entity.source_document_ids.slice(0, 3).map((docId: string) => (
                <span
                  key={docId}
                  className="rounded bg-secondary px-1.5 py-0.5 text-[10px] text-muted-foreground"
                >
                  {docId.slice(0, 8)}...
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
  const [entities, setEntities] = useState<EntityRead[]>([]);
  const [relationships, setRelationships] = useState<RelationshipRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState("");
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [view, setView] = useState<"list" | "graph">("list");

  useEffect(() => {
    const load = async () => {
      try {
        const [entityData, relData] = await Promise.all([
          apiClient.get<EntityRead[]>("/v1/knowledge/entities"),
          apiClient.get<RelationshipRead[]>("/v1/knowledge/relationships"),
        ]);
        setEntities(entityData);
        setRelationships(relData);
      } catch {
        // noop
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  const entityTypes = [...new Set(entities.map((e) => e.entity_type))];

  const filtered = entities.filter((e) => {
    if (searchQuery) {
      const q = searchQuery.toLowerCase();
      if (
        !e.name.toLowerCase().includes(q) &&
        !e.description?.toLowerCase().includes(q)
      ) {
        return false;
      }
    }
    if (typeFilter && e.entity_type !== typeFilter) return false;
    return true;
  });

  const handleEntityClick = useCallback(
    (entityId: string) => {
      router.push(`${ROUTES.SYNAPSE_KNOWLEDGE}/${entityId}`);
    },
    [router],
  );

  if (loading) {
    return (
      <div className="space-y-6">
        <h1 className="text-2xl font-bold">Knowledge Graph</h1>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Card key={i}>
              <CardHeader>
                <Skeleton className="h-4 w-32" />
              </CardHeader>
              <CardContent>
                <Skeleton className="h-3 w-full" />
                <Skeleton className="h-3 w-3/4 mt-1" />
              </CardContent>
            </Card>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4 pb-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Knowledge Graph</h1>
          <p className="text-sm text-muted-foreground">
            {entities.length} entities, {relationships.length} relationships
          </p>
        </div>
      </div>

      <Tabs value={view} onValueChange={(v) => setView(v as "list" | "graph")} className="w-full">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {view === "list" && (
              <>
                <div className="relative flex-1 min-w-[200px] max-w-sm">
                  <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search entities..."
                    className="pl-9"
                  />
                </div>
                <div className="flex gap-1">
                  <Button
                    variant={typeFilter === null ? "secondary" : "ghost"}
                    size="sm"
                    onClick={() => setTypeFilter(null)}
                  >
                    All
                  </Button>
                  {entityTypes.map((type) => (
                    <Button
                      key={type}
                      variant={typeFilter === type ? "secondary" : "ghost"}
                      size="sm"
                      onClick={() => setTypeFilter(typeFilter === type ? null : type)}
                      className="capitalize"
                    >
                      {type}
                    </Button>
                  ))}
                </div>
              </>
            )}
          </div>

          <TabsList className="shrink-0">
            <TabsTrigger value="list" className="gap-1.5">
              <LayoutGrid className="h-4 w-4" />
              List
            </TabsTrigger>
            <TabsTrigger value="graph" className="gap-1.5">
              <GitFork className="h-4 w-4" />
              Graph
            </TabsTrigger>
          </TabsList>
        </div>

        <TabsContent value="list" className="mt-4">
          {filtered.length === 0 ? (
            <Card>
              <CardContent className="flex flex-col items-center justify-center py-12">
                <Share2 className="h-12 w-12 text-muted-foreground mb-4" />
                <p className="text-lg font-medium">No entities found</p>
                <p className="text-sm text-muted-foreground">
                  {searchQuery
                    ? "Try a different search term"
                    : "Ingest documents to build your knowledge graph"}
                </p>
              </CardContent>
            </Card>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {filtered.map((entity) => (
                <EntityCard key={entity.id} entity={entity} />
              ))}
            </div>
          )}
        </TabsContent>

        <TabsContent value="graph" className="mt-4">
          {entities.length === 0 ? (
            <Card>
              <CardContent className="flex flex-col items-center justify-center py-12">
                <Share2 className="h-12 w-12 text-muted-foreground mb-4" />
                <p className="text-lg font-medium">No entities to visualize</p>
                <p className="text-sm text-muted-foreground">
                  Ingest documents to build your knowledge graph
                </p>
              </CardContent>
            </Card>
          ) : (
            <Card className="overflow-hidden">
              <CardContent className="p-0">
                <GraphVisualization
                  entities={entities}
                  relationships={relationships}
                  onEntityClick={handleEntityClick}
                  className="h-[600px]"
                />
              </CardContent>
            </Card>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
