"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { ROUTES } from "@/lib/constants";
import {
  LayoutDashboard,
  MessageSquare,
  Database,
  UserCircle,
  Share2,
  GitBranch,
  AlertTriangle,
  Cable,
  Search,
  BarChart3,
  GraduationCap,
} from "lucide-react";
import { useSidebarStore } from "@/stores";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetClose } from "@/components/ui";

const navigation = [
  { name: "Dashboard", href: ROUTES.DASHBOARD, icon: LayoutDashboard },
  { name: "Chat", href: ROUTES.CHAT, icon: MessageSquare },
  { name: "Knowledge Base", href: ROUTES.RAG, icon: Database },
  { name: "Profile", href: ROUTES.PROFILE, icon: UserCircle },
];

const synapseNavigation = [
  { name: "Knowledge Graph", href: ROUTES.SYNAPSE_KNOWLEDGE, icon: Share2 },
  { name: "Decisions", href: ROUTES.SYNAPSE_DECISIONS, icon: GitBranch },
  { name: "Conflicts", href: ROUTES.SYNAPSE_CONFLICTS, icon: AlertTriangle },
  { name: "Connectors", href: ROUTES.SYNAPSE_CONNECTORS, icon: Cable },
  { name: "Search", href: ROUTES.SYNAPSE_SEARCH, icon: Search },
  { name: "Analytics", href: ROUTES.SYNAPSE_ANALYTICS, icon: BarChart3 },
  { name: "Onboarding", href: ROUTES.SYNAPSE_ONBOARDING, icon: GraduationCap },
];

function NavLinks({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();

  const navItem = (item: { name: string; href: string; icon: React.ComponentType<{ className?: string }> }) => {
    const isActive = pathname === item.href;
    return (
      <Link
        key={item.name}
        href={item.href}
        onClick={onNavigate}
        className={cn(
          "flex items-center gap-3 rounded-lg px-3 py-3 text-sm font-medium transition-colors",
          "min-h-[44px]",
          isActive
            ? "bg-secondary text-secondary-foreground"
            : "text-muted-foreground hover:bg-secondary/50 hover:text-secondary-foreground",
        )}
      >
        <item.icon className="h-5 w-5" />
        {item.name}
      </Link>
    );
  };

  return (
    <nav className="flex-1 space-y-1 overflow-y-auto p-4">
      {navigation.map(navItem)}
      <div className="my-2 border-t" />
      <p className="px-3 pt-2 pb-1 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
        Synapse
      </p>
      {synapseNavigation.map(navItem)}
    </nav>
  );
}

export function Sidebar() {
  const { isOpen, close } = useSidebarStore();

  return (
    <Sheet open={isOpen} onOpenChange={close}>
      <SheetContent side="left" className="w-72 p-0">
        <SheetHeader className="h-14 px-4">
          <SheetTitle>{"synapse"}</SheetTitle>
          <SheetClose onClick={close} />
        </SheetHeader>
        <NavLinks onNavigate={close} />
      </SheetContent>
    </Sheet>
  );
}
