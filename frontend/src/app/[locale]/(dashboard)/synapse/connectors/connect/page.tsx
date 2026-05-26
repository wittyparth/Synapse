"use client";

import { useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import { Button } from "@/components/ui";
import { ROUTES } from "@/lib/constants";
import { apiClient } from "@/lib/api-client";
import { ArrowLeft, ExternalLink } from "lucide-react";
import Link from "next/link";

const availableConnectors = [
  { type: "notion", name: "Notion", description: "Workspaces, pages, and databases", icon: "📝" },
  { type: "confluence", name: "Confluence", description: "Spaces and pages", icon: "📄" },
  { type: "slack", name: "Slack", description: "Channels and messages", icon: "💬" },
  { type: "github", name: "GitHub", description: "Issues, PRs, and discussions", icon: "🐙" },
  { type: "jira", name: "Jira", description: "Projects and issues", icon: "🎯" },
  { type: "google_drive", name: "Google Drive", description: "Docs, sheets, and files", icon: "📁" },
];

interface ConnectorRead {
  id: string;
  connector_type: string;
  is_connected: boolean;
  display_name: string | null;
  created_at: string;
  updated_at: string;
}

export default function ConnectConnectorPage() {
  const [connecting, setConnecting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleConnect = async (connectorType: string) => {
    setConnecting(connectorType);
    setError(null);
    try {
      // Step 1: Create connector
      const connector = await apiClient.post<ConnectorRead>("/v1/connectors", {
        connector_type: connectorType,
      });

      // Step 2: Get OAuth URL
      const redirectUri = `${window.location.origin}${ROUTES.SYNAPSE_CONNECTORS}`;
      const data = await apiClient.get<{ auth_url: string }>(
        `/v1/connectors/${connector.id}/auth-url`,
        { params: { redirect_uri: redirectUri } },
      );

      // Step 3: Store connector ID so the callback page can use it
      sessionStorage.setItem("pending_connector_id", connector.id);

      // Step 4: Redirect to OAuth provider
      if (data.auth_url) {
        window.location.href = data.auth_url;
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Connection failed");
      setConnecting(null);
    }
  };

  return (
    <div className="space-y-6 pb-8">
      <div className="flex items-center gap-4">
        <Link
          href={ROUTES.SYNAPSE_CONNECTORS}
          className="text-muted-foreground hover:text-foreground transition-colors"
        >
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <div>
          <h1 className="text-2xl font-bold">Add Connector</h1>
          <p className="text-sm text-muted-foreground">
            Choose a source to connect
          </p>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
          {error}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {availableConnectors.map((connector) => (
          <Card key={connector.type} className="flex flex-col">
            <CardHeader>
              <div className="flex items-center gap-2">
                <span className="text-2xl">{connector.icon}</span>
                <div>
                  <CardTitle className="text-base">{connector.name}</CardTitle>
                  <CardDescription>{connector.description}</CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent className="flex-1 flex flex-col justify-end">
              <Button
                onClick={() => handleConnect(connector.type)}
                disabled={connecting === connector.type}
                className="w-full"
              >
                {connecting === connector.type ? (
                  "Connecting..."
                ) : (
                  <>
                    <ExternalLink className="mr-2 h-4 w-4" />
                    Connect
                  </>
                )}
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
