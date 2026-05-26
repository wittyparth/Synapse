"use client";

import { useEffect, useState, useRef } from "react";
import {
  Button,
  Input,
  Textarea,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
  Avatar,
  AvatarFallback,
  Separator,
  Badge,
  ScrollArea,
} from "@/components/ui";
import {
  MessageSquare,
  Trash2,
  Edit2,
  Plus,
  Search,
  ThumbsUp,
  ThumbsDown,
  Share2,
  Calendar,
  User,
  Bot,
  RefreshCw,
  Archive,
  CheckCircle2,
  PlusCircle,
} from "lucide-react";
import { useConversations } from "@/hooks/use-conversations";
import { useConversationShares } from "@/hooks/use-conversation-shares";
import { apiClient } from "@/lib/api-client";
import { toast } from "sonner";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState, CopyButton } from "@/components/synapse/shared";

export default function ConversationsPage() {
  const {
    conversations,
    currentConversationId,
    currentMessages,
    isLoading: isChatLoading,
    error: chatError,
    fetchConversations,
    selectConversation,
    deleteConversation,
    renameConversation,
    archiveConversation,
    startNewChat,
  } = useConversations();

  const {
    shares,
    isLoading: isSharesLoading,
    shareConversation,
    fetchShares,
    revokeShare,
  } = useConversationShares();

  // Search & Navigation States
  const [searchTerm, setSearchTerm] = useState("");
  const [activeTab, setActiveTab] = useState<"active" | "archived">("active");

  // Dialog & Modal States
  const [renameId, setRenameId] = useState<string | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [isRenameOpen, setIsRenameOpen] = useState(false);

  const [shareId, setShareId] = useState<string | null>(null);
  const [isShareOpen, setIsShareOpen] = useState(false);
  const [shareEmail, setShareEmail] = useState("");
  const [sharePermission, setSharePermission] = useState<"view" | "edit">("view");

  // Feedback states
  const [feedbackMsgId, setFeedbackMsgId] = useState<string | null>(null);
  const [feedbackRating, setFeedbackRating] = useState<number | null>(null);
  const [feedbackComment, setFeedbackComment] = useState("");
  const [isFeedbackOpen, setIsFeedbackOpen] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement>(null);

  // Initial Fetch
  useEffect(() => {
    fetchConversations();
  }, [fetchConversations]);

  // Keep shares updated on selection
  useEffect(() => {
    if (currentConversationId) {
      fetchShares(currentConversationId);
    }
  }, [currentConversationId, fetchShares]);

  // Scroll to bottom on messages change
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [currentMessages]);

  const handleOpenRename = (convId: string, currentTitle: string) => {
    setRenameId(convId);
    setRenameTitle(currentTitle);
    setIsRenameOpen(true);
  };

  const handleRenameSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!renameId || !renameTitle.trim()) return;

    await renameConversation(renameId, renameTitle.trim());
    setIsRenameOpen(false);
    setRenameId(null);
  };

  const handleOpenShare = (convId: string) => {
    setShareId(convId);
    fetchShares(convId);
    setShareEmail("");
    setSharePermission("view");
    setIsShareOpen(true);
  };

  const handleCreateShare = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!shareId) return;

    try {
      if (shareEmail.trim()) {
        await shareConversation(shareId, {
          shared_with: shareEmail.trim(),
          permission: sharePermission,
        });
        toast.success(`Conversation shared with ${shareEmail}`);
        setShareEmail("");
      } else {
        await shareConversation(shareId, {
          generate_link: true,
          permission: "view",
        });
        toast.success("Public share link generated");
      }
      fetchShares(shareId);
    } catch (err: any) {
      toast.error(err.message || "Failed to share conversation");
    }
  };

  const handleRevokeShare = async (shareIdVal: string) => {
    if (!shareId) return;
    try {
      await revokeShare(shareId, shareIdVal);
      toast.success("Access revoked successfully");
      fetchShares(shareId);
    } catch (err: any) {
      toast.error(err.message || "Failed to revoke access");
    }
  };

  const handleOpenFeedback = (msgId: string, rating: number) => {
    setFeedbackMsgId(msgId);
    setFeedbackRating(rating);
    setFeedbackComment("");
    setIsFeedbackOpen(true);
  };

  const handleFeedbackSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentConversationId || !feedbackMsgId || feedbackRating === null) return;

    try {
      await apiClient.post(
        `/conversations/${currentConversationId}/messages/${feedbackMsgId}/rate`,
        {
          rating: feedbackRating,
          comment: feedbackComment.trim() || null,
        }
      );
      toast.success("Thank you for your feedback!");
      setIsFeedbackOpen(false);
      setFeedbackMsgId(null);
      setFeedbackRating(null);
      setFeedbackComment("");
      
      // Re-select to update messages with ratings
      selectConversation(currentConversationId);
    } catch (err: any) {
      toast.error(err.message || "Failed to submit feedback");
    }
  };

  const handleNewChat = async () => {
    await startNewChat();
    toast.success("Started a new session");
  };

  // Filter Conversations
  const filteredConversations = conversations.filter((conv) => {
    const matchesSearch = conv.title
      ? conv.title.toLowerCase().includes(searchTerm.toLowerCase())
      : conv.id.toLowerCase().includes(searchTerm.toLowerCase());
    const matchesTab = activeTab === "archived" ? conv.is_archived : !conv.is_archived;
    return matchesSearch && matchesTab;
  });

  const selectedConv = conversations.find((c) => c.id === currentConversationId);

  return (
    <div className="flex flex-col h-[calc(100vh-100px)] max-w-7xl mx-auto border border-zinc-200/50 dark:border-zinc-800/50 rounded-2xl overflow-hidden bg-background shadow-md">
      <div className="grid grid-cols-1 md:grid-cols-3 h-full divide-x divide-zinc-200/50 dark:divide-zinc-800/50">
        
        {/* Left Side: Sidebar of Sessions */}
        <div className="md:col-span-1 flex flex-col h-full bg-zinc-50/40 dark:bg-zinc-950/20">
          <div className="p-4 border-b border-zinc-200/50 dark:border-zinc-800/50 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-bold text-foreground flex items-center gap-1.5">
                <MessageSquare className="h-4 w-4 text-brand" />
                Chat History
              </span>
              <Button
                variant="outline"
                size="sm"
                onClick={handleNewChat}
                className="h-8 gap-1 font-semibold text-2xs uppercase tracking-wide border-brand/20 text-brand bg-brand/5 hover:bg-brand/10"
              >
                <Plus className="h-3.5 w-3.5" />
                New Chat
              </Button>
            </div>

            {/* Tabs for Active/Archived */}
            <div className="grid grid-cols-2 p-0.5 bg-secondary/50 rounded-lg border text-center text-xs">
              <button
                onClick={() => setActiveTab("active")}
                className={`py-1.5 rounded-md font-semibold transition-all ${
                  activeTab === "active"
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                Active
              </button>
              <button
                onClick={() => setActiveTab("archived")}
                className={`py-1.5 rounded-md font-semibold transition-all ${
                  activeTab === "archived"
                    ? "bg-background text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                Archived
              </button>
            </div>

            {/* Search Input */}
            <div className="relative">
              <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input
                placeholder="Search sessions..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="pl-9 h-9 text-xs"
              />
            </div>
          </div>

          {/* Conversations Scroll Area */}
          <ScrollArea className="flex-1">
            <div className="p-2.5 space-y-1">
              {filteredConversations.length === 0 ? (
                <div className="text-center py-12 text-xs text-muted-foreground italic">
                  No conversations found
                </div>
              ) : (
                filteredConversations.map((conv) => {
                  const isActive = conv.id === currentConversationId;
                  const dateString = conv.created_at
                    ? new Date(conv.created_at).toLocaleDateString(undefined, {
                        dateStyle: "short",
                      })
                    : "";
                  return (
                    <div
                      key={conv.id}
                      onClick={() => selectConversation(conv.id)}
                      className={`flex flex-col gap-1 p-3 rounded-xl border cursor-pointer transition-all duration-200 group ${
                        isActive
                          ? "border-brand/40 bg-brand/5 dark:bg-brand/10 shadow-sm"
                          : "border-transparent hover:bg-zinc-100/50 dark:hover:bg-zinc-900/50"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span
                          className={`text-xs font-semibold truncate flex-1 leading-snug ${
                            isActive ? "text-foreground font-bold" : "text-foreground/80"
                          }`}
                        >
                          {conv.title || `Chat session ${conv.id.slice(0, 6)}`}
                        </span>
                        <span className="text-[10px] text-muted-foreground font-medium shrink-0">
                          {dateString}
                        </span>
                      </div>

                      {/* Conversation Controls */}
                      <div className="flex items-center gap-1.5 justify-end opacity-0 group-hover:opacity-100 transition-opacity mt-1.5 shrink-0 select-none">
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleOpenRename(conv.id, conv.title || "");
                          }}
                          className="p-1 hover:bg-secondary rounded text-muted-foreground hover:text-foreground"
                          title="Rename"
                        >
                          <Edit2 className="h-3 w-3" />
                        </button>
                        
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            handleOpenShare(conv.id);
                          }}
                          className="p-1 hover:bg-secondary rounded text-muted-foreground hover:text-foreground"
                          title="Share Options"
                        >
                          <Share2 className="h-3 w-3" />
                        </button>

                        {!conv.is_archived && (
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              archiveConversation(conv.id);
                            }}
                            className="p-1 hover:bg-secondary rounded text-muted-foreground hover:text-foreground"
                            title="Archive"
                          >
                            <Archive className="h-3 w-3" />
                          </button>
                        )}

                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            if (confirm("Delete this conversation permanent?")) {
                              deleteConversation(conv.id);
                            }
                          }}
                          className="p-1 hover:bg-rose-500/10 rounded text-muted-foreground hover:text-rose-500"
                          title="Delete Permanent"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </ScrollArea>
        </div>

        {/* Right Side: Message Viewer */}
        <div className="md:col-span-2 flex flex-col h-full bg-background relative">
          
          {/* Header of session */}
          <div className="p-4 border-b border-zinc-200/50 dark:border-zinc-800/50 flex items-center justify-between gap-4">
            <div className="space-y-0.5 truncate flex-1">
              <h3 className="text-sm font-bold text-foreground truncate">
                {selectedConv?.title || (currentConversationId ? `Session ${currentConversationId.slice(0, 8)}` : "Select a session")}
              </h3>
              {selectedConv?.created_at && (
                <p className="text-[10px] text-muted-foreground flex items-center gap-1 font-medium">
                  <Calendar className="h-3 w-3" />
                  Started on {new Date(selectedConv.created_at).toLocaleString()}
                </p>
              )}
            </div>

            {selectedConv && (
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleOpenShare(selectedConv.id)}
                  className="h-8 gap-1.5 text-xs font-semibold"
                >
                  <Share2 className="h-3.5 w-3.5" />
                  Share
                </Button>
              </div>
            )}
          </div>

          {/* Chat pane */}
          <ScrollArea className="flex-1 bg-zinc-50/20 dark:bg-zinc-950/5">
            <div className="p-6 space-y-6">
              {!currentConversationId ? (
                <div className="py-24">
                  <EmptyState
                    title="No Chat Session Selected"
                    description="Choose an existing conversation thread from the history browser or create a new prompt session."
                    action={{
                      label: "Start New Conversation",
                      onClick: handleNewChat,
                      icon: <Plus className="h-4 w-4" />
                    }}
                  />
                </div>
              ) : isChatLoading && currentMessages.length === 0 ? (
                <div className="space-y-4">
                  <div className="flex gap-3 justify-start max-w-lg">
                    <Skeleton className="h-8 w-8 rounded-full shrink-0" />
                    <Skeleton className="h-20 w-full rounded-2xl" />
                  </div>
                  <div className="flex gap-3 justify-end max-w-lg ml-auto">
                    <Skeleton className="h-16 w-full rounded-2xl" />
                    <Skeleton className="h-8 w-8 rounded-full shrink-0" />
                  </div>
                </div>
              ) : chatError ? (
                <ErrorState
                  title="Failed to fetch conversation thread"
                  message={chatError}
                  onRetry={() => selectConversation(currentConversationId)}
                />
              ) : currentMessages.length === 0 ? (
                <div className="text-center py-20 text-xs text-muted-foreground italic">
                  This conversation has no messages yet.
                </div>
              ) : (
                <div className="space-y-6">
                  {currentMessages.map((msg) => {
                    const isUser = msg.role === "user";
                    return (
                      <div
                        key={msg.id}
                        className={`flex gap-3 max-w-2xl ${isUser ? "ml-auto flex-row-reverse" : "mr-auto"}`}
                      >
                        {/* Avatar */}
                        <Avatar className="h-8 w-8 border shrink-0">
                          <AvatarFallback className={isUser ? "bg-brand/10 text-brand" : "bg-secondary text-foreground"}>
                            {isUser ? <User className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
                          </AvatarFallback>
                        </Avatar>

                        {/* Content Card */}
                        <div className="space-y-1.5 min-w-0">
                          <div
                            className={`p-4 rounded-2xl border text-sm leading-relaxed shadow-sm whitespace-pre-wrap break-words ${
                              isUser
                                ? "bg-brand text-brand-foreground border-brand/30 rounded-tr-none"
                                : "bg-card text-foreground border-zinc-200/60 dark:border-zinc-800/60 rounded-tl-none"
                            }`}
                          >
                            {msg.content}
                          </div>

                          {/* Message meta + feedback controls */}
                          {!isUser && (
                            <div className="flex items-center justify-between gap-4 px-1 select-none">
                              <span className="text-[10px] text-muted-foreground font-medium uppercase tracking-wider">
                                {msg.model_name || "synapse-model"}
                              </span>

                              <div className="flex items-center gap-1">
                                {/* Thumbs Up */}
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => handleOpenFeedback(msg.id, 1)}
                                  className={`h-6 w-6 p-0 hover:bg-emerald-500/10 rounded-full transition-colors ${
                                    msg.user_rating === 1 ? "text-emerald-500" : "text-muted-foreground hover:text-emerald-600"
                                  }`}
                                  title="Like this answer"
                                >
                                  <ThumbsUp className="h-3 w-3" />
                                </Button>

                                {/* Thumbs Down */}
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => handleOpenFeedback(msg.id, -1)}
                                  className={`h-6 w-6 p-0 hover:bg-rose-500/10 rounded-full transition-colors ${
                                    msg.user_rating === -1 ? "text-rose-500" : "text-muted-foreground hover:text-rose-600"
                                  }`}
                                  title="Dislike this answer"
                                >
                                  <ThumbsDown className="h-3 w-3" />
                                </Button>
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                  <div ref={messagesEndRef} />
                </div>
              )}
            </div>
          </ScrollArea>
        </div>

      </div>

      {/* RENAME DIALOG */}
      <Dialog open={isRenameOpen} onOpenChange={setIsRenameOpen}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle className="text-sm font-bold flex items-center gap-1.5">
              <Edit2 className="h-4.5 w-4.5 text-brand" />
              Rename Session
            </DialogTitle>
            <DialogDescription className="text-xs">
              Provide a new descriptive title for this conversation.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleRenameSubmit} className="space-y-4 pt-2">
            <Input
              value={renameTitle}
              onChange={(e) => setRenameTitle(e.target.value)}
              placeholder="e.g. Authentication Debugging"
              className="text-xs h-9"
              required
            />
            <DialogFooter className="gap-2 pt-2 border-t mt-4">
              <Button type="submit" size="sm" className="h-8 px-4 font-semibold text-xs">
                Save Title
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setIsRenameOpen(false)}
                className="h-8 px-3 text-xs"
              >
                Cancel
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* SHARE DIALOG */}
      <Dialog open={isShareOpen} onOpenChange={setIsShareOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm font-bold flex items-center gap-1.5">
              <Share2 className="h-4.5 w-4.5 text-brand" />
              Conversation Shares
            </DialogTitle>
            <DialogDescription className="text-xs">
              Generate public sharing links or grant access to organizational members.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4 py-2 text-xs">
            {/* Share Forms */}
            <form onSubmit={handleCreateShare} className="space-y-3 p-3 bg-secondary/35 rounded-xl border border-zinc-200/50 dark:border-zinc-800/50">
              <h4 className="text-3xs font-bold uppercase tracking-wider text-muted-foreground select-none">
                Share Configuration
              </h4>
              <div className="flex flex-col sm:flex-row gap-2">
                <Input
                  type="email"
                  placeholder="Invite user by email (or leave blank for link)..."
                  value={shareEmail}
                  onChange={(e) => setShareEmail(e.target.value)}
                  className="h-8.5 text-xs flex-1"
                />
                <select
                  value={sharePermission}
                  onChange={(e: any) => setSharePermission(e.target.value)}
                  className="h-8.5 text-xs rounded-md border border-input bg-background px-3"
                >
                  <option value="view">View Only</option>
                  <option value="edit">Can Edit</option>
                </select>
              </div>
              <Button
                type="submit"
                size="sm"
                disabled={isSharesLoading}
                className="w-full h-8 font-semibold text-2xs uppercase tracking-wide gap-1 bg-brand text-brand-foreground"
              >
                <PlusCircle className="h-3.5 w-3.5" />
                {shareEmail.trim() ? "Add User Access" : "Generate Share Link"}
              </Button>
            </form>

            <Separator />

            {/* List Active Shares */}
            <div className="space-y-2">
              <h4 className="text-3xs font-bold uppercase tracking-wider text-muted-foreground select-none">
                Active Share Grants
              </h4>
              {isSharesLoading && shares.length === 0 ? (
                <div className="p-4 flex items-center justify-center">
                  <RefreshCw className="h-4 w-4 animate-spin text-muted-foreground" />
                </div>
              ) : shares.length === 0 ? (
                <p className="text-2xs text-muted-foreground italic text-center py-4">
                  This conversation is completely private.
                </p>
              ) : (
                <div className="border rounded-lg bg-background divide-y divide-zinc-200/50 dark:divide-zinc-850 overflow-hidden">
                  {shares.map((sh) => {
                    const shareLink = typeof window !== "undefined"
                      ? `${window.location.origin}/synapse/shared/${sh.share_token}`
                      : "";
                    return (
                      <div key={sh.id} className="p-3 space-y-1.5 hover:bg-zinc-50/20">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-bold text-foreground">
                            {sh.shared_with_email || "Public Link access"}
                          </span>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleRevokeShare(sh.id)}
                            className="h-7 text-rose-500 hover:text-rose-600 hover:bg-rose-500/5 px-2 font-bold"
                          >
                            Revoke
                          </Button>
                        </div>
                        <div className="flex items-center justify-between text-3xs font-semibold text-muted-foreground">
                          <span>Permission: {sh.permission}</span>
                          <span>{sh.created_at ? new Date(sh.created_at).toLocaleDateString() : ""}</span>
                        </div>
                        {sh.share_token && (
                          <div className="flex items-center gap-1.5 bg-secondary/40 border p-1 px-2 rounded mt-1">
                            <span className="truncate flex-1 font-mono text-3xs">
                              {shareLink}
                            </span>
                            <CopyButton value={shareLink} size="sm" />
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </DialogContent>
      </Dialog>

      {/* FEEDBACK COMMENT DIALOG */}
      <Dialog open={isFeedbackOpen} onOpenChange={setIsFeedbackOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm font-bold flex items-center gap-1.5">
              <CheckCircle2 className="h-5 w-5 text-brand" />
              Provide Feedback
            </DialogTitle>
            <DialogDescription className="text-xs">
              Your feedback is used to continuous train the organizational vector RAG context.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleFeedbackSubmit} className="space-y-4 pt-2">
            <div className="flex items-center justify-center gap-4 py-2 border border-dashed rounded-xl bg-zinc-50/50 dark:bg-zinc-950/20">
              <span className="text-xs font-semibold text-muted-foreground uppercase">Your Rating:</span>
              <div className="flex items-center gap-1.5">
                <Badge
                  variant="outline"
                  className={`text-2xs font-extrabold flex items-center gap-1 py-1 px-3.5 rounded-full select-none cursor-pointer border ${
                    feedbackRating === 1
                      ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 border-emerald-500/30"
                      : "bg-zinc-100 text-zinc-400 hover:bg-emerald-500/10 hover:text-emerald-500"
                  }`}
                  onClick={() => setFeedbackRating(1)}
                >
                  <ThumbsUp className="h-3 w-3" />
                  Helpful
                </Badge>
                <Badge
                  variant="outline"
                  className={`text-2xs font-extrabold flex items-center gap-1 py-1 px-3.5 rounded-full select-none cursor-pointer border ${
                    feedbackRating === -1
                      ? "bg-rose-500/20 text-rose-700 dark:text-rose-400 border-rose-500/30"
                      : "bg-zinc-100 text-zinc-400 hover:bg-rose-500/10 hover:text-rose-500"
                  }`}
                  onClick={() => setFeedbackRating(-1)}
                >
                  <ThumbsDown className="h-3 w-3" />
                  Not Helpful
                </Badge>
              </div>
            </div>

            <div className="space-y-1.5">
              <label htmlFor="fb-comment" className="text-xs font-bold text-foreground">
                Comments or Suggestions (optional)
              </label>
              <Textarea
                id="fb-comment"
                placeholder="What could be improved? Was the citation reference correct?"
                value={feedbackComment}
                onChange={(e) => setFeedbackComment(e.target.value)}
                className="text-xs min-h-[90px]"
              />
            </div>

            <DialogFooter className="gap-2 pt-2 border-t mt-4">
              <Button type="submit" size="sm" className="h-8.5 px-4 font-semibold text-xs bg-brand text-brand-foreground">
                Submit Feedback
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => {
                  setIsFeedbackOpen(false);
                  setFeedbackMsgId(null);
                  setFeedbackRating(null);
                  setFeedbackComment("");
                }}
                className="h-8.5 px-3 text-xs"
              >
                Cancel
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

    </div>
  );
}
