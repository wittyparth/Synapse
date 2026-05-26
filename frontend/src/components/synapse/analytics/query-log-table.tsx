"use client";

import React from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { DataTable, Column } from "../shared/data-table";
import { Badge } from "@/components/ui/badge";
import { MessageSquare, CheckCircle, XCircle } from "lucide-react";

interface QueryLogItem {
  query_text: string;
  result_count: number;
  created_at: string;
}

interface QueryLogTableProps {
  queries: QueryLogItem[];
  isLoading: boolean;
}

export function QueryLogTable({ queries }: QueryLogTableProps) {
  const columns: Column<QueryLogItem>[] = [
    {
      key: "query_text",
      header: "Search Query",
      sortable: true,
      className: "font-medium text-foreground w-[60%]",
      render: (item) => (
        <div className="flex items-center gap-2">
          <MessageSquare className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
          <span className="truncate max-w-[400px]" title={item.query_text}>
            {item.query_text}
          </span>
        </div>
      ),
    },
    {
      key: "result_count",
      header: "Status",
      sortable: true,
      className: "w-[20%]",
      render: (item) => {
        const isAnswered = item.result_count > 0;
        return (
          <Badge
            variant="outline"
            className={cn(
              "gap-1 border px-2 py-0.5 rounded text-[10px] font-bold uppercase",
              isAnswered
                ? "border-emerald-500/30 text-emerald-600 bg-emerald-500/5 dark:text-emerald-400"
                : "border-rose-500/30 text-rose-600 bg-rose-500/5 dark:text-rose-400"
            )}
          >
            {isAnswered ? (
              <>
                <CheckCircle className="h-3 w-3" />
                <span>Answered</span>
              </>
            ) : (
              <>
                <XCircle className="h-3 w-3" />
                <span>Unresolved</span>
              </>
            )}
          </Badge>
        );
      },
    },
    {
      key: "created_at",
      header: "Timestamp",
      sortable: true,
      className: "text-muted-foreground text-xs w-[20%]",
      render: (item) => {
        return new Date(item.created_at).toLocaleString([], {
          month: "short",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
        });
      },
    },
  ];

  return (
    <Card className="border bg-card text-card-foreground select-none animate-fade-in-up">
      <CardHeader className="p-5 pb-3">
        <CardTitle className="text-sm font-bold text-foreground">Recent Query Activity</CardTitle>
        <CardDescription className="text-xs text-muted-foreground mt-0.5">
          Real-time stream of natural language questions queried by team members.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-5 pt-0">
        <DataTable
          columns={columns}
          data={queries}
          emptyTitle="No recent queries logged"
          emptyDescription="Queries will appear here in real-time as users ask questions."
          pageSize={5}
        />
      </CardContent>
    </Card>
  );
}

// Simple internal helper class-names merger
function cn(...classes: any[]) {
  return classes.filter(Boolean).join(" ");
}
