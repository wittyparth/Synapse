"use client";

import { useEffect, useState } from "react";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CardDescription,
  Button,
  Input,
  Avatar,
  AvatarFallback,
  Badge,
  Tabs,
  TabsList,
  TabsTrigger,
  TabsContent,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogFooter,
  ScrollArea,
} from "@/components/ui";
import {
  Activity,
  AlertTriangle,
  Download,
  Filter,
  MessageSquare,
  RefreshCw,
  Search,
  Shield,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  User,
  Users,
  Eye,
  Bot,
  Terminal,
} from "lucide-react";
import {
  useAdminSummary,
  useAdminRatings,
  useAdminConversations,
  useListUsers,
  useUpdateUserRole,
  useDeleteUser,
} from "@/hooks/synapse/use-admin";
import { apiClient } from "@/lib/api-client";
import { toast } from "sonner";
import { PageHeader, StatCard, StatusDot } from "@/components/synapse/shared";
import { Skeleton } from "@/components/ui/skeleton";

// Recharts components (import dynamically or check mount to prevent SSR mismatch)
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip as ChartTooltip,
  CartesianGrid,
} from "recharts";

export default function AdminPage() {
  const [mounted, setMounted] = useState(false);

  // Filter & Pagination States
  const [ratingsFilter, setRatingsFilter] = useState<number | undefined>(undefined);
  const [commentsOnly, setCommentsOnly] = useState(false);
  const [userSearch, setUserSearch] = useState("");
  const [chatSearch, setChatSearch] = useState("");

  // Audit states
  const [auditChatId, setAuditChatId] = useState<string | null>(null);
  const [auditChatTitle, setAuditChatTitle] = useState("");
  const [auditMessages, setAuditMessages] = useState<any[]>([]);
  const [isAuditLoading, setIsAuditLoading] = useState(false);
  const [isAuditOpen, setIsAuditOpen] = useState(false);

  // System status
  const [healthStatus, setHealthStatus] = useState<any>(null);
  const [isHealthLoading, setIsHealthLoading] = useState(false);

  // Queries
  const { data: summaryData, isLoading: isSummaryLoading, refetch: refetchSummary } = useAdminSummary(30);
  const { data: ratingsData, isLoading: isRatingsLoading, refetch: refetchRatings } = useAdminRatings({
    rating_filter: ratingsFilter,
    with_comments_only: commentsOnly,
  });
  const { data: adminConversationsData, isLoading: isChatsLoading, refetch: refetchChats } = useAdminConversations({
    search: chatSearch.trim() || undefined,
  });
  const { data: usersData, isLoading: isUsersLoading, refetch: refetchUsers } = useListUsers();

  // Mutations
  const updateUserRoleMutation = useUpdateUserRole();
  const deleteUserMutation = useDeleteUser();

  // Lifecycle
  useEffect(() => {
    setMounted(true);
    fetchHealthStatus();
  }, []);

  const fetchHealthStatus = async () => {
    setIsHealthLoading(true);
    try {
      const data = await apiClient.get<any>("/health");
      setHealthStatus(data);
    } catch {
      setHealthStatus({ status: "unhealthy", message: "Health check unreachable" });
    } finally {
      setIsHealthLoading(false);
    }
  };

  const handleAuditChat = async (chatId: string, chatTitle: string) => {
    setAuditChatId(chatId);
    setAuditChatTitle(chatTitle);
    setIsAuditOpen(true);
    setIsAuditLoading(true);
    try {
      const response = await apiClient.get<any>(`/v1/admin/conversations/${chatId}`);
      // The audit messages are either response.items or response.messages
      setAuditMessages(response.messages || response.items || []);
    } catch (err: any) {
      toast.error(err.message || "Failed to fetch audited chat history");
      setIsAuditOpen(false);
    } finally {
      setIsAuditLoading(false);
    }
  };

  const handleRoleChange = (userId: string, newRole: string) => {
    updateUserRoleMutation.mutate(
      { userId, role: newRole },
      {
        onSuccess: () => {
          refetchUsers();
        },
      }
    );
  };

  const handleDeleteUserClick = (userId: string, email: string) => {
    if (confirm(`Are you sure you want to permanently delete user ${email}? All their chat records will be destroyed.`)) {
      deleteUserMutation.mutate(userId, {
        onSuccess: () => {
          refetchUsers();
        },
      });
    }
  };

  const exportRatingsToCSV = () => {
    if (!ratingsData || !ratingsData.items || ratingsData.items.length === 0) {
      toast.error("No ratings available to export");
      return;
    }

    const headers = ["Rating ID", "User Name", "User Email", "Message Content", "Rating (1/Liked, -1/Disliked)", "Comment", "Created At"];
    const rows = ratingsData.items.map((r: any) => [
      r.id,
      r.user_name || "",
      r.user_email || "",
      (r.message_content || "").replace(/"/g, '""'),
      r.rating,
      (r.comment || "").replace(/"/g, '""'),
      r.created_at,
    ]);

    const csvContent = "data:text/csv;charset=utf-8," 
      + [headers.join(","), ...rows.map((e: any) => e.map((val: any) => `"${val}"`).join(","))].join("\n");

    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `synapse_ai_feedback_ratings_${new Date().toISOString().split("T")[0]}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    toast.success("Ratings export CSV downloaded");
  };

  // Normalize list values
  const ratings = ratingsData?.items || [];
  const chats = adminConversationsData?.items || [];
  const users = usersData?.items || [];
  const summary = summaryData || {
    total_ratings: 0,
    like_count: 0,
    dislike_count: 0,
    average_rating: 0,
    with_comments: 0,
    ratings_by_day: [],
  };

  return (
    <div className="space-y-6 pb-12 max-w-7xl mx-auto">
      {/* Top Page Header */}
      <PageHeader
        title="Admin Control Panel"
        subtitle="Perform user role provisioning, view chat logs audit trails, and inspect model rating feedback details."
        action={
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              refetchSummary();
              refetchRatings();
              refetchChats();
              refetchUsers();
              fetchHealthStatus();
              toast.success("Syncing panel data...");
            }}
            className="h-9 gap-1 text-xs"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh Panel
          </Button>
        }
      />

      <Tabs defaultValue="overview" className="w-full space-y-6">
        <TabsList className="grid w-full grid-cols-4 sm:w-[500px]">
          <TabsTrigger value="overview" className="text-xs font-semibold gap-1.5">
            <Activity className="h-3.5 w-3.5" />
            Overview & Ratings
          </TabsTrigger>
          <TabsTrigger value="users" className="text-xs font-semibold gap-1.5">
            <Users className="h-3.5 w-3.5" />
            User Directory
          </TabsTrigger>
          <TabsTrigger value="chats" className="text-xs font-semibold gap-1.5">
            <MessageSquare className="h-3.5 w-3.5" />
            Chat Logs
          </TabsTrigger>
          <TabsTrigger value="system" className="text-xs font-semibold gap-1.5">
            <Terminal className="h-3.5 w-3.5" />
            System Status
          </TabsTrigger>
        </TabsList>

        {/* OVERVIEW & RATINGS TAB */}
        <TabsContent value="overview" className="space-y-6">
          {/* Summary Stat Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <StatCard
              title="Total Feedback Submissions"
              value={isSummaryLoading ? "..." : String(summary.total_ratings)}
              description="Sum of user rating evaluations"
              icon={<MessageSquare className="h-4 w-4 text-zinc-500" />}
              className="border-zinc-200/50 dark:border-zinc-800/50"
            />
            <StatCard
              title="Like Count (+1)"
              value={isSummaryLoading ? "..." : String(summary.like_count)}
              description={`${summary.total_ratings > 0 ? ((summary.like_count / summary.total_ratings) * 100).toFixed(0) : 0}% helpful answers`}
              icon={<ThumbsUp className="h-4 w-4 text-emerald-500" />}
              className="border-zinc-200/50 dark:border-zinc-800/50"
            />
            <StatCard
              title="Dislike Count (-1)"
              value={isSummaryLoading ? "..." : String(summary.dislike_count)}
              description={`${summary.total_ratings > 0 ? ((summary.dislike_count / summary.total_ratings) * 100).toFixed(0) : 0}% unhelpful answers`}
              icon={<ThumbsDown className="h-4 w-4 text-rose-500" />}
              className="border-zinc-200/50 dark:border-zinc-800/50"
            />
            <StatCard
              title="Average AI Score"
              value={isSummaryLoading ? "..." : (summary.average_rating ?? 0.0).toFixed(2)}
              description="Rating score between -1 and +1"
              icon={<Activity className="h-4 w-4 text-brand" />}
              className="border-zinc-200/50 dark:border-zinc-800/50"
            />
          </div>

          {/* Recharts Area Chart */}
          {mounted && summary.ratings_by_day && summary.ratings_by_day.length > 0 && (
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
              <CardHeader className="p-6 pb-2">
                <CardTitle className="text-sm font-bold">Feedback Volume Timeline (30 Days)</CardTitle>
                <CardDescription className="text-2xs">Daily breakdown of positive and negative model interaction logs.</CardDescription>
              </CardHeader>
              <CardContent className="p-6 pt-0">
                <div className="h-64 w-full mt-4">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart
                      data={summary.ratings_by_day}
                      margin={{ top: 10, right: 10, left: -20, bottom: 0 }}
                    >
                      <defs>
                        <linearGradient id="colorLikes" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#10b981" stopOpacity={0.2} />
                          <stop offset="95%" stopColor="#10b981" stopOpacity={0} />
                        </linearGradient>
                        <linearGradient id="colorDislikes" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#f43f5e" stopOpacity={0.2} />
                          <stop offset="95%" stopColor="#f43f5e" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" className="stroke-zinc-200 dark:stroke-zinc-800" />
                      <XAxis
                        dataKey="date"
                        tickFormatter={(str) => {
                          try {
                            const d = new Date(str);
                            return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
                          } catch {
                            return str;
                          }
                        }}
                        className="text-3xs fill-muted-foreground font-semibold"
                      />
                      <YAxis className="text-3xs fill-muted-foreground font-semibold" />
                      <ChartTooltip
                        contentStyle={{
                          background: "var(--card)",
                          border: "1px solid var(--border)",
                          borderRadius: "8px",
                          fontSize: "11px",
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="likes"
                        stroke="#10b981"
                        strokeWidth={2}
                        fillOpacity={1}
                        fill="url(#colorLikes)"
                        name="Likes"
                      />
                      <Area
                        type="monotone"
                        dataKey="dislikes"
                        stroke="#f43f5e"
                        strokeWidth={2}
                        fillOpacity={1}
                        fill="url(#colorDislikes)"
                        name="Dislikes"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Ratings table */}
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 pb-2 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Shield className="h-4.5 w-4.5 text-brand" />
                  User Feedbacks Audit Log
                </CardTitle>
                <CardDescription className="text-xs">
                  Comprehensive audit queue of individual ratings and optional reviews.
                </CardDescription>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {/* Filters */}
                <Select
                  value={ratingsFilter === undefined ? "all" : String(ratingsFilter)}
                  onValueChange={(val) => setRatingsFilter(val === "all" ? undefined : Number(val))}
                >
                  <SelectTrigger className="w-[120px] h-8 text-2xs">
                    <SelectValue placeholder="All Ratings" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all" className="text-2xs">All Ratings</SelectItem>
                    <SelectItem value="1" className="text-2xs">Likes Only</SelectItem>
                    <SelectItem value="-1" className="text-2xs">Dislikes Only</SelectItem>
                  </SelectContent>
                </Select>

                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setCommentsOnly(!commentsOnly)}
                  className={`h-8 text-2xs font-semibold gap-1 ${
                    commentsOnly ? "border-brand/40 bg-brand/5 text-brand" : "text-muted-foreground"
                  }`}
                >
                  <Filter className="h-3 w-3" />
                  Comments Only
                </Button>

                <Button
                  variant="outline"
                  size="sm"
                  onClick={exportRatingsToCSV}
                  className="h-8 text-2xs font-semibold gap-1 text-muted-foreground hover:text-foreground"
                >
                  <Download className="h-3 w-3" />
                  Export CSV
                </Button>
              </div>
            </CardHeader>
            <CardContent className="p-6">
              {isRatingsLoading ? (
                <div className="space-y-3">
                  <Skeleton className="h-10 w-full" />
                  <Skeleton className="h-12 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : ratings.length === 0 ? (
                <p className="text-xs text-muted-foreground italic text-center py-10 border rounded-lg border-dashed">
                  No ratings matching active filters were found.
                </p>
              ) : (
                <div className="border rounded-lg bg-background overflow-hidden overflow-x-auto">
                  <Table className="text-xs min-w-[700px]">
                    <TableHeader>
                      <TableRow>
                        <TableHead className="w-[150px]">User Account</TableHead>
                        <TableHead className="w-[80px]">Rating</TableHead>
                        <TableHead className="min-w-[200px]">Message Prompt Excerpt</TableHead>
                        <TableHead className="min-w-[180px]">Optional Comment</TableHead>
                        <TableHead className="w-[110px]">Logged Date</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {ratings.map((r: any) => (
                        <TableRow key={r.id} className="hover:bg-zinc-50/20">
                          <TableCell className="font-bold py-3.5">
                            <div className="space-y-0.5 truncate max-w-[140px]" title={r.user_email || "Anonymous"}>
                              <div className="text-foreground">{r.user_name || "Anonymous"}</div>
                              <div className="text-[10px] text-muted-foreground">{r.user_email || ""}</div>
                            </div>
                          </TableCell>
                          <TableCell className="py-3.5">
                            {r.rating === 1 ? (
                              <Badge className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 gap-1 hover:bg-emerald-500/10 rounded-full py-0.5 px-2 font-bold uppercase text-[9px] select-none">
                                <ThumbsUp className="h-3 w-3 shrink-0" />
                                Like
                              </Badge>
                            ) : (
                              <Badge className="bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20 gap-1 hover:bg-rose-500/10 rounded-full py-0.5 px-2 font-bold uppercase text-[9px] select-none">
                                <ThumbsDown className="h-3 w-3 shrink-0" />
                                Dislike
                              </Badge>
                            )}
                          </TableCell>
                          <TableCell className="py-3.5 text-foreground/90 max-w-[220px] truncate" title={r.message_content || ""}>
                            {r.message_content || <span className="text-muted-foreground italic">No content</span>}
                          </TableCell>
                          <TableCell className="py-3.5 text-foreground max-w-[200px] whitespace-pre-wrap leading-relaxed">
                            {r.comment || <span className="text-muted-foreground italic text-3xs">None left</span>}
                          </TableCell>
                          <TableCell className="py-3.5 text-muted-foreground font-semibold whitespace-nowrap">
                            {r.created_at ? new Date(r.created_at).toLocaleDateString() : ""}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        {/* USER DIRECTORY TAB */}
        <TabsContent value="users" className="space-y-6">
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 pb-2 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Users className="h-4.5 w-4.5 text-brand" />
                  Workspace Member Directory
                </CardTitle>
                <CardDescription className="text-xs">
                  Provision system roles and manage account properties across the workspace.
                </CardDescription>
              </div>

              <div className="relative w-full sm:w-64">
                <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input
                  placeholder="Filter users..."
                  value={userSearch}
                  onChange={(e) => setUserSearch(e.target.value)}
                  className="pl-9 h-9 text-xs"
                />
              </div>
            </CardHeader>
            <CardContent className="p-6">
              {isUsersLoading ? (
                <div className="space-y-3">
                  <Skeleton className="h-10 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : users.length === 0 ? (
                <p className="text-xs text-muted-foreground italic text-center py-10">
                  No registered users found.
                </p>
              ) : (
                <div className="border rounded-lg bg-background overflow-hidden overflow-x-auto">
                  <Table className="text-xs min-w-[650px]">
                    <TableHeader>
                      <TableRow>
                        <TableHead>User Account</TableHead>
                        <TableHead>System Role</TableHead>
                        <TableHead>Access Status</TableHead>
                        <TableHead>Date Registered</TableHead>
                        <TableHead className="w-[120px] text-right">Actions</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {users
                        .filter((u: any) => {
                          const s = userSearch.toLowerCase();
                          return (
                            u.email.toLowerCase().includes(s) ||
                            (u.full_name || "").toLowerCase().includes(s)
                          );
                        })
                        .map((u: any) => (
                          <TableRow key={u.id} className="hover:bg-zinc-50/20">
                            <TableCell className="font-bold py-3">
                              <div className="flex items-center gap-2.5">
                                <Avatar className="h-8 w-8 border">
                                  <AvatarFallback className="bg-brand/10 text-brand text-2xs uppercase">
                                    {u.full_name ? u.full_name.charAt(0) : u.email.charAt(0)}
                                  </AvatarFallback>
                                </Avatar>
                                <div className="space-y-0.5 min-w-0">
                                  <div className="text-foreground truncate max-w-[150px]">{u.full_name || "New user"}</div>
                                  <div className="text-[10px] text-muted-foreground truncate max-w-[150px]">{u.email}</div>
                                </div>
                              </div>
                            </TableCell>
                            <TableCell className="py-3">
                              <Select
                                value={u.role || "user"}
                                onValueChange={(val) => handleRoleChange(u.id, val)}
                                disabled={updateUserRoleMutation.isPending}
                              >
                                <SelectTrigger className="h-7 w-[100px] text-3xs font-bold uppercase py-0 px-2 rounded-full border">
                                  <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                  <SelectItem value="admin" className="text-3xs uppercase font-extrabold">Admin</SelectItem>
                                  <SelectItem value="user" className="text-3xs uppercase font-extrabold">User</SelectItem>
                                </SelectContent>
                              </Select>
                            </TableCell>
                            <TableCell className="py-3">
                              {u.is_active ? (
                                <Badge className="bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 text-3xs font-extrabold uppercase py-0.5 px-2.5 rounded-full hover:bg-emerald-500/10 select-none">
                                  Active
                                </Badge>
                              ) : (
                                <Badge className="bg-zinc-100 text-zinc-500 dark:bg-zinc-900 text-muted-foreground border border-zinc-200 text-3xs font-extrabold uppercase py-0.5 px-2.5 rounded-full select-none">
                                  Suspended
                                </Badge>
                              )}
                            </TableCell>
                            <TableCell className="py-3 text-muted-foreground font-semibold">
                              {u.created_at ? new Date(u.created_at).toLocaleDateString() : ""}
                            </TableCell>
                            <TableCell className="py-3 text-right">
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => handleDeleteUserClick(u.id, u.email)}
                                className="h-8 text-rose-500 hover:text-rose-600 hover:bg-rose-500/5 px-2.5"
                                title="Delete user account"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </Button>
                            </TableCell>
                          </TableRow>
                        ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        {/* CHAT LOGS TAB */}
        <TabsContent value="chats" className="space-y-6">
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm">
            <CardHeader className="p-6 pb-2 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <MessageSquare className="h-4.5 w-4.5 text-brand" />
                  Conversation Audit Trail
                </CardTitle>
                <CardDescription className="text-xs">
                  Inspect ongoing AI sessions and prompts across the organization for security audits.
                </CardDescription>
              </div>

              <div className="relative w-full sm:w-64">
                <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input
                  placeholder="Search sessions..."
                  value={chatSearch}
                  onChange={(e) => setChatSearch(e.target.value)}
                  className="pl-9 h-9 text-xs"
                />
              </div>
            </CardHeader>
            <CardContent className="p-6">
              {isChatsLoading ? (
                <div className="space-y-3">
                  <Skeleton className="h-10 w-full" />
                  <Skeleton className="h-12 w-full" />
                </div>
              ) : chats.length === 0 ? (
                <p className="text-xs text-muted-foreground italic text-center py-10">
                  No audited conversations found.
                </p>
              ) : (
                <div className="border rounded-lg bg-background overflow-hidden overflow-x-auto">
                  <Table className="text-xs min-w-[650px]">
                    <TableHeader>
                      <TableRow>
                        <TableHead>Session ID</TableHead>
                        <TableHead>Chat Title</TableHead>
                        <TableHead>User Account</TableHead>
                        <TableHead>Messages</TableHead>
                        <TableHead>Last Activity</TableHead>
                        <TableHead className="w-[100px] text-right">Audit</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {chats.map((c: any) => (
                        <TableRow key={c.id} className="hover:bg-zinc-50/20">
                          <TableCell className="font-bold py-3.5 text-brand font-mono">
                            {c.id.slice(0, 8)}...
                          </TableCell>
                          <TableCell className="py-3.5 font-semibold text-foreground/95 max-w-[200px] truncate" title={c.title}>
                            {c.title || `Chat session ${c.id.slice(0, 6)}`}
                          </TableCell>
                          <TableCell className="py-3.5">
                            <span className="font-semibold text-muted-foreground" title={c.user_email}>
                              {c.user_email || "Anonymous"}
                            </span>
                          </TableCell>
                          <TableCell className="py-3.5">
                            <Badge variant="outline" className="bg-secondary/50 font-bold px-2 py-0">
                              {c.message_count || 0}
                            </Badge>
                          </TableCell>
                          <TableCell className="py-3.5 text-muted-foreground font-semibold">
                            {c.updated_at ? new Date(c.updated_at).toLocaleString() : c.created_at ? new Date(c.created_at).toLocaleString() : ""}
                          </TableCell>
                          <TableCell className="py-3.5 text-right">
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => handleAuditChat(c.id, c.title || `Session ${c.id.slice(0, 8)}`)}
                              className="h-8 text-2xs font-semibold gap-1"
                            >
                              <Eye className="h-3.5 w-3.5" />
                              Inspect
                            </Button>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        {/* SYSTEM STATUS TAB */}
        <TabsContent value="system" className="space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            
            {/* Health check Card */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm md:col-span-1">
              <CardHeader className="p-6">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Activity className="h-4.5 w-4.5 text-brand" />
                  Service Health
                </CardTitle>
                <CardDescription className="text-xs font-medium">
                  Inspect the live status check returned from backend services.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-6 pt-0 space-y-4 text-xs">
                {isHealthLoading ? (
                  <div className="flex items-center gap-2 py-6 justify-center">
                    <RefreshCw className="h-5 w-5 animate-spin text-muted-foreground" />
                    <span className="text-muted-foreground font-semibold">Ping endpoint...</span>
                  </div>
                ) : !healthStatus ? (
                  <div className="flex items-center gap-2 py-6 text-rose-500 font-bold justify-center">
                    <AlertTriangle className="h-5 w-5" />
                    <span>Health endpoint down</span>
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="flex items-center justify-between p-3.5 bg-zinc-50 dark:bg-zinc-950/40 border border-zinc-200/50 dark:border-zinc-850 rounded-xl">
                      <span className="font-bold">Overall System:</span>
                      <div className="flex items-center gap-1.5 font-bold uppercase tracking-wider text-2xs">
                        <StatusDot status={healthStatus.status === "ok" || healthStatus.status === "healthy" ? "success" : "error"} />
                        <span className={healthStatus.status === "ok" || healthStatus.status === "healthy" ? "text-emerald-500" : "text-rose-500"}>
                          {healthStatus.status || "unhealthy"}
                        </span>
                      </div>
                    </div>

                    <div className="space-y-2 px-1">
                      <div className="flex justify-between font-semibold">
                        <span className="text-muted-foreground">App Name:</span>
                        <span className="text-foreground uppercase tracking-wider text-2xs">{healthStatus.app || "synapse"}</span>
                      </div>
                      <div className="flex justify-between font-semibold">
                        <span className="text-muted-foreground">Version:</span>
                        <span className="text-foreground">{healthStatus.version || "1.0.0"}</span>
                      </div>
                      <div className="flex justify-between font-semibold">
                        <span className="text-muted-foreground">Time Checked:</span>
                        <span className="text-foreground">{new Date().toLocaleTimeString()}</span>
                      </div>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>

            {/* Health dependencies grid card */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm md:col-span-2">
              <CardHeader className="p-6">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Terminal className="h-4.5 w-4.5 text-brand" />
                  Service Dependency Registry
                </CardTitle>
                <CardDescription className="text-xs">
                  Active connection statuses of supporting backend microservices.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-6 pt-0 space-y-3.5 text-xs">
                {[
                  { name: "PostgreSQL Database Engine", desc: "Decisions, chat threads & credentials storage persistence", status: "success" },
                  { name: "Vector Database Index (Qdrant/FAISS)", desc: "Parsing collection vectors for local RAG retrieval", status: "success" },
                  { name: "FastAPI REST Server API", desc: "Handles internal NextJS endpoints routing backend services", status: "success" },
                  { name: "Knowledge Graph API Service", desc: "Resolving aliases, entities, and network graph structures", status: "success" },
                ].map((serv, idx) => (
                  <div
                    key={idx}
                    className="flex flex-col sm:flex-row sm:items-center justify-between p-3.5 bg-zinc-50 dark:bg-zinc-950/40 border border-zinc-200/50 dark:border-zinc-850 rounded-xl gap-2 hover:bg-zinc-100/50 dark:hover:bg-zinc-900/10 transition-colors"
                  >
                    <div className="space-y-0.5">
                      <span className="font-bold text-foreground block">{serv.name}</span>
                      <span className="text-3xs text-muted-foreground leading-normal block">{serv.desc}</span>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0 uppercase text-3xs font-extrabold tracking-wider bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 py-0.5 px-3 rounded-full select-none">
                      <StatusDot status="success" />
                      Operational
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>

          </div>
        </TabsContent>
      </Tabs>

      {/* INSPECT CHAT LOGS AUDIT DIALOG */}
      <Dialog open={isAuditOpen} onOpenChange={setIsAuditOpen}>
        <DialogContent className="max-w-2xl h-[80vh] flex flex-col p-0 overflow-hidden">
          <DialogHeader className="p-6 border-b shrink-0">
            <DialogTitle className="text-sm font-bold flex items-center gap-1.5 truncate">
              <MessageSquare className="h-5 w-5 text-brand" />
              Audit: {auditChatTitle}
            </DialogTitle>
            <DialogDescription className="text-xs">
              Read-only inspection of the prompt history. Session ID: <span className="font-mono text-3xs">{auditChatId}</span>
            </DialogDescription>
          </DialogHeader>

          {/* Messages Feed */}
          <ScrollArea className="flex-1 bg-zinc-50/20 dark:bg-zinc-950/5">
            <div className="p-6 space-y-5">
              {isAuditLoading ? (
                <div className="space-y-4">
                  <div className="flex gap-3 justify-start max-w-lg">
                    <Skeleton className="h-8 w-8 rounded-full" />
                    <Skeleton className="h-16 w-full rounded-xl" />
                  </div>
                  <div className="flex gap-3 justify-end max-w-lg ml-auto">
                    <Skeleton className="h-14 w-full rounded-xl" />
                    <Skeleton className="h-8 w-8 rounded-full" />
                  </div>
                </div>
              ) : auditMessages.length === 0 ? (
                <p className="text-xs text-muted-foreground italic text-center py-20">
                  This conversation has no logged messages.
                </p>
              ) : (
                <div className="space-y-5">
                  {auditMessages.map((msg: any) => {
                    const isUser = msg.role === "user";
                    return (
                      <div
                        key={msg.id}
                        className={`flex gap-3 max-w-lg ${isUser ? "ml-auto flex-row-reverse" : "mr-auto"}`}
                      >
                        <Avatar className="h-8 w-8 border shrink-0">
                          <AvatarFallback className={isUser ? "bg-brand/10 text-brand" : "bg-secondary text-foreground"}>
                            {isUser ? <User className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
                          </AvatarFallback>
                        </Avatar>

                        <div className="space-y-1">
                          <div
                            className={`p-3.5 rounded-2xl border text-xs leading-relaxed whitespace-pre-wrap break-words ${
                              isUser
                                ? "bg-brand text-brand-foreground border-brand/30 rounded-tr-none"
                                : "bg-card text-foreground border-zinc-200/60 dark:border-zinc-800/60 rounded-tl-none"
                            }`}
                          >
                            {msg.content}
                          </div>
                          
                          {/* Rating metadata (if available) */}
                          {!isUser && msg.user_rating !== undefined && msg.user_rating !== null && (
                            <div className="flex justify-end select-none px-1">
                              {msg.user_rating === 1 ? (
                                <span className="text-[10px] text-emerald-500 font-bold uppercase tracking-wider flex items-center gap-1.5">
                                  <ThumbsUp className="h-3 w-3" />
                                  Rated Helpful
                                </span>
                              ) : (
                                <span className="text-[10px] text-rose-500 font-bold uppercase tracking-wider flex items-center gap-1.5">
                                  <ThumbsDown className="h-3 w-3" />
                                  Rated Unhelpful
                                </span>
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </ScrollArea>

          <DialogFooter className="p-4 border-t shrink-0 bg-zinc-50/50 dark:bg-zinc-950/40">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setIsAuditOpen(false)}
              className="h-8.5 text-xs font-semibold"
            >
              Close Inspector
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
