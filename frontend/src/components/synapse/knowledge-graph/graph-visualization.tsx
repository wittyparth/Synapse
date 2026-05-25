"use client";

import { useMemo, useCallback, useEffect, useRef, useState } from "react";
import {
  ReactFlow,
  Controls,
  Background,
  useNodesState,
  useEdgesState,
  MarkerType,
  type Node,
  type Edge,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { cn } from "@/lib/utils";
import type { KnowledgeEntity, EntityRelationship } from "@/types";

// ── Force-directed layout ──────────────────────────────────────────────

function layoutGraph(
  entities: KnowledgeEntity[],
  relationships: EntityRelationship[],
  width: number,
  height: number,
): Map<string, { x: number; y: number }> {
  const cx = width / 2;
  const cy = height / 2;
  const radius = Math.min(width, height) * 0.35;
  const angleStep = (2 * Math.PI) / Math.max(entities.length, 1);
  const placed = new Map<string, { x: number; y: number }>();

  entities.forEach((entity, i) => {
    const angle = angleStep * i - Math.PI / 2;
    const r = radius * (0.7 + Math.random() * 0.3);
    placed.set(entity.id, {
      x: cx + r * Math.cos(angle),
      y: cy + r * Math.sin(angle),
    });
  });

  for (let iter = 0; iter < 8; iter++) {
    for (const rel of relationships) {
      const a = placed.get(rel.source_entity_id);
      const b = placed.get(rel.target_entity_id);
      if (!a || !b) continue;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.sqrt(dx * dx + dy * dy);
      if (dist > 10) {
        const pull = 0.12;
        a.x += dx * pull;
        a.y += dy * pull;
        b.x -= dx * pull;
        b.y -= dy * pull;
      }
    }
  }

  return placed;
}

// ── Entity colors ──────────────────────────────────────────────────────

const entityColors: Record<string, string> = {
  person: "#3b82f6",
  project: "#22c55e",
  technology: "#a855f7",
  decision: "#f59e0b",
  document: "#64748b",
  system: "#e11d48",
  organization: "#06b6d4",
  concept: "#8b5cf6",
  event: "#f97316",
  tool: "#14b8a6",
};

function getEntityColor(entityType: string): string {
  return entityColors[entityType] || "#6b7280";
}

// ── Custom node component ──────────────────────────────────────────────

function KnowledgeNode({ data }: NodeProps) {
  const color = data.color as string;
  return (
    <div
      className="flex cursor-pointer items-center gap-2 rounded-full border-2 bg-card px-3 py-1.5 shadow-md transition-shadow hover:shadow-lg"
      style={{ borderColor: color }}
    >
      <div
        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-[11px] font-bold text-white"
        style={{ backgroundColor: color }}
      >
        {(data.label as string).charAt(0).toUpperCase()}
      </div>
      <div className="flex flex-col leading-tight">
        <span className="text-sm font-medium">{data.label as string}</span>
        <span className="text-[10px] capitalize text-muted-foreground">
          {data.entityType as string}
        </span>
      </div>
    </div>
  );
}

const nodeTypes = { knowledgeNode: KnowledgeNode };

// ── Main component ─────────────────────────────────────────────────────

interface GraphVisualizationProps {
  entities: KnowledgeEntity[];
  relationships: EntityRelationship[];
  onEntityClick?: (entityId: string) => void;
  className?: string;
}

export function GraphVisualization({
  entities,
  relationships,
  onEntityClick,
  className,
}: GraphVisualizationProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [dimensions, setDimensions] = useState({ width: 800, height: 500 });

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const updateSize = () => {
      setDimensions({ width: el.clientWidth, height: el.clientHeight });
    };
    updateSize();
    const observer = new ResizeObserver(updateSize);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const positions = useMemo(
    () => layoutGraph(entities, relationships, dimensions.width, dimensions.height),
    [entities, relationships, dimensions],
  );

  const initialNodes: Node[] = useMemo(
    () =>
      entities.map((entity) => ({
        id: entity.id,
        type: "knowledgeNode",
        position: positions.get(entity.id) || { x: Math.random() * 500, y: Math.random() * 500 },
        data: {
          label: entity.name,
          entityType: entity.entity_type,
          color: getEntityColor(entity.entity_type),
        },
      })),
    [entities, positions],
  );

  const initialEdges: Edge[] = useMemo(
    () =>
      relationships
        .filter((r) => r.source_entity_id && r.target_entity_id)
        .map((rel) => ({
          id: rel.id,
          source: rel.source_entity_id,
          target: rel.target_entity_id,
          label: rel.relationship_type,
          type: "smoothstep",
          animated: true,
          style: { stroke: "#94a3b8", strokeWidth: 1.5 },
          markerEnd: { type: MarkerType.ArrowClosed, color: "#94a3b8" },
          labelStyle: { fontSize: 10, fontWeight: 500, fill: "#64748b" },
        })),
    [relationships],
  );

  const [nodes, setNodes, onNodesChange] = useNodesState(initialNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(initialEdges);

  useEffect(() => {
    setNodes(initialNodes);
    setEdges(initialEdges);
  }, [initialNodes, initialEdges, setNodes, setEdges]);

  const onNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      onEntityClick?.(node.id);
    },
    [onEntityClick],
  );

  return (
    <div ref={containerRef} className={cn("h-full min-h-[400px] w-full", className)}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        nodeTypes={nodeTypes}
        onNodeClick={onNodeClick}
        fitView
        attributionPosition="bottom-left"
        proOptions={{ hideAttribution: true }}
        minZoom={0.3}
        maxZoom={2.5}
      >
        <Controls showInteractive={false} />
        <Background color="#94a3b8" gap={20} size={1} />
      </ReactFlow>
    </div>
  );
}
