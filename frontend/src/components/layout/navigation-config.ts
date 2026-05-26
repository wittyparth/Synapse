import type { LucideIcon } from "lucide-react";
import {
  AlertTriangle,
  BarChart3,
  Cable,
  GitBranch,
  GraduationCap,
  Search,
  Share2,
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
];
