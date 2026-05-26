"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Badge,
  Separator,
  Skeleton,
} from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { ArrowLeft, Share2 } from "lucide-react";
import type { EntityWithNeighbors, RelationshipRead } from "@/lib/api";

export default function EntityDetailPage() {
  const params = useParams();
  const entityId = params.entityId as string;

  const [data, setData] = useState<EntityWithNeighbors | null>(null);
  const [relationships, setRelationships] = useState<RelationshipRead[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      try {
        const [entityWithNeighbors, relData] = await Promise.all([
          apiClient.get<EntityWithNeighbors>(`/v1/knowledge/entities/${entityId}`),
          apiClient.get<RelationshipRead[]>(`/v1/knowledge/entities/${entityId}/relationships`),
        ]);
        setData(entityWithNeighbors);
        setRelationships(relData);
      } catch {
        // noop
      } finally {
        setLoading(false);
      }
    };
    load();
  }, [entityId]);

  if (loading) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-6 w-48" />
        <Card>
          <CardHeader>
            <Skeleton className="h-5 w-32" />
          </CardHeader>
          <CardContent className="space-y-3">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-3/4" />
          </CardContent>
        </Card>
      </div>
    );
  }

  if (!data || !data.entity) {
    return (
      <div className="space-y-6 pb-8">
        <Link
          href={ROUTES.SYNAPSE_KNOWLEDGE}
          className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Knowledge Graph
        </Link>
        <Card>
          <CardContent className="py-12 text-center">
            <p className="text-lg font-medium">Entity not found</p>
          </CardContent>
        </Card>
      </div>
    );
  }

  const entity = data.entity;

  const outgoingRelationships = relationships.filter(
    (r) => r.source_entity_id === entityId,
  );
  const incomingRelationships = relationships.filter(
    (r) => r.target_entity_id === entityId,
  );

  return (
    <div className="space-y-6 pb-8 max-w-4xl">
      <Link
        href={ROUTES.SYNAPSE_KNOWLEDGE}
        className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground transition-colors"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to Knowledge Graph
      </Link>

      <Card>
        <CardHeader>
          <div className="flex items-start justify-between">
            <div className="flex items-center gap-3">
              <div className="flex h-12 w-12 items-center justify-center rounded-full bg-secondary text-lg font-bold text-muted-foreground">
                {entity.name.charAt(0)}
              </div>
              <div>
                <CardTitle className="text-xl">{entity.name}</CardTitle>
                <CardDescription className="capitalize">
                  {entity.entity_type}
                </CardDescription>
              </div>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {entity.description && (
            <div>
              <h3 className="text-sm font-medium text-muted-foreground mb-1">Description</h3>
              <p className="text-sm leading-relaxed">{entity.description}</p>
            </div>
          )}

          {entity.source_document_ids.length > 0 && (
            <div>
              <h3 className="text-sm font-medium text-muted-foreground mb-1">Source Documents</h3>
              <div className="flex flex-wrap gap-1">
                {entity.source_document_ids.map((docId: string) => (
                  <Badge key={docId} variant="secondary">
                    {docId.slice(0, 8)}...
                  </Badge>
                ))}
              </div>
            </div>
          )}

          <Separator />

          <div className="grid grid-cols-2 gap-4 text-sm">
            <div>
              <span className="text-muted-foreground">Created</span>
              <p>{new Date(entity.created_at).toLocaleDateString()}</p>
            </div>
            <div>
              <span className="text-muted-foreground">Version</span>
              <p>v{entity.version}</p>
            </div>
          </div>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Outgoing Relationships</CardTitle>
            <CardDescription>
              {outgoingRelationships.length} connection{outgoingRelationships.length !== 1 ? "s" : ""}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {outgoingRelationships.length > 0 ? (
              <div className="space-y-2">
                {outgoingRelationships.map((rel) => (
                  <div key={rel.id} className="flex items-center gap-2 rounded-lg border bg-card p-3 text-sm">
                    <Share2 className="h-4 w-4 shrink-0 text-muted-foreground" />
                    <span className="font-medium text-muted-foreground lowercase">
                      {rel.relationship_type}
                    </span>
                    <span className="text-muted-foreground">&rarr;</span>
                    <span className="font-medium">Target {rel.target_entity_id.slice(0, 8)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-muted-foreground py-4 text-center">
                No outgoing relationships
              </p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Incoming Relationships</CardTitle>
            <CardDescription>
              {incomingRelationships.length} connection{incomingRelationships.length !== 1 ? "s" : ""}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {incomingRelationships.length > 0 ? (
              <div className="space-y-2">
                {incomingRelationships.map((rel) => (
                  <div key={rel.id} className="flex items-center gap-2 rounded-lg border bg-card p-3 text-sm">
                    <span className="font-medium">Source {rel.source_entity_id.slice(0, 8)}</span>
                    <span className="text-muted-foreground">&rarr;</span>
                    <Share2 className="h-4 w-4 shrink-0 text-muted-foreground" />
                    <span className="font-medium text-muted-foreground lowercase">
                      {rel.relationship_type}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-sm text-muted-foreground py-4 text-center">
                No incoming relationships
              </p>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
