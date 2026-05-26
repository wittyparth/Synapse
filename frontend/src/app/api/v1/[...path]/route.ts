import { NextRequest, NextResponse } from "next/server";
import { backendFetch, BackendApiError } from "@/lib/server-api";

// Generic catch-all proxy for unmatched /api/v1/* routes
// This forwards to the backend for Synapse-specific features
// (knowledge, decisions, conflicts, connectors, search, analytics, onboarding, staleness)

async function handleRequest(request: NextRequest, method: string) {
  try {
    // Pass the full path to the backend (which is mounted at /api/v1)
    // e.g., /api/v1/knowledge/entities/abc → backend: /api/v1/knowledge/entities/abc
    const url = new URL(request.url);
    const pathSegments = url.pathname;
    const searchParams = url.searchParams.toString();
    const backendPath = searchParams ? `${pathSegments}?${searchParams}` : pathSegments;

    // Forward auth header from the incoming request
    const headers: Record<string, string> = {};
    const authHeader = request.headers.get("authorization");
    if (authHeader) {
      headers["Authorization"] = authHeader;
    }
    const accessToken = request.cookies.get("access_token")?.value;
    if (accessToken) {
      headers["Authorization"] = `Bearer ${accessToken}`;
    }

    // Forward org header
    const orgId = request.headers.get("x-organization-id");
    if (orgId) {
      headers["X-Organization-Id"] = orgId;
    }

    // Forward content type
    const contentType = request.headers.get("content-type");
    if (contentType) {
      headers["Content-Type"] = contentType;
    }

    let body: BodyInit | undefined;
    if (method !== "GET" && method !== "HEAD") {
      body = await request.text();
    }

    const BACKEND_URL = process.env.BACKEND_URL || "http://localhost:8000";
    const isStream = url.pathname.includes("/stream") || request.headers.get("accept") === "text/event-stream";

    if (isStream) {
      const backendUrl = `${BACKEND_URL}${backendPath}`;
      const response = await fetch(backendUrl, {
        method,
        headers,
        body: body || undefined,
      });

      if (!response.ok) {
        let errorData;
        try {
          errorData = await response.json();
        } catch {
          errorData = null;
        }
        return NextResponse.json(
          { detail: errorData?.detail || "Streaming request failed" },
          { status: response.status },
        );
      }

      return new Response(response.body, {
        headers: {
          "Content-Type": response.headers.get("content-type") || "text/event-stream",
          "Cache-Control": "no-cache, no-transform",
          "Connection": "keep-alive",
        },
      });
    }

    const data = await backendFetch(backendPath, {
      method,
      headers,
      body: body || undefined,
    });

    return NextResponse.json(data);
  } catch (error) {
    if (error instanceof BackendApiError) {
      return NextResponse.json(
        { detail: error.message || "Backend request failed" },
        { status: error.status },
      );
    }
    return NextResponse.json({ detail: "Internal server error" }, { status: 500 });
  }
}

export async function GET(request: NextRequest) {
  return handleRequest(request, "GET");
}

export async function POST(request: NextRequest) {
  return handleRequest(request, "POST");
}

export async function PUT(request: NextRequest) {
  return handleRequest(request, "PUT");
}

export async function PATCH(request: NextRequest) {
  return handleRequest(request, "PATCH");
}

export async function DELETE(request: NextRequest) {
  return handleRequest(request, "DELETE");
}
