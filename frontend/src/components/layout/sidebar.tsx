"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { useAuth } from "@/hooks";
import { useSidebarStore } from "@/stores";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetClose,
  Avatar,
  AvatarImage,
  AvatarFallback,
  Button,
} from "@/components/ui";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { synapseNavigation } from "./navigation-config";
import { useConflictsList, useStalenessReviews } from "@/hooks/synapse";
import {
  ChevronLeft,
  ChevronRight,
  LogOut,
  Settings,
  Sparkles,
  Shield,
} from "lucide-react";
import React from "react";
import { ROUTES } from "@/lib/constants";

// Helper to get active accent colors per navigation item for premium look
function getAccentClass(name: string, isActive: boolean) {
  const normalized = name.toLowerCase();
  if (normalized.includes("search")) {
    return isActive
      ? "bg-blue-500/10 text-blue-600 dark:text-blue-400 border-l-2 border-blue-500"
      : "text-muted-foreground hover:bg-blue-500/5 hover:text-blue-500";
  }
  if (normalized.includes("graph") || normalized.includes("knowledge")) {
    return isActive
      ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border-l-2 border-purple-500"
      : "text-muted-foreground hover:bg-purple-500/5 hover:text-purple-500";
  }
  if (normalized.includes("decision")) {
    return isActive
      ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border-l-2 border-emerald-500"
      : "text-muted-foreground hover:bg-emerald-500/5 hover:text-emerald-500";
  }
  if (normalized.includes("conflict")) {
    return isActive
      ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border-l-2 border-rose-500"
      : "text-muted-foreground hover:bg-rose-500/5 hover:text-rose-500";
  }
  if (normalized.includes("connector")) {
    return isActive
      ? "bg-amber-500/10 text-amber-600 dark:text-amber-400 border-l-2 border-amber-500"
      : "text-muted-foreground hover:bg-amber-500/5 hover:text-amber-500";
  }
  if (normalized.includes("analytics")) {
    return isActive
      ? "bg-cyan-500/10 text-cyan-600 dark:text-cyan-400 border-l-2 border-cyan-500"
      : "text-muted-foreground hover:bg-cyan-500/5 hover:text-cyan-500";
  }
  if (normalized.includes("onboard")) {
    return isActive
      ? "bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 border-l-2 border-indigo-500"
      : "text-muted-foreground hover:bg-indigo-500/5 hover:text-indigo-500";
  }
  if (normalized.includes("document")) {
    return isActive
      ? "bg-blue-600/10 text-blue-700 dark:text-blue-300 border-l-2 border-blue-600"
      : "text-muted-foreground hover:bg-blue-600/5 hover:text-blue-600";
  }
  if (normalized.includes("stale")) {
    return isActive
      ? "bg-orange-500/10 text-orange-600 dark:text-orange-400 border-l-2 border-orange-500"
      : "text-muted-foreground hover:bg-orange-500/5 hover:text-orange-500";
  }
  if (normalized.includes("webhook")) {
    return isActive
      ? "bg-teal-500/10 text-teal-600 dark:text-teal-400 border-l-2 border-teal-500"
      : "text-muted-foreground hover:bg-teal-500/5 hover:text-teal-500";
  }
  if (normalized.includes("conversation")) {
    return isActive
      ? "bg-violet-500/10 text-violet-600 dark:text-violet-400 border-l-2 border-violet-500"
      : "text-muted-foreground hover:bg-violet-500/5 hover:text-violet-500";
  }
  if (normalized.includes("settings")) {
    return isActive
      ? "bg-zinc-500/10 text-zinc-800 dark:text-zinc-200 border-l-2 border-zinc-500"
      : "text-muted-foreground hover:bg-zinc-500/5 hover:text-zinc-500";
  }
  if (normalized.includes("admin")) {
    return isActive
      ? "bg-red-500/10 text-red-600 dark:text-red-400 border-l-2 border-red-500"
      : "text-muted-foreground hover:bg-red-500/5 hover:text-red-500";
  }
  return isActive ? "bg-secondary text-secondary-foreground" : "text-muted-foreground hover:bg-secondary/50";
}

