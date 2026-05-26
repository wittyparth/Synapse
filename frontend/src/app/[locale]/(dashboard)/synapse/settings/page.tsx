"use client";

import { useState, useEffect } from "react";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  CardDescription,
  Button,
  Input,
  Label,
  Avatar,
  AvatarImage,
  AvatarFallback,
  Badge,
  Tabs,
  TabsList,
  TabsTrigger,
  TabsContent,
  Switch,
} from "@/components/ui";
import {
  User,
  Bell,
  Palette,
  Shield,
  Lock,
  Mail,
  Loader2,
  CheckCircle2,
  Eye,
  EyeOff,
} from "lucide-react";
import { useUpdateMe, useUploadAvatar } from "@/hooks/synapse/use-user";
import { useAuth } from "@/hooks/use-auth";
import { useAuthStore } from "@/stores";
import { apiClient } from "@/lib/api-client";
import { toast } from "sonner";
import { PageHeader, FileDropZone } from "@/components/synapse/shared";

export default function SettingsPage() {
  const { user } = useAuth();
  const setUser = useAuthStore((s) => s.setUser);

  // Profile forms state
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  
  // Preference states (mocked with localStorage)
  const [theme, setTheme] = useState<"light" | "dark" | "system">("system");
  const [notifyConflicts, setNotifyConflicts] = useState(true);
  const [notifyStaleness, setNotifyStaleness] = useState(true);
  const [notifyWebhooks, setNotifyWebhooks] = useState(false);
  const [notifyDecisions, setNotifyDecisions] = useState(true);

  // Password Visibility States
  const [showCurrentPassword, setShowCurrentPassword] = useState(false);
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);

  // Hooks
  const updateMeMutation = useUpdateMe();
  const uploadAvatarMutation = useUploadAvatar();

  // Populate initial values
  useEffect(() => {
    if (user) {
      setFullName(user.name || (user as any).full_name || "");
      setEmail(user.email || "");
    }
  }, [user]);

  // Load preferences from localStorage on mount
  useEffect(() => {
    if (typeof window !== "undefined") {
      const storedTheme = localStorage.getItem("theme") as "light" | "dark" | "system";
      if (storedTheme) setTheme(storedTheme);
      
      const stConflicts = localStorage.getItem("pref_notify_conflicts");
      if (stConflicts !== null) setNotifyConflicts(stConflicts === "true");
      
      const stStaleness = localStorage.getItem("pref_notify_staleness");
      if (stStaleness !== null) setNotifyStaleness(stStaleness === "true");

      const stWebhooks = localStorage.getItem("pref_notify_webhooks");
      if (stWebhooks !== null) setNotifyWebhooks(stWebhooks === "true");

      const stDecisions = localStorage.getItem("pref_notify_decisions");
      if (stDecisions !== null) setNotifyDecisions(stDecisions === "true");
    }
  }, []);

  const handleProfileSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !fullName.trim()) {
      toast.error("Name and Email are required");
      return;
    }

    updateMeMutation.mutate(
      {
        email: email.trim(),
        full_name: fullName.trim(),
      },
      {
        onSuccess: async () => {
          // Re-fetch fresh user details and update store
          try {
            const freshUser = await apiClient.get<any>("/auth/me");
            setUser(freshUser);
          } catch {}
        },
      }
    );
  };

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPassword.trim()) return;

    if (newPassword !== confirmPassword) {
      toast.error("New passwords do not match");
      return;
    }

    updateMeMutation.mutate(
      {
        password: newPassword.trim(),
      },
      {
        onSuccess: () => {
          setCurrentPassword("");
          setNewPassword("");
          setConfirmPassword("");
        },
      }
    );
  };

  const handleAvatarUpload = (files: File[]) => {
    const file = files[0];
    if (!file) return;

    uploadAvatarMutation.mutate(file, {
      onSuccess: async () => {
        // Re-fetch fresh user details to update avatar image in UI
        try {
          const freshUser = await apiClient.get<any>("/auth/me");
          setUser(freshUser);
        } catch {}
      },
    });
  };

  const savePreference = (key: string, val: any) => {
    if (typeof window !== "undefined") {
      localStorage.setItem(key, String(val));
    }
  };

  const handleThemeChange = (newTheme: "light" | "dark" | "system") => {
    setTheme(newTheme);
    savePreference("theme", newTheme);

    // Apply theme changes to document element
    const root = window.document.documentElement;
    root.classList.remove("light", "dark");
    
    if (newTheme === "system") {
      const systemTheme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
      root.classList.add(systemTheme);
    } else {
      root.classList.add(newTheme);
    }
    toast.success(`Theme updated to ${newTheme}`);
  };

  const togglePreference = (
    setter: React.Dispatch<React.SetStateAction<boolean>>,
    key: string,
    currentVal: boolean
  ) => {
    const newVal = !currentVal;
    setter(newVal);
    savePreference(key, newVal);
    toast.success("Preferences updated");
  };

  // Get initials for avatar fallback
  const getInitials = () => {
    if (!fullName) return "U";
    return fullName
      .split(" ")
      .map((n) => n[0])
      .join("")
      .toUpperCase()
      .slice(0, 2);
  };

  return (
    <div className="space-y-6 pb-12 max-w-4xl mx-auto">
      {/* Page Header */}
      <PageHeader
        title="Account & User Settings"
        subtitle="Manage your personal profile, credentials, notifications, and interface preferences."
      />

      <Tabs defaultValue="profile" className="w-full space-y-6">
        <TabsList className="grid w-full grid-cols-3 sm:w-[450px]">
          <TabsTrigger value="profile" className="text-xs font-semibold gap-1.5">
            <User className="h-3.5 w-3.5" />
            Profile Info
          </TabsTrigger>
          <TabsTrigger value="preferences" className="text-xs font-semibold gap-1.5">
            <Palette className="h-3.5 w-3.5" />
            Preferences
          </TabsTrigger>
          <TabsTrigger value="security" className="text-xs font-semibold gap-1.5">
            <Shield className="h-3.5 w-3.5" />
            Credentials
          </TabsTrigger>
        </TabsList>

        {/* PROFILE TAB CONTENT */}
        <TabsContent value="profile" className="space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            {/* Avatar upload Card */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm md:col-span-1 flex flex-col items-center p-6 justify-center text-center">
              <CardHeader className="p-0 pb-4 text-center">
                <CardTitle className="text-sm font-bold">Profile Avatar</CardTitle>
                <CardDescription className="text-2xs">
                  Upload an image to personalize your account avatar.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-0 flex flex-col items-center gap-4 w-full">
                <Avatar className="h-24 w-24 border border-zinc-300 dark:border-zinc-800 shadow-md">
                  {user?.avatar_url && (
                    <AvatarImage src={user.avatar_url} alt={fullName} className="object-cover" />
                  )}
                  <AvatarFallback className="bg-brand/10 text-brand text-2xl font-bold uppercase select-none">
                    {getInitials()}
                  </AvatarFallback>
                </Avatar>

                {user?.role && (
                  <Badge variant="secondary" className="capitalize text-3xs font-extrabold uppercase py-0.5 px-2.5 tracking-wider bg-secondary border">
                    Role: {user.role}
                  </Badge>
                )}

                <div className="w-full space-y-2 mt-2">
                  <FileDropZone
                    onFilesSelected={handleAvatarUpload}
                    multiple={false}
                    className="border-dashed py-4 text-center text-3xs"
                  />
                  {uploadAvatarMutation.isPending && (
                    <div className="flex items-center justify-center gap-1.5 text-3xs font-semibold text-brand animate-pulse mt-1">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Uploading photo...
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>

            {/* Profile fields Card */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm md:col-span-2">
              <CardHeader className="p-6">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <User className="h-4 w-4 text-brand" />
                  Personal Information
                </CardTitle>
                <CardDescription className="text-xs">
                  Update your display name and email address across the organization.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-6 pt-0">
                <form onSubmit={handleProfileSubmit} className="space-y-4">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                    <div className="space-y-1.5">
                      <Label htmlFor="prof-name" className="text-xs font-bold">Full Name *</Label>
                      <Input
                        id="prof-name"
                        value={fullName}
                        onChange={(e) => setFullName(e.target.value)}
                        placeholder="John Doe"
                        className="h-9.5 text-xs"
                        required
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="prof-email" className="text-xs font-bold">Email Address *</Label>
                      <div className="relative">
                        <Mail className="absolute left-2.5 top-3 h-3.5 w-3.5 text-muted-foreground" />
                        <Input
                          id="prof-email"
                          type="email"
                          value={email}
                          onChange={(e) => setEmail(e.target.value)}
                          placeholder="john.doe@org.com"
                          className="pl-9 h-9.5 text-xs"
                          required
                        />
                      </div>
                    </div>
                  </div>

                  <div className="flex justify-end pt-2">
                    <Button
                      type="submit"
                      disabled={updateMeMutation.isPending}
                      className="h-9 font-semibold text-xs px-5 bg-brand text-brand-foreground"
                    >
                      {updateMeMutation.isPending && (
                        <Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />
                      )}
                      Save Changes
                    </Button>
                  </div>
                </form>
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        {/* PREFERENCES TAB CONTENT */}
        <TabsContent value="preferences" className="space-y-6">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            
            {/* Visual theme card */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm md:col-span-1">
              <CardHeader className="p-6">
                <CardTitle className="text-sm font-bold flex items-center gap-2">
                  <Palette className="h-4 w-4 text-brand" />
                  Appearance Theme
                </CardTitle>
                <CardDescription className="text-2xs">
                  Customize the application color theme variables.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-6 pt-0 space-y-3">
                {[
                  { id: "light", label: "Light Theme" },
                  { id: "dark", label: "Dark Theme" },
                  { id: "system", label: "System Default" },
                ].map((th) => {
                  const isActive = theme === th.id;
                  return (
                    <button
                      key={th.id}
                      onClick={() => handleThemeChange(th.id as any)}
                      className={`w-full text-left text-xs font-semibold p-3.5 rounded-xl border transition-all duration-200 flex items-center justify-between ${
                        isActive
                          ? "border-brand/40 bg-brand/5 dark:bg-brand/10 shadow-sm"
                          : "border-zinc-200 dark:border-zinc-800 hover:bg-zinc-50 dark:hover:bg-zinc-950/20"
                      }`}
                    >
                      <span>{th.label}</span>
                      {isActive && (
                        <CheckCircle2 className="h-4.5 w-4.5 text-brand" />
                      )}
                    </button>
                  );
                })}
              </CardContent>
            </Card>

            {/* Notification settings card */}
            <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm md:col-span-2">
              <CardHeader className="p-6">
                <CardTitle className="text-base font-bold flex items-center gap-2">
                  <Bell className="h-4 w-4 text-brand" />
                  Notification Prefs
                </CardTitle>
                <CardDescription className="text-xs">
                  Configure real-time alerts and weekly updates from organization knowledge graphs.
                </CardDescription>
              </CardHeader>
              <CardContent className="p-6 pt-0 divide-y divide-zinc-200/60 dark:divide-zinc-800/60">
                
                {/* Switch 1 */}
                <div className="flex items-center justify-between py-4 first:pt-0">
                  <div className="space-y-0.5 max-w-[80%]">
                    <span className="text-xs font-bold text-foreground block">
                      Conflict Detections
                    </span>
                    <span className="text-2xs text-muted-foreground block leading-relaxed">
                      Receive instant dashboard alerts when logical contradictions are discovered in ingested sources.
                    </span>
                  </div>
                  <Switch
                    checked={notifyConflicts}
                    onCheckedChange={() =>
                      togglePreference(setNotifyConflicts, "pref_notify_conflicts", notifyConflicts)
                    }
                  />
                </div>

                {/* Switch 2 */}
                <div className="flex items-center justify-between py-4">
                  <div className="space-y-0.5 max-w-[80%]">
                    <span className="text-xs font-bold text-foreground block">
                      Staleness Notifications
                    </span>
                    <span className="text-2xs text-muted-foreground block leading-relaxed">
                      Get warned when decision outcomes or entity facts score high on age and require manual audit review.
                    </span>
                  </div>
                  <Switch
                    checked={notifyStaleness}
                    onCheckedChange={() =>
                      togglePreference(setNotifyStaleness, "pref_notify_staleness", notifyStaleness)
                    }
                  />
                </div>

                {/* Switch 3 */}
                <div className="flex items-center justify-between py-4">
                  <div className="space-y-0.5 max-w-[80%]">
                    <span className="text-xs font-bold text-foreground block">
                      Webhook Failure Warnings
                    </span>
                    <span className="text-2xs text-muted-foreground block leading-relaxed">
                      Notify your email directly if delivery endpoints return 4xx/5xx status codes multiple times consecutively.
                    </span>
                  </div>
                  <Switch
                    checked={notifyWebhooks}
                    onCheckedChange={() =>
                      togglePreference(setNotifyWebhooks, "pref_notify_webhooks", notifyWebhooks)
                    }
                  />
                </div>

                {/* Switch 4 */}
                <div className="flex items-center justify-between py-4 last:pb-0">
                  <div className="space-y-0.5 max-w-[80%]">
                    <span className="text-xs font-bold text-foreground block">
                      Decision Timeline Updates
                    </span>
                    <span className="text-2xs text-muted-foreground block leading-relaxed">
                      Weekly briefing of new ADR architectural decisions and outcome reviews logged in Synapse.
                    </span>
                  </div>
                  <Switch
                    checked={notifyDecisions}
                    onCheckedChange={() =>
                      togglePreference(setNotifyDecisions, "pref_notify_decisions", notifyDecisions)
                    }
                  />
                </div>

              </CardContent>
            </Card>

          </div>
        </TabsContent>

        {/* CREDENTIALS/SECURITY TAB CONTENT */}
        <TabsContent value="security" className="space-y-6">
          <Card className="border border-zinc-200/50 dark:border-zinc-800/50 shadow-sm max-w-xl">
            <CardHeader className="p-6">
              <CardTitle className="text-base font-bold flex items-center gap-2">
                <Lock className="h-4 w-4 text-brand" />
                Change Password
              </CardTitle>
              <CardDescription className="text-xs">
                To guarantee account security, passwords must be strong and not shared.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-6 pt-0">
              <form onSubmit={handlePasswordSubmit} className="space-y-4">
                <div className="space-y-1.5">
                  <Label htmlFor="curr-pass" className="text-xs font-bold">Current Password</Label>
                  <div className="relative">
                    <Input
                      id="curr-pass"
                      type={showCurrentPassword ? "text" : "password"}
                      value={currentPassword}
                      onChange={(e) => setCurrentPassword(e.target.value)}
                      placeholder="••••••••••••"
                      className="h-9.5 text-xs pr-10"
                    />
                    <button
                      type="button"
                      onClick={() => setShowCurrentPassword(!showCurrentPassword)}
                      className="absolute right-3 top-3.5 text-muted-foreground hover:text-foreground"
                    >
                      {showCurrentPassword ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <Label htmlFor="new-pass" className="text-xs font-bold">New Password *</Label>
                    <div className="relative">
                      <Input
                        id="new-pass"
                        type={showNewPassword ? "text" : "password"}
                        value={newPassword}
                        onChange={(e) => setNewPassword(e.target.value)}
                        placeholder="••••••••••••"
                        className="h-9.5 text-xs pr-10"
                        required
                      />
                      <button
                        type="button"
                        onClick={() => setShowNewPassword(!showNewPassword)}
                        className="absolute right-3 top-3.5 text-muted-foreground hover:text-foreground"
                      >
                        {showNewPassword ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      </button>
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="conf-pass" className="text-xs font-bold">Confirm New Password *</Label>
                    <div className="relative">
                      <Input
                        id="conf-pass"
                        type={showConfirmPassword ? "text" : "password"}
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        placeholder="••••••••••••"
                        className="h-9.5 text-xs pr-10"
                        required
                      />
                      <button
                        type="button"
                        onClick={() => setShowConfirmPassword(!showConfirmPassword)}
                        className="absolute right-3 top-3.5 text-muted-foreground hover:text-foreground"
                      >
                        {showConfirmPassword ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      </button>
                    </div>
                  </div>
                </div>

                <div className="flex justify-end pt-2">
                  <Button
                    type="submit"
                    disabled={updateMeMutation.isPending || !newPassword.trim()}
                    className="h-9 font-semibold text-xs px-5 bg-brand text-brand-foreground"
                  >
                    {updateMeMutation.isPending && (
                      <Loader2 className="h-3.5 w-3.5 animate-spin mr-1.5" />
                    )}
                    Update Credentials
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        </TabsContent>

      </Tabs>
    </div>
  );
}
