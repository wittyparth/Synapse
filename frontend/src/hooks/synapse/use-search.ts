"use client";

import { useQuery, useMutation } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { apiClient } from "@/lib/api-client";
import { toast } from "sonner";
import { useState } from "react";

export const SEARCH_KEYS = {
  all: ["search"] as const,
  suggestions: (q: string) => [...SEARCH_KEYS.all, "suggestions", q] as const,
  related: (docId: string) => [...SEARCH_KEYS.all, "related", docId] as const,
};

export function useAskQuestion() {
  return useMutation({
    mutationFn: ({ query, useMultiHop }: { query: string; useMultiHop?: boolean }) => {
      return apiClient.post<any>("/v1/search/ask", null, {
        params: {
          query,
          use_multi_hop: useMultiHop ? "true" : "false",
        },
      });
    },
    onError: (error: any) => {
      toast.error(error.message || "Failed to get answer");
    },
  });
}

export function useSearchSuggestions(q: string) {
  return useQuery({
    queryKey: SEARCH_KEYS.suggestions(q),
    queryFn: () => {
      return apiClient.get<any>("/v1/search/suggest", { params: { q } });
    },
    enabled: !!q && q.length > 1,
    staleTime: 60_000,
  });
}

export function useRelatedDocuments(documentId: string, limit: number = 5) {
  return useQuery({
    queryKey: SEARCH_KEYS.related(documentId),
    queryFn: () => {
      return apiClient.post<any>("/v1/search/related", null, {
        params: { document_id: documentId, limit: String(limit) },
      });
    },
    enabled: !!documentId,
    staleTime: 30_000,
  });
}

export function useSearchModels() {
  return useQuery({
    queryKey: [...SEARCH_KEYS.all, "models"],
    queryFn: () => api.listModels(),
    staleTime: 600_000,
  });
}

export function useSearchStream() {
  const [data, setData] = useState<{
    answer: string;
    citations: any[];
    entities: any[];
  } | null>(null);
  const [isPending, setIsPending] = useState(false);
  const [isSuccess, setIsSuccess] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const mutate = async ({ query, mode = "hybrid" }: { query: string; mode?: string }) => {
    setIsPending(true);
    setIsSuccess(false);
    setError(null);
    setData({
      answer: "",
      citations: [],
      entities: [],
    });

    try {
      const response = await fetch("/api/v1/search/ask/stream", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ query, mode }),
      });

      if (!response.ok) {
        throw new Error("Failed to start search stream");
      }

      if (!response.body) {
        throw new Error("No readable stream in response");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      let answer = "";
      let citations: any[] = [];
      let entities: any[] = [];

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;

          // Parse SSE format:
          // event: token
          // data: actual token
          // event: citations
          // data: [...]
          // event: done
          // data: done_obj
          if (trimmed.startsWith("data: ")) {
            const dataStr = trimmed.slice(6).trim();
            if (!dataStr) continue;

            try {
              const parsed = JSON.parse(dataStr);
              // Check if it's formatted like {"type": "token", "data": "..."}
              if (parsed && typeof parsed === "object") {
                if (parsed.type === "token") {
                  answer += parsed.data;
                  setData((prev: any) => ({ ...prev, answer }));
                } else if (parsed.type === "citations") {
                  citations = parsed.data;
                  setData((prev: any) => ({ ...prev, citations }));
                } else if (parsed.type === "done") {
                  answer = parsed.data.answer || answer;
                  citations = parsed.data.citations || citations;
                  entities = parsed.data.entities || entities;
                  setData({ answer, citations, entities });
                }
              } else {
                answer += dataStr;
                setData((prev: any) => ({ ...prev, answer }));
              }
            } catch {
              answer += dataStr;
              setData((prev: any) => ({ ...prev, answer }));
            }
          }
        }
      }
      setIsSuccess(true);
    } catch (err: any) {
      setError(err);
    } finally {
      setIsPending(false);
    }
  };

  return { mutate, data, isPending, isSuccess, error };
}
