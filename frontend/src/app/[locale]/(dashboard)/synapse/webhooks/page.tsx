"use client";

import { useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Button,
  Badge,
  Input,
  Checkbox,
  Label,
} from "@/components/ui";
import {
  RefreshCw,
  Plus,
  Trash2,
  Activity,
  History,
  ShieldAlert,
  Sliders,
  Send,
  Eye,
  EyeOff,
  Lock,
} from "lucide-react";
import {
  useWebhooksList,
  useCreateWebhook,
  useDeleteWebhook,
  useTestWebhook,
  useRegenerateWebhookSecret,
  useWebhookDeliveries,
} from "@/hooks/synapse";
import { PageHeader, ErrorState, CodeBlock, CopyButton } from "@/components/synapse/shared";
import { Skeleton } from "@/components/ui/skeleton";

export default function WebhooksPage() {
  const [selectedWebhookId, setSelectedWebhookId] = useState<string | null>(null);
  const [isAddingWebhook, setIsAddingWebhook] = useState(false);
  const [revealSecrets, setRevealSecrets] = useState<Record<string, boolean>>({});

  // Form State (Create Webhook)
  const [webhookUrl, setWebhookUrl] = useState("");
  const [webhookName, setWebhookName] = useState("");
  const [webhookDesc, setWebhookDesc] = useState("");
  const [subscribedEvents, setSubscribedEvents] = useState<string[]>([
    "conflict.detected",
    "decision.created",
  ]);

  // Queries
  const {
    data: webhooksData,
    isLoading: isWebhooksLoading,
    isError: isWebhooksError,
    error: webhooksError,
    refetch: refetchWebhooks,
  } = useWebhooksList();

  const {
    data: deliveriesData,
    isLoading: isDeliveriesLoading,
    refetch: refetchDeliveries,
  } = useWebhookDeliveries(selectedWebhookId || "");

  // Mutations
  const createWebhookMutation = useCreateWebhook();
  const deleteWebhookMutation = useDeleteWebhook();
  const testWebhookMutation = useTestWebhook();
  const regenerateSecretMutation = useRegenerateWebhookSecret();

  const webhooksList = webhooksData || [];
  const deliveriesList = deliveriesData || [];
  const selectedWebhook = webhooksList.find((w: any) => w.id === selectedWebhookId);

  const toggleEvent = (event: string) => {
    if (subscribedEvents.includes(event)) {
      setSubscribedEvents(subscribedEvents.filter((e) => e !== event));
    } else {
      setSubscribedEvents([...subscribedEvents, event]);
    }
  };

  const handleCreateWebhook = (e: React.FormEvent) => {
    e.preventDefault();
    if (!webhookUrl.trim() || !webhookName.trim()) return;

    createWebhookMutation.mutate(
      {
        name: webhookName.trim(),
        url: webhookUrl.trim(),
        events: subscribedEvents,
        description: webhookDesc.trim() || undefined,
      },
      {
        onSuccess: () => {
          setWebhookUrl("");
          setWebhookName("");
          setWebhookDesc("");
          setSubscribedEvents(["conflict.detected", "decision.created"]);
          setIsAddingWebhook(false);
          refetchWebhooks();
        },
      }
    );
  };

  const handleDeleteWebhook = (id: string) => {
    if (confirm("Are you sure you want to delete this webhook subscription?")) {
      deleteWebhookMutation.mutate(id, {
        onSuccess: () => {
          setSelectedWebhookId(null);
          refetchWebhooks();
        },
      });
    }
  };

  const handleTestWebhook = (id: string) => {
    testWebhookMutation.mutate(id, {
      onSuccess: () => {
        refetchDeliveries();
      },
    });
  };

  const handleRegenerateSecret = (id: string) => {
    if (confirm("WARNING: Regenerating the webhook secret will break current signature verification. Continue?")) {
      regenerateSecretMutation.mutate(id, {
        onSuccess: () => {
          refetchWebhooks();
        },
      });
    }
  };

  const toggleRevealSecret = (id: string) => {
    setRevealSecrets((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const availableEvents = [
    "conflict.detected",
    "decision.created",
    "connector.sync_failed",
    "staleness.detected",
    "document.ingested",
  ];

  return (
    <div className="space-y-6 pb-12 max-w-7xl mx-auto">
      {/* Top Header */}
      <PageHeader
        title="Webhooks Manager"
        subtitle="Configure HTTP callbacks to listen for workspace events like conflict detection and decision creation."
      />

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Column: Webhooks list & Create Webhook Form */}
        <div className="lg:col-span-2 space-y-6">
          {/* Create Webhook Card */}
          {isAddingWebhook ? (
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
              <CardHeader className="p-5 pb-3">
                <CardTitle className="text-sm font-bold flex items-center gap-2">
                  <Sliders className="h-4 w-4 text-brand" />
                  Add Webhook Endpoint
                </CardTitle>
                <CardDescription className="text-xs">
                  Create a subscriber to listen to organizational events.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-5 pt-0">
                <form onSubmit={handleCreateWebhook} className="space-y-4">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="web-name" className="text-xs font-bold">Friendly Name *</Label>
                      <Input
                        id="web-name"
                        placeholder="e.g. Slack Integration Server"
                        value={webhookName}
                        onChange={(e) => setWebhookName(e.target.value)}
                        className="h-8.5 text-xs"
                        required
                      />
                    </div>

                    <div className="space-y-1.5">
                      <Label htmlFor="web-url" className="text-xs font-bold">Endpoint URL *</Label>
                      <Input
                        id="web-url"
                        placeholder="https://yourdomain.com/webhooks/synapse"
                        value={webhookUrl}
                        onChange={(e) => setWebhookUrl(e.target.value)}
                        className="h-8.5 text-xs"
                        required
                      />
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="web-desc" className="text-xs font-bold">Description</Label>
                    <Input
                      id="web-desc"
                      placeholder="Relays ADR notifications to dev team channels"
                      value={webhookDesc}
                      onChange={(e) => setWebhookDesc(e.target.value)}
                      className="h-8.5 text-xs"
                    />
                  </div>

                  <div className="space-y-2">
                    <span className="text-xs font-bold block mb-1.5">Event Subscriptions *</span>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                      {availableEvents.map((evt) => (
                        <div key={evt} className="flex items-center gap-2">
                          <Checkbox
                            id={`evt-${evt}`}
                            checked={subscribedEvents.includes(evt)}
                            onCheckedChange={() => toggleEvent(evt)}
                            className="rounded h-4 w-4"
                          />
                          <Label htmlFor={`evt-${evt}`} className="text-2xs font-semibold select-none cursor-pointer lowercase">
                            {evt.replace(".", " ")}
                          </Label>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="flex gap-2 justify-end pt-2 border-t mt-4">
                    <Button
                      type="submit"
                      size="sm"
                      className="h-8.5 px-4 text-xs font-semibold"
                      disabled={createWebhookMutation.isPending || !webhookUrl.trim() || !webhookName.trim()}
                    >
                      Save Webhook
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setIsAddingWebhook(false);
                        setWebhookUrl("");
                        setWebhookName("");
                        setWebhookDesc("");
                      }}
                      className="h-8.5 px-3 text-xs text-muted-foreground"
                    >
                      Cancel
                    </Button>
                  </div>
                </form>
              </CardContent>
            </Card>
          ) : (
            <div className="flex justify-end">
              <Button
                onClick={() => setIsAddingWebhook(true)}
                className="gap-1.5 h-9 font-semibold text-xs bg-brand text-brand-foreground"
              >
                <Plus className="h-4 w-4" />
                <span>Configure Webhook</span>
              </Button>
            </div>
          )}

          {/* Webhooks list */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 pb-2">
              <CardTitle className="text-base font-bold flex items-center gap-2">
                <Activity className="h-4 w-4 text-brand" />
                Configured Webhooks
              </CardTitle>
              <CardDescription className="text-xs">
                Active HTTP callback endpoints subscribed to workspace events.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-6">
              {isWebhooksLoading ? (
                <div className="space-y-3">
                  <Skeleton className="h-10 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : isWebhooksError ? (
                <ErrorState
                  title="Failed to load webhooks"
                  message={webhooksError?.message || "There was a problem retrieving webhook endpoints."}
                  onRetry={refetchWebhooks}
                />
              ) : webhooksList.length === 0 ? (
                <div className="text-center py-12 text-xs text-muted-foreground italic border rounded-lg border-dashed">
                  No webhook endpoints configured. Click the button above to set one up.
                </div>
              ) : (
                <div className="divide-y divide-zinc-200/50 dark:divide-zinc-800/50 border rounded-lg bg-background overflow-hidden">
                  {webhooksList.map((webhook: any) => {
                    const isActive = selectedWebhookId === webhook.id;
                    return (
                      <div
                        key={webhook.id}
                        onClick={() => setSelectedWebhookId(webhook.id)}
                        className={`p-4 transition-all cursor-pointer flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-l-4 ${
                          isActive
                            ? "bg-zinc-50/50 dark:bg-zinc-950/20 border-l-brand"
                            : "hover:bg-zinc-50/50 dark:hover:bg-zinc-950/10 border-l-transparent"
                        }`}
                      >
                        <div className="space-y-1.5 min-w-0 flex-1">
                          <div className="flex items-center gap-2.5 flex-wrap">
                            <span className="text-xs font-bold text-foreground truncate max-w-[200px]" title={webhook.name}>
                              {webhook.name}
                            </span>
                            <Badge variant="outline" className="bg-emerald-500/10 border border-emerald-500/20 text-emerald-600 dark:text-emerald-400 text-3xs font-extrabold py-0.5 px-1.5 rounded uppercase select-none">
                              Active
                            </Badge>
                          </div>
                          <p className="text-[10px] text-muted-foreground font-mono truncate max-w-sm" title={webhook.url}>
                            {webhook.url}
                          </p>
                          <div className="flex flex-wrap gap-1 mt-1">
                            {webhook.events && webhook.events.map((e: string) => (
                              <Badge key={e} variant="secondary" className="text-4xs lowercase bg-secondary/50 border text-muted-foreground font-semibold px-1 py-0 select-none">
                                {e.replace(".", " ")}
                              </Badge>
                            ))}
                          </div>
                        </div>

                        <div className="flex items-center gap-2 shrink-0" onClick={(e) => e.stopPropagation()}>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => handleTestWebhook(webhook.id)}
                            disabled={testWebhookMutation.isPending}
                            className="h-8 text-2xs font-semibold gap-1"
                          >
                            <Send className="h-3 w-3" />
                            Test
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleDeleteWebhook(webhook.id)}
                            className="h-8 text-rose-500 hover:text-rose-600 hover:bg-rose-500/5 px-2"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Delivery Logs */}
          {selectedWebhookId && (
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm animate-fade-in-up">
              <CardHeader className="p-6 pb-2 flex flex-row items-center justify-between">
                <div>
                  <CardTitle className="text-base font-bold flex items-center gap-2">
                    <History className="h-4 w-4 text-brand" />
                    Delivery History
                  </CardTitle>
                  <CardDescription className="text-xs">
                    HTTP request delivery attempt logs for &ldquo;{selectedWebhook?.name}&rdquo;.
                  </CardDescription>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => refetchDeliveries()}
                  className="h-8 w-8 p-0 text-muted-foreground"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </Button>
              </CardHeader>
              <CardContent className="p-6">
                {isDeliveriesLoading ? (
                  <div className="space-y-2">
                    <Skeleton className="h-8 w-full" />
                    <Skeleton className="h-10 w-full" />
                  </div>
                ) : deliveriesList.length === 0 ? (
                  <p className="text-xs text-muted-foreground py-6 text-center italic border rounded-lg border-dashed">
                    No webhook deliveries executed yet. Trigger a test event using the button above.
                  </p>
                ) : (
                  <div className="space-y-4">
                    {deliveriesList.map((del: any) => {
                      const isSuccess = del.status_code >= 200 && del.status_code < 300;
                      return (
                        <div key={del.id} className="p-4 border rounded-xl bg-zinc-50/50 dark:bg-zinc-950/20 space-y-3 text-xs leading-relaxed">
                          <div className="flex justify-between w-full min-w-0 items-center border-b pb-2">
                            <div className="flex items-center gap-2">
                              <Badge
                                className={
                                  isSuccess
                                    ? "bg-emerald-500/10 border-emerald-500/20 border text-emerald-600 dark:text-emerald-400 py-0.5"
                                    : "bg-rose-500/10 border-rose-500/20 border text-rose-600 dark:text-rose-400 py-0.5"
                                }
                              >
                                {del.status_code || "FAIL"} {isSuccess ? "OK" : "Error"}
                              </Badge>
                              <span className="text-3xs text-muted-foreground font-semibold">
                                ID: {del.id.slice(0, 8)}...
                              </span>
                            </div>
                            <span className="text-3xs text-muted-foreground font-semibold">
                              {del.documented_at ? new Date(del.documented_at).toLocaleTimeString() : ""}
                            </span>
                          </div>

                          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                            {/* Request Payload */}
                            <div className="space-y-1">
                              <span className="text-3xs font-extrabold uppercase tracking-wider text-muted-foreground">Payload Sent</span>
                              <CodeBlock
                                code={del.request_body || "{}"}
                                language="json"
                              />
                            </div>
                            {/* Response Body */}
                            <div className="space-y-1">
                              <span className="text-3xs font-extrabold uppercase tracking-wider text-muted-foreground">Server Response</span>
                              <CodeBlock
                                code={del.response_body || "no response payload"}
                                language="text"
                              />
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </CardContent>
            </Card>
          )}
        </div>

        {/* Right Column: Signing Secret & Security Reference */}
        <div className="space-y-6">
          {selectedWebhookId && selectedWebhook && (
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md animate-fade-in-up">
              <CardHeader className="p-5 pb-3">
                <CardTitle className="text-sm font-bold flex items-center gap-2">
                  <Lock className="h-4 w-4 text-brand" />
                  Signing Secret
                </CardTitle>
                <CardDescription className="text-xs">
                  Verify request signature authenticity using this secret.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-5 pt-0 space-y-4 text-xs">
                <div className="space-y-2">
                  <div className="flex items-center gap-2 p-2 bg-secondary/35 border rounded-lg font-mono text-3xs select-none">
                    <span className="truncate flex-1">
                      {revealSecrets[selectedWebhook.id]
                        ? selectedWebhook.secret || "no_secret_present"
                        : "••••••••••••••••••••••••••••••••••••••••"}
                    </span>
                    <button
                      type="button"
                      onClick={() => toggleRevealSecret(selectedWebhook.id)}
                      className="text-muted-foreground hover:text-foreground shrink-0"
                    >
                      {revealSecrets[selectedWebhook.id] ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                    </button>
                    {selectedWebhook.secret && (
                      <CopyButton value={selectedWebhook.secret} size="icon" className="h-7 w-7" />
                    )}
                  </div>
                </div>

                <div className="flex gap-2 justify-end">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => handleRegenerateSecret(selectedWebhook.id)}
                    className="h-8 text-2xs font-semibold border-rose-500/20 text-rose-600 dark:text-rose-400 hover:bg-rose-500/5"
                  >
                    Regenerate
                  </Button>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Dev Docs Card */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-md">
            <CardHeader className="p-5 pb-3">
              <CardTitle className="text-sm font-bold flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-brand" />
                Webhook Verification
              </CardTitle>
              <CardDescription className="text-xs">
                Developers instruction on webhook signature parsing.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 pt-0 space-y-3.5 text-xs leading-relaxed text-muted-foreground">
              <p>
                Each webhook payload carries a signature header:
                <br />
                <code className="text-3xs font-bold text-foreground bg-secondary/55 p-1 rounded font-mono block mt-1">
                  X-Synapse-Signature
                </code>
              </p>
              <p>
                The signature is computed using a HMAC SHA256 hashing algorithm over the raw payload body using your endpoint's signing secret as the cryptographic key.
              </p>
              <div className="p-3 bg-brand/5 border border-brand/10 rounded-lg">
                <p className="text-2xs text-brand font-semibold leading-tight">
                  Always verify signatures locally before processing request callbacks.
                </p>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
