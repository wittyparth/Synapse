"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { PageHeader } from "@/components/synapse/shared/page-header";
import { ErrorState } from "@/components/synapse/shared/error-state";
import { ConnectorCard, SyncHistoryDrawer, ConnectorHealthSummary } from "@/components/synapse/connectors";
import {
  useConnectorsList,
  useSyncConnector,
  useDisconnectConnector,
  useDeleteConnector,
} from "@/hooks/synapse";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Plus, RefreshCw, Cable, AlertCircle } from "lucide-react";
import { ROUTES } from "@/lib/constants";
import { toast } from "sonner";
import { apiClient } from "@/lib/api-client";
import { useQueryClient } from "@tanstack/react-query";

export default function ConnectorsPage() {
  const queryClient = useQueryClient();
  const { data: connectors, isLoading, isError, error, refetch } = useConnectorsList();
  
  const syncMutation = useSyncConnector();
  const disconnectMutation = useDisconnectConnector();
  const deleteMutation = useDeleteConnector();

  const [historyConnectorId, setHistoryConnectorId] = useState<string | null>(null);
  const [oauthMessage, setOauthMessage] = useState<string | null>(null);
  const [oauthError, setOauthError] = useState<string | null>(null);

  // Handle OAuth callback
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const connectorId = sessionStorage.getItem("pending_connector_id");

    if (code && connectorId) {
      sessionStorage.removeItem("pending_connector_id");
      setOauthMessage("Completing integration authorization...");
      
      const redirectUri = `${window.location.origin}/synapse/connectors`;

      apiClient
        .post(`/v1/connectors/${connectorId}/auth/callback`, {
          code,
          redirect_uri: redirectUri,
        })
        .then(() => {
          setOauthMessage(null);
          toast.success("Connector connected successfully!");
          queryClient.invalidateQueries({ queryKey: ["connectors"] });
          window.history.replaceState({}, "", window.location.pathname);
        })
        .catch((err: any) => {
          setOauthMessage(null);
          const msg = err.message || "Authorization failed";
          setOauthError(msg);
          toast.error(msg);
          window.history.replaceState({}, "", window.location.pathname);
        });
    }
  }, [queryClient]);

  const handleSync = (id: string) => {
    syncMutation.mutate(id, {
      onSuccess: () => {
        refetch();
      },
    });
  };

  const handleDisconnect = (id: string) => {
    disconnectMutation.mutate(id, {
      onSuccess: () => {
        refetch();
      },
    });
  };

  const handleDelete = (id: string) => {
    if (confirm("Are you sure you want to delete this connector configuration?")) {
      deleteMutation.mutate(id, {
        onSuccess: () => {
          refetch();
        },
      });
    }
  };

  const list = connectors || [];

  return (
    <div className="space-y-6 pb-8 select-none">
      <PageHeader
        title="Knowledge Connectors"
        subtitle="Ingest organization knowledge from external tools like GitHub, Slack, Notion, and Jira."
        action={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => refetch()} className="h-8.5 gap-1.5">
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Refresh</span>
            </Button>
            <Button size="sm" asChild className="h-8.5 gap-1.5 bg-brand text-brand-foreground">
              <Link href={ROUTES.SYNAPSE_CONNECTORS + "/connect"}>
                <Plus className="h-4 w-4" />
                <span>Add Connector</span>
              </Link>
            </Button>
          </div>
        }
      />

      {oauthMessage && (
        <div className="flex items-center gap-2 rounded-lg border border-green-500/30 bg-green-50 dark:bg-green-950/20 p-3.5 text-xs font-semibold text-green-700 dark:text-green-400 animate-pulse-dot">
          <span>{oauthMessage}</span>
        </div>
      )}
      {oauthError && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-500/30 bg-rose-500/5 p-3.5 text-xs font-semibold text-rose-600 dark:text-rose-400">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{oauthError}</span>
        </div>
      )}

      {/* Health Overview Banner */}
      {list.length > 0 && <ConnectorHealthSummary connectors={list} />}

      {isError ? (
        <ErrorState
          title="Failed to load connectors"
          message={error?.message || "Verify the FastAPI server is running."}
          onRetry={() => refetch()}
        />
      ) : isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <Card key={i} className="h-[180px] p-5 flex flex-col justify-between">
              <div className="flex items-center gap-3">
                <Skeleton className="h-10 w-10 rounded-lg" />
                <div className="space-y-1.5">
                  <Skeleton className="h-4 w-24" />
                  <Skeleton className="h-3 w-16" />
                </div>
              </div>
              <Skeleton className="h-3.5 w-full" />
              <div className="flex gap-2">
                <Skeleton className="h-7 w-20" />
                <Skeleton className="h-7 w-12" />
              </div>
            </Card>
          ))}
        </div>
      ) : list.length === 0 ? (
        <div className="flex flex-col items-center justify-center p-12 border border-dashed rounded-lg bg-card/20 text-center animate-fade-in-up">
          <Cable className="h-10 w-10 text-muted-foreground mb-3" />
          <h3 className="text-sm font-semibold text-foreground mb-1">No connectors configured</h3>
          <p className="text-xs text-muted-foreground max-w-xs mb-4">
            Connect your tools to start syncing documents to your organization's semantic search index.
          </p>
          <Button size="sm" asChild className="h-9 gap-1.5 bg-brand text-brand-foreground">
            <Link href={ROUTES.SYNAPSE_CONNECTORS + "/connect"}>
              <Plus className="h-4 w-4" />
              <span>Configure Connector</span>
            </Link>
          </Button>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {list.map((connector: any) => (
            <ConnectorCard
              key={connector.id}
              connector={connector}
              onSync={handleSync}
              onDisconnect={handleDisconnect}
              onDelete={handleDelete}
              onShowHistory={(id) => setHistoryConnectorId(id)}
              isSyncing={syncMutation.isPending && syncMutation.variables === connector.id}
            />
          ))}
        </div>
      )}

      {/* Sync history details side drawer */}
      <SyncHistoryDrawer
        connectorId={historyConnectorId}
        isOpen={!!historyConnectorId}
        onClose={() => setHistoryConnectorId(null)}
      />
    </div>
  );
}
