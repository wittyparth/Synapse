/**
 * Application constants.
 */

export const APP_NAME = "synapse";
export const APP_DESCRIPTION = "A FastAPI project";

// API Routes (Next.js internal routes)
export const API_ROUTES = {
  // Auth
  LOGIN: "/auth/login",
  REGISTER: "/auth/register",
  LOGOUT: "/auth/logout",
  REFRESH: "/auth/refresh",
  ME: "/auth/me",

  // Health
  HEALTH: "/health",

  // Users
  USERS: "/users",

  // Chat (AI Agent)
  CHAT: "/chat",
} as const;

// Navigation routes
export const ROUTES = {
  HOME: "/",
  LOGIN: "/login",
  REGISTER: "/register",
  SYNAPSE_HOME: "/synapse/search",
  SYNAPSE_KNOWLEDGE: "/synapse/knowledge",
  SYNAPSE_DECISIONS: "/synapse/decisions",
  SYNAPSE_CONFLICTS: "/synapse/conflicts",
  SYNAPSE_CONNECTORS: "/synapse/connectors",
  SYNAPSE_SEARCH: "/synapse/search",
  SYNAPSE_ANALYTICS: "/synapse/analytics",
  SYNAPSE_ONBOARDING: "/synapse/onboarding",
  SYNAPSE_STALENESS: "/synapse/staleness",
  SYNAPSE_DOCUMENTS: "/synapse/documents",
  SYNAPSE_WEBHOOKS: "/synapse/webhooks",
  SYNAPSE_CONVERSATIONS: "/synapse/conversations",
  SYNAPSE_SETTINGS: "/synapse/settings",
  SYNAPSE_ADMIN: "/synapse/admin",
} as const;

const DEFAULT_BACKEND_URL = "http://localhost:8000";
const DEFAULT_WS_URL = "ws://localhost:8000";

function toWebSocketUrl(url: string): string {
  if (url.startsWith("https://")) {
    return url.replace(/^https:\/\//, "wss://");
  }
  if (url.startsWith("http://")) {
    return url.replace(/^http:\/\//, "ws://");
  }
  return DEFAULT_WS_URL;
}

// Browser-facing backend URL for direct links and streaming connections.
export const BACKEND_URL =
  process.env.NEXT_PUBLIC_API_URL ||
  process.env.NEXT_PUBLIC_BACKEND_URL ||
  DEFAULT_BACKEND_URL;

// WebSocket URL (for chat - direct to backend, use wss:// in production)
export const WS_URL =
  process.env.NEXT_PUBLIC_WS_URL ||
  process.env.NEXT_PUBLIC_BACKEND_WS_URL ||
  toWebSocketUrl(BACKEND_URL);
