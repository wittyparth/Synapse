import type { LucideIcon } from "lucide-react";
import {
  AlertTriangle,
  BarChart3,
  Cable,
  GitBranch,
  GraduationCap,
  Search,
  Share2,
  FileText,
  Hourglass,
  Webhook,
  MessageSquare,
  Settings,
  Shield,
} from "lucide-react";
import { ROUTES } from "@/lib/constants";

export type AppNavItem = {
  name: string;
  href: string;
  icon: LucideIcon;
  description?: string;
  adminOnly?: boolean;
};

export const synapseNavigation: AppNavItem[] = [
  {
    name: "Search",
    href: ROUTES.SYNAPSE_SEARCH,
    icon: Search,
    description: "Search across indexed knowledge and source material",
  },
  {
    name: "Knowledge Graph",
    href: ROUTES.SYNAPSE_KNOWLEDGE,
    icon: Share2,
    description: "Browse entities and relationships across your workspace",
  },
  {
    name: "Decisions",
    href: ROUTES.SYNAPSE_DECISIONS,
    icon: GitBranch,
    description: "Capture architectural choices and their outcomes",
  },
  {
    name: "Conflicts",
    href: ROUTES.SYNAPSE_CONFLICTS,
    icon: AlertTriangle,
    description: "Review contradictions and resolve knowledge issues",
  },
  {
    name: "Connectors",
    href: ROUTES.SYNAPSE_CONNECTORS,
    icon: Cable,
    description: "Connect external tools and keep knowledge in sync",
  },
  {
    name: "Analytics",
    href: ROUTES.SYNAPSE_ANALYTICS,
    icon: BarChart3,
    description: "Understand usage, coverage, and system health",
  },
  {
    name: "Onboarding",
    href: ROUTES.SYNAPSE_ONBOARDING,
    icon: GraduationCap,
    description: "Guide new teammates through the workspace model",
  },
  {
    name: "Documents",
    href: ROUTES.SYNAPSE_DOCUMENTS,
    icon: FileText,
    description: "Manage document library and RAG knowledge sources",
  },
  {
    name: "Staleness Review",
    href: ROUTES.SYNAPSE_STALENESS,
    icon: Hourglass,
    description: "Review stale or outdated knowledge documents",
  },
  {
    name: "Webhooks",
    href: ROUTES.SYNAPSE_WEBHOOKS,
    icon: Webhook,
    description: "Manage system webhook integrations",
  },
  {
    name: "Conversations",
    href: ROUTES.SYNAPSE_CONVERSATIONS,
    icon: MessageSquare,
    description: "Browse conversation history with the assistant",
  },
  {
    name: "Settings",
    href: ROUTES.SYNAPSE_SETTINGS,
    icon: Settings,
    description: "Manage your user profile and preferences",
  },
  {
    name: "Admin",
    href: ROUTES.SYNAPSE_ADMIN,
    icon: Shield,
    description: "Access system analytics and ratings summary",
    adminOnly: true,
  },
];

