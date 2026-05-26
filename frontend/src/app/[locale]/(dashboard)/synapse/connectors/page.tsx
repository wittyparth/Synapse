"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Badge,
  Skeleton,
} from "@/components/ui";
import { Button } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { ROUTES } from "@/lib/constants";
import { Cable, Plus, RefreshCw, CheckCircle2, XCircle, Clock } from "lucide-react";
import type { ConnectorRead } from "@/lib/api";

const connectorLabels: Record<string, string> = {
  notion: "Notion",
  confluence: "Confluence",
  slack: "Slack",
  github: "GitHub",
  jira: "Jira",
  google_drive: "Google Drive",
};

const connectorIcons: Record<string, string> = {
  notion: "📝",
  confluence: "📄",
  slack: "💬",
  github: "🐙",
  jira: "🎯",
  google_drive: "📁",
};

function statusBadge(connector: ConnectorRead) {
  if (connector.is_connected) {
    return (
      <Badge variant="outline" className="gap-1 border-green-500/30 text-green-600 bg-green-50 dark:bg-green-950/20 dark:text-green-400">
        <CheckCircle2 className="h-3 w-3" />
        Connected
      </Badge>
    );
  }
  if (connector.last_error) {
    return (
      <Badge variant="outline" className="gap-1 border-red-500/30 text-red-600 bg-red-50 dark:bg-red-950/20 dark:text-red-400">
        <XCircle className="h-3 w-3" />
        Error
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className="gap-1 border-yellow-500/30 text-yellow-600 bg-yellow-50 dark:bg-yellow-950/20 dark:text-yellow-400">
      <Clock className="h-3 w-3" />
      Disconnected
    </Badge>
  );
}

function SyncButton({ connectorId }: { connectorId: string }) {
  const [syncing, setSyncing] = useState(false);

  const handleSync = async () => {
    setSyncing(true);
    try {
      await apiClient.post(`/v1/connectors/${connectorId}/sync`);
    } catch {
      // silently fail
    } finally {
      setSyncing(false);
    }
  };

  return (
    <Button
      variant="outline"
      size="sm"
      onClick={handleSync}
      disabled={syncing}
      className="text-xs"
    >
      <RefreshCw className={`mr-1 h-3 w-3 ${syncing ? "animate-spin" : ""}`} />
      {syncing ? "Syncing..." : "Sync Now"}
    </Button>
  );
}

export default function ConnectorsPage() {
  const [connectors, setConnectors] = useState<ConnectorRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [oauthMessage, setOauthMessage] = useState<string | null>(null);
  const [oauthError, setOauthError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        const result = await apiClient.get<ConnectorRead[]>("/v1/connectors");
        setConnectors(result);
      } catch {
        // noop
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  // Handle OAuth callback: providers redirect back here with ?code=xxx
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const connectorId = sessionStorage.getItem("pending_connector_id");

    if (code && connectorId) {
      sessionStorage.removeItem("pending_connector_id");
      setOauthMessage("Completing authorization...");

      const redirectUri = `${window.location.origin}/synapse/connectors`;

      apiClient
        .post(`/v1/connectors/${connectorId}/auth/callback`, {
          code,
          redirect_uri: redirectUri,
        })
        .then(() => {
          setOauthMessage("Connected successfully!");
          // Reload connector list
          apiClient.get<ConnectorRead[]>("/v1/connectors").then(setConnectors);
          // Clean URL params
          window.history.replaceState({}, "", window.location.pathname);
        })
        .catch((err: unknown) => {
          const msg = err instanceof Error ? err.message : "Authorization failed";
          setOauthError(msg);
          window.history.replaceState({}, "", window.location.pathname);
        });
    }
  }, []);

  // Handle OAuth callback: Notion redirects back here with ?code=xxx
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const connectorId = sessionStorage.getItem("pending_connector_id");

    if (code && connectorId) {
      sessionStorage.removeItem("pending_connector_id");
      setOauthMessage("Completing authorization...");

      const redirectUri = `${window.location.origin}/synapse/connectors`;

      apiClient
        .post(`/v1/connectors/${connectorId}/auth/callback`, {
          code,
          redirect_uri: redirectUri,
        })
        .then(() => {
          setOauthMessage("Connected successfully!");
          // Reload connector list
          apiClient.get<ConnectorRead[]>("/v1/connectors").then(setConnectors);
          // Clean URL params
          window.history.replaceState({}, "", window.location.pathname);
        })
        .catch((err: unknown) => {
          const msg = err instanceof Error ? err.message : "Authorization failed";
          setOauthError(msg);
          window.history.replaceState({}, "", window.location.pathname);
        });
    }
  }, []);

  const connectedCount = connectors.filter((c) => c.is_connected).length;

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold">Connectors</h1>
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <Card key={i}>
              <CardHeader>
                <Skeleton className="h-5 w-32" />
                <Skeleton className="h-4 w-24" />
              </CardHeader>
              <CardContent>
                <Skeleton className="h-4 w-full" />
              </CardContent>
            </Card>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6 pb-8">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold">Connectors</h1>
          <p className="text-sm text-muted-foreground">
            {connectedCount} of {connectors.length} connected
          </p>
        </div>
        <Link href={ROUTES.SYNAPSE_CONNECTORS + "/connect"}>
          <Button>
            <Plus className="mr-2 h-4 w-4" />
            Add Connector
          </Button>
        </Link>
      </div>

      {oauthMessage && (
        <div className="rounded-lg border border-green-500/30 bg-green-50 dark:bg-green-950/20 p-3 text-sm text-green-700 dark:text-green-400">
          {oauthMessage}
        </div>
      )}
      {oauthError && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
          {oauthError}
        </div>
      )}

      {connectors.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center justify-center py-12">
            <Cable className="h-12 w-12 text-muted-foreground mb-4" />
            <p className="text-lg font-medium mb-1">No connectors configured</p>
            <p className="text-sm text-muted-foreground mb-4">
              Connect your tools to ingest knowledge
            </p>
            <Link href={ROUTES.SYNAPSE_CONNECTORS + "/connect"}>
              <Button>
                <Plus className="mr-2 h-4 w-4" />
                Add Connector
              </Button>
            </Link>
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {connectors.map((connector) => (
            <Card key={connector.id} className="flex flex-col">
              <CardHeader>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="text-xl">
                      {connectorIcons[connector.connector_type] || "🔌"}
                    </span>
                    <CardTitle className="text-base">
                      {connectorLabels[connector.connector_type] || connector.display_name || connector.connector_type}
                    </CardTitle>
                  </div>
                  {statusBadge(connector)}
                </div>
                <CardDescription className="text-xs truncate">
                  {connector.display_name || connector.connector_type}
                </CardDescription>
              </CardHeader>
              <CardContent className="flex-1 flex flex-col justify-end gap-2">
                {connector.last_sync_at && (
                  <p className="text-xs text-muted-foreground">
                    Last sync: {new Date(connector.last_sync_at).toLocaleDateString()}
                    {connector.last_sync_status === "failed" && (
                      <span className="text-destructive"> (failed)</span>
                    )}
                  </p>
                )}
                <div className="flex gap-2">
                  {connector.is_connected && <SyncButton connectorId={connector.id} />}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
