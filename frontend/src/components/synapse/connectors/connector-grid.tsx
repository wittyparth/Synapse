"use client";

import { Card, CardContent, CardDescription, CardHeader, CardTitle, Button } from "@/components/ui";
import { Github, FileText, MessageSquare, Cloud, Layers, ExternalLink } from "lucide-react";
import { cn } from "@/lib/utils";

const availableConnectors = [
  { type: "notion", name: "Notion", description: "Sync workspace pages and databases", icon: FileText, color: "text-orange-500", bg: "bg-orange-500/10" },
  { type: "confluence", name: "Confluence", description: "Sync collaborative spaces and articles", icon: FileText, color: "text-blue-500", bg: "bg-blue-500/10" },
  { type: "slack", name: "Slack", description: "Index public channel discussions and messages", icon: MessageSquare, color: "text-indigo-500", bg: "bg-indigo-500/10" },
  { type: "github", name: "GitHub", description: "Track issues, pull requests, and readme files", icon: Github, color: "text-zinc-950 dark:text-zinc-50", bg: "bg-zinc-500/10" },
  { type: "jira", name: "Jira", description: "Sync tasks, project metadata, and issues", icon: Layers, color: "text-blue-600", bg: "bg-blue-600/10" },
  { type: "google_drive", name: "Google Drive", description: "Ingest docx, pdfs, and sheets from Drive", icon: Cloud, color: "text-emerald-500", bg: "bg-emerald-500/10" },
];

interface ConnectorGridProps {
  onConnect: (type: string) => void;
  connectingType: string | null;
}

export function ConnectorGrid({ onConnect, connectingType }: ConnectorGridProps) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 select-none animate-fade-in-up">
      {availableConnectors.map((connector) => {
        const Icon = connector.icon;
        const isConnecting = connectingType === connector.type;

        return (
          <Card key={connector.type} className="flex flex-col border hover:shadow-sm glow-hover transition-all duration-300">
            <CardHeader className="p-5 pb-3">
              <div className="flex items-start gap-3.5">
                <div className={cn("p-2.5 rounded-lg border bg-background shrink-0", connector.color, connector.bg)}>
                  <Icon className="h-5 w-5" />
                </div>
                <div className="space-y-1">
                  <CardTitle className="text-sm font-bold text-foreground">
                    {connector.name}
                  </CardTitle>
                  <CardDescription className="text-xs leading-normal">
                    {connector.description}
                  </CardDescription>
                </div>
              </div>
            </CardHeader>
            <CardContent className="p-5 pt-0 flex-1 flex flex-col justify-end">
              <Button
                onClick={() => onConnect(connector.type)}
                disabled={connectingType !== null}
                className="w-full h-9 font-semibold text-xs transition-all duration-200"
              >
                {isConnecting ? (
                  "Connecting Account..."
                ) : (
                  <>
                    <ExternalLink className="mr-1.5 h-3.5 w-3.5" />
                    <span>Connect Account</span>
                  </>
                )}
              </Button>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