// Live badge counts component using React Query
function BadgeCount({ name }: { name: string }) {
  const normalized = name.toLowerCase();

  const conflictsQuery = useConflictsList({ status: "open" });
  const stalenessQuery = useStalenessReviews({ status: "pending" });

  if (normalized.includes("conflict")) {
    const openCount = conflictsQuery.data?.length || 0;
    if (openCount === 0) return null;
    return (
      <span className="ml-auto flex h-5 w-5 items-center justify-center rounded-full bg-rose-500/10 text-[10px] font-semibold text-rose-600 dark:text-rose-400 ring-1 ring-rose-500/20 animate-pulse-dot">
        {openCount}
      </span>
    );
  }

  if (normalized.includes("stale")) {
    const pendingCount = stalenessQuery.data?.total || stalenessQuery.data?.items?.length || 0;
    if (pendingCount === 0) return null;
    return (
      <span className="ml-auto flex h-5 w-5 items-center justify-center rounded-full bg-amber-500/10 text-[10px] font-semibold text-amber-600 dark:text-amber-400 ring-1 ring-amber-500/20">
        {pendingCount}
      </span>
    );
  }

  return null;
}

interface NavLinksProps {
  onNavigate?: () => void;
  collapsed?: boolean;
}

function NavLinks({ onNavigate, collapsed = false }: NavLinksProps) {
  const pathname = usePathname();
  const { user } = useAuth();
  const visibleNav = synapseNavigation.filter(
    (item) => !item.adminOnly || user?.role === "admin",
  );

  return (
    <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4 scrollbar-thin">
      {visibleNav.map((item) => {
        const isActive = pathname?.startsWith(item.href);
        const itemClass = getAccentClass(item.name, isActive);

        return (
          <Link
            key={item.name}
            href={item.href}
            onClick={onNavigate}
            title={collapsed ? item.name : undefined}
            className={cn(
              "group flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-all duration-200 min-h-[40px] relative",
              itemClass,
              collapsed && "justify-center px-0"
            )}
          >
            <item.icon className="h-4 w-4 shrink-0 transition-transform duration-200 group-hover:scale-110" />
            {!collapsed && <span className="truncate">{item.name}</span>}
            {!collapsed && <BadgeCount name={item.name} />}
            {collapsed && (
              <span className="absolute left-14 z-50 hidden rounded-md bg-zinc-950 px-2 py-1 text-xs font-semibold text-zinc-50 shadow-md group-hover:block whitespace-nowrap">
                {item.name}
              </span>
            )}
          </Link>
        );
      })}
    </nav>
  );
}

