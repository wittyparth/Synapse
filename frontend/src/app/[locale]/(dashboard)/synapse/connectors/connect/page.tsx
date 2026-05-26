"use client";

import { useState } from "react";
import { PageHeader } from "@/components/synapse/shared/page-header";
import { ConnectorGrid } from "@/components/synapse/connectors";
import { ROUTES } from "@/lib/constants";
import { apiClient } from "@/lib/api-client";
import { ArrowLeft, AlertCircle } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";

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
        { params: { redirect_uri: redirectUri } }
      );

      // Step 3: Store connector ID so callback page can complete auth
      sessionStorage.setItem("pending_connector_id", connector.id);

      // Step 4: Redirect to OAuth provider
      if (data.auth_url) {
        window.location.href = data.auth_url;
      }
    } catch (err: any) {
      setError(err.message || "Connection failed. Please try again.");
      setConnecting(null);
    }
  };

  return (
    <div className="space-y-6 pb-8 select-none">
      <div className="flex items-center gap-2">
        <Button variant="ghost" size="icon" asChild className="h-8 w-8 hover:bg-secondary">
          <Link href={ROUTES.SYNAPSE_CONNECTORS}>
            <ArrowLeft className="h-4.5 w-4.5" />
          </Link>
        </Button>
        <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">
          Back to list
        </span>
      </div>

      <PageHeader
        title="Add Connection"
        subtitle="Integrate cloud platforms and files directly into your semantic graph database."
      />

      {error && (
        <div className="flex items-center gap-2.5 rounded-lg border border-rose-500/30 bg-rose-500/5 p-3.5 text-xs font-semibold text-rose-600 dark:text-rose-400 animate-fade-in-up">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Grid of integrations */}
      <ConnectorGrid onConnect={handleConnect} connectingType={connecting} />
    </div>
  );
}
