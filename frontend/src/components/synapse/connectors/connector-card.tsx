"use client";

import { Card, CardContent, CardDescription, CardHeader, CardTitle, Button, Separator } from "@/components/ui";
import { StatusDot } from "@/components/synapse/shared/status-dot";
import { RefreshCw, Trash2, Power, History, Github, FileText, MessageSquare, Cloud, Layers } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ConnectorRead } from "@/lib/api";

const CONNECTOR_METADATA: Record<
  string,
  { name: string; icon: React.ComponentType<any>; color: string; bg: string }
> = {
  github: {
    name: "GitHub",
    icon: Github,
    color: "text-zinc-950 dark:text-zinc-50",
    bg: "bg-zinc-500/10",
  },
  notion: {
    name: "Notion",
    icon: FileText,
    color: "text-orange-500",
    bg: "bg-orange-500/10",
  },
  slack: {
    name: "Slack",
    icon: MessageSquare,
    color: "text-indigo-500",
    bg: "bg-indigo-500/10",
  },
  google_drive: {
    name: "Google Drive",
    icon: Cloud,
    color: "text-emerald-500",
    bg: "bg-emerald-500/10",
  },
  google: {
    name: "Google Workspace",
    icon: Cloud,
    color: "text-blue-500",
    bg: "bg-blue-500/10",
  },
  jira: {
    name: "Jira",
    icon: Layers,
    color: "text-blue-600",
    bg: "bg-blue-600/10",
  },
  confluence: {
    name: "Confluence",
    icon: FileText,
    color: "text-blue-500",
    bg: "bg-blue-500/10",
  },
};

function getMetadata(type: string) {
  return CONNECTOR_METADATA[type.toLowerCase()] || {
    name: type,
    icon: Layers,
    color: "text-zinc-500",
    bg: "bg-zinc-500/10",
  };
}

interface ConnectorCardProps {
  connector: ConnectorRead;
  onSync: (id: string) => void;
  onDisconnect: (id: string) => void;
  onDelete: (id: string) => void;
  onShowHistory: (id: string) => void;
  isSyncing: boolean;
}

export function ConnectorCard({
  connector,
  onSync,
  onDisconnect,
  onDelete,
  onShowHistory,
  isSyncing,
}: ConnectorCardProps) {
  const meta = getMetadata(connector.connector_type);
  const Icon = meta.icon;

  const status = connector.is_connected
    ? "success"
    : connector.last_error
    ? "error"
    : "pending";

  return (
    <Card className="flex flex-col hover:shadow-md transition-all duration-300 border bg-card text-card-foreground animate-fade-in-up">
      <CardHeader className="p-5 pb-3">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className={cn("p-2 rounded-lg border bg-background shrink-0", meta.color, meta.bg)}>
              <Icon className="h-5 w-5" />
            </div>
            <div>
              <CardTitle className="text-sm font-bold text-foreground">
                {meta.name}
              </CardTitle>
              <CardDescription className="text-xs text-muted-foreground mt-0.5 max-w-[140px] truncate">
                {connector.display_name || connector.connector_type}
              </CardDescription>
            </div>
          </div>
          <div className="flex items-center gap-1.5 bg-secondary/30 border px-2.5 py-1 rounded-full">
            <StatusDot status={status} pulse={connector.is_connected} />
            <span className="text-[10px] font-bold text-muted-foreground uppercase">
              {connector.is_connected ? "Connected" : connector.last_error ? "Error" : "Setup"}
            </span>
          </div>
        </div>
      </CardHeader>

      <CardContent className="p-5 pt-0 flex-1 flex flex-col justify-between gap-4">
        <Separator />
        
        <div className="space-y-1.5">
          {connector.last_sync_at ? (
            <p className="text-xs text-muted-foreground flex items-center gap-1">
              <span>Last Sync:</span>
              <strong className="text-foreground">
                {new Date(connector.last_sync_at).toLocaleDateString()} {new Date(connector.last_sync_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
              </strong>
            </p>
          ) : (
            <p className="text-xs text-muted-foreground italic">Never synced</p>
          )}

          {connector.last_error && (
            <p className="text-xs text-rose-500 font-medium truncate max-w-full" title={connector.last_error}>
              Error: {connector.last_error}
            </p>
          )}
        </div>

        <div className="flex gap-1.5 mt-2 justify-between">
          <div className="flex gap-1.5">
            {connector.is_connected && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => onSync(connector.id)}
                disabled={isSyncing}
                className="h-8 text-xs font-semibold"
              >
                <RefreshCw className={cn("mr-1.5 h-3.5 w-3.5", isSyncing && "animate-spin")} />
                <span>{isSyncing ? "Syncing..." : "Sync"}</span>
              </Button>
            )}

            <Button
              variant="ghost"
              size="sm"
              onClick={() => onShowHistory(connector.id)}
              className="h-8 text-xs text-muted-foreground hover:text-foreground"
              title="View Run History"
            >
              <History className="h-3.5 w-3.5" />
            </Button>
          </div>

          <div className="flex gap-1">
            {connector.is_connected ? (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onDisconnect(connector.id)}
                className="h-8 text-xs text-amber-500 hover:text-amber-600 hover:bg-amber-500/5 px-2"
                title="Disconnect Account"
              >
                <Power className="h-3.5 w-3.5" />
              </Button>
            ) : (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onDelete(connector.id)}
                className="h-8 text-xs text-rose-500 hover:text-rose-600 hover:bg-rose-500/5 px-2"
                title="Delete Configuration"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