export function Sidebar() {
  const { isOpen, close, isCollapsed, toggleCollapse } = useSidebarStore();
  const { user, logout } = useAuth();

  return (
    <>
      {/* Mobile Sidebar (Sheet) */}
      <Sheet open={isOpen} onOpenChange={close}>
        <SheetContent side="left" className="flex h-full w-[260px] flex-col bg-card p-0 text-card-foreground">
          <SheetHeader className="flex h-14 items-center justify-between border-b px-4 flex-row shrink-0">
            <SheetTitle className="flex items-center gap-2 font-bold tracking-tight">
              <Sparkles className="h-5 w-5 text-brand" />
              <span>synapse</span>
            </SheetTitle>
            <SheetClose onClick={close} />
          </SheetHeader>
          <NavLinks onNavigate={close} />
          {user && (
            <div className="border-t p-4 flex flex-col gap-2 shrink-0">
              <div className="flex items-center gap-3">
                <Avatar className="h-9 w-9">
                  {user?.avatar_url && (
                    <AvatarImage src={`/api/users/avatar/${user.id}`} alt={user.email} />
                  )}
                  <AvatarFallback className="bg-brand/10 text-brand text-xs font-bold">
                    {user?.email?.substring(0, 2).toUpperCase() || "U"}
                  </AvatarFallback>
                </Avatar>
                <div className="flex flex-col min-w-0">
                  <span className="text-sm font-semibold truncate leading-tight">
                    {user?.name || (user as any)?.full_name || "User"}
                  </span>
                  <span className="text-xs text-muted-foreground truncate leading-tight">
                    {user?.email}
                  </span>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2 mt-2">
                <Button variant="outline" size="sm" asChild className="h-8 justify-start gap-1 px-2" onClick={close}>
                  <Link href={ROUTES.SYNAPSE_SETTINGS}>
                    <Settings className="h-3.5 w-3.5" />
                    <span>Settings</span>
                  </Link>
                </Button>
                <Button variant="ghost" size="sm" className="h-8 justify-start gap-1 text-rose-500 hover:text-rose-600 hover:bg-rose-500/5 px-2" onClick={() => { logout(); close(); }}>
                  <LogOut className="h-3.5 w-3.5" />
                  <span>Logout</span>
                </Button>
              </div>
            </div>
          )}
        </SheetContent>
      </Sheet>

      {/* Desktop Persistent Sidebar */}
      <aside
        className={cn(
          "hidden lg:flex flex-col h-full bg-card border-r text-card-foreground transition-all duration-300 relative select-none shrink-0",
          isCollapsed ? "w-16" : "w-60"
        )}
      >
        {/* Header with App Logo */}
        <div className="flex h-14 items-center justify-between border-b px-4 shrink-0 overflow-hidden">
          <Link href={ROUTES.SYNAPSE_HOME} className="flex items-center gap-2.5 font-bold tracking-tight">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand/10 text-brand relative glow-hover">
              <Sparkles className="h-4.5 w-4.5 text-brand" />
            </div>
            {!isCollapsed && (
              <span className="font-extrabold text-foreground tracking-tight transition-opacity duration-300">
                synapse
              </span>
            )}
          </Link>
        </div>

        {/* Navigation Links */}
        <NavLinks collapsed={isCollapsed} />

        {/* Footer with User & Controls */}
        <div className="border-t p-3 flex flex-col gap-2 shrink-0 bg-secondary/10">
          {/* User Profile Footer */}
          {user && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  className={cn(
                    "flex items-center gap-3 rounded-lg p-2 text-left hover:bg-secondary/70 transition-all duration-200 min-w-0 w-full group",
                    isCollapsed && "justify-center p-1"
                  )}
                >
                  <Avatar className="h-8 w-8 border shrink-0 transition-transform duration-200 group-hover:scale-105">
                    {user?.avatar_url && (
                      <AvatarImage src={`/api/users/avatar/${user.id}`} alt={user.email} />
                    )}
                    <AvatarFallback className="bg-brand/10 text-brand text-xs font-extrabold">
                      {user?.email?.substring(0, 2).toUpperCase() || "U"}
                    </AvatarFallback>
                  </Avatar>
                  {!isCollapsed && (
                    <div className="flex flex-col min-w-0 flex-1">
                      <span className="text-xs font-semibold truncate leading-tight text-foreground">
                        {user?.name || (user as any)?.full_name || "User"}
                      </span>
                      <span className="text-[10px] text-muted-foreground truncate leading-tight">
                        {user?.email}
                      </span>
                    </div>
                  )}
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-56">
                <DropdownMenuLabel className="font-normal">
                  <div className="flex flex-col space-y-1">
                    <p className="text-sm font-medium leading-none">{user?.name || (user as any)?.full_name || "User"}</p>
                    <p className="text-xs leading-none text-muted-foreground">{user?.email}</p>
                  </div>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem asChild>
                  <Link href={ROUTES.SYNAPSE_SETTINGS} className="cursor-pointer flex items-center gap-2">
                    <Settings className="h-4 w-4" />
                    <span>Settings</span>
                  </Link>
                </DropdownMenuItem>
                {user.role === "admin" && (
                  <DropdownMenuItem asChild>
                    <Link href={ROUTES.SYNAPSE_ADMIN} className="cursor-pointer flex items-center gap-2">
                      <Shield className="h-4 w-4" />
                      <span>Admin Panel</span>
                    </Link>
                  </DropdownMenuItem>
                )}
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={logout} className="text-rose-500 hover:text-rose-600 focus:text-rose-600 focus:bg-rose-500/5 cursor-pointer flex items-center gap-2">
                  <LogOut className="h-4 w-4" />
                  <span>Log out</span>
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}

          {/* Toggle Sidebar Collapse Button */}
          <button
            onClick={toggleCollapse}
            className="flex items-center justify-center h-8 w-full rounded-md border border-zinc-200 dark:border-zinc-800 bg-card hover:bg-secondary/50 text-muted-foreground hover:text-foreground transition-all duration-200"
            title={isCollapsed ? "Expand Sidebar" : "Collapse Sidebar"}
          >
            {isCollapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <div className="flex items-center gap-2 text-xs font-medium">
                <ChevronLeft className="h-4 w-4" />
                <span>Collapse</span>
              </div>
            )}
          </button>
        </div>
      </aside>
    </>
  );
}
