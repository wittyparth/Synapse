# Feature 03: Query Reasoning — Hybrid Search & Answer Synthesis

## What This Is

Synapse's query layer answers questions not by simple keyword matching, but by combining **hybrid search** (BM25 + dense vector + Cohere reranking), **multi-hop retrieval** (decomposing complex questions), **knowledge graph traversal** (recursive CTE), and **citation-grounded answer synthesis**. This is the layer that distinguishes Synapse from every other RAG chatbot — it reasons over the knowledge graph, not just a vector index.

Built on: template's existing `RetrievalService` (hybrid search + reranking), `IngestionService`, Qdrant vector store.

---

## Architecture

```
User Query
    │
    ▼
┌──────────────┐
│Intent Classifier│ ← fast/simple/multi-hop/complex
└──────┬───────┘
       │
   ┌───┼───┬──────────┐
   ▼   ▼   ▼          ▼
Simple  Multi-hop  Complex  Graph
RAG    RAG        RAG      Query
   │     │          │        │
   │     ├─Decompose│        │
   │     │→Parallel │        │
   │     │ Retrieves│        │
   │     └─Merge───┘        │
   │       │                │
   └───────┼────────────────┘
           ▼
   ┌──────────────┐
   │Cohere Rerank │ ← rerank-v4.0-pro, top_k=8
   └──────┬───────┘
          ▼
   ┌──────────────┐
   │Answer Synthesize│ ← citation-grounded, with source links
   └──────────────┘
```

---

## Part 1: Hybrid Search Pipeline (3-Stage)

### Stage 1: Dense + Sparse Parallel Retrieval

Uses Qdrant's native `prefetch` API (v1.12+) — a single API call with BM25 + dense vector pre-fetches, fused via Reciprocal Rank Fusion (RRF):

```python
class HybridSearchService:
    """Three-stage hybrid search: BM25 + dense → RRF → Cohere rerank."""

    async def hybrid_search(self, query: str, org_id: UUID, top_k: int = 50, 
                             filters: dict | None = None) -> list[SearchResult]:
        # Build org-scoping filter
        must_filters = [models.FieldCondition(key="org_id", 
                         match=models.MatchValue(value=str(org_id)))]
        if filters:
            for k, v in filters.items():
                must_filters.append(models.FieldCondition(
                    key=k, match=models.MatchValue(value=v)))

        points = await self.qdrant_client.query_points(
            collection_name=f"org_{org_id}_documents",
            prefetch=[
                # Dense: semantic meaning
                models.Prefetch(
                    query=Document(text=query, model="BAAI/bge-large-en-v1.5"),
                    using="dense",
                    limit=top_k,
                ),
                # Sparse: keyword matching via BM25
                models.Prefetch(
                    query=Document(text=query, model="Qdrant/bm25"),
                    using="sparse",
                    limit=top_k,
                ),
            ],
            query=FusionQuery(fusion=Fusion.RRF),
            filter=models.Filter(must=must_filters),
            limit=top_k,
            with_payload=True,
        )
        return [self._point_to_result(p) for p in points.points]
```

### Intent-Aware Weighting

Not all queries are equal. An LLM classifier determines intent, then adjusts RRF weights dynamically:

| Intent | Dense Weight | BM25 Weight | Example Query |
|--------|-------------|-------------|---------------|
| semantic | 0.8 | 0.2 | "What's our deployment philosophy?" |
| keyword_lookup | 0.2 | 0.8 | "JWT_SECRET rotation policy" |
| hybrid | 0.5 | 0.5 | "How does the auth system work?" |
| phrase_match | 0.4 | 0.6 | "exact error message from last incident" |

```python
async def classify_intent(self, query: str) -> str:
    """LLM classifier for query intent."""
    prompt = f"""Classify this query intent: semantic, keyword_lookup, hybrid, or phrase_match.
Query: {query}
Intent:"""
    return await self.llm.invoke(prompt)  # Returns one of the four intents
```

### Stage 2: Cohere Reranking

After RRF fusion returns top 50 candidates, Cohere Rerank re-orders them for maximum relevance:

```python
async def rerank(self, query: str, candidates: list[SearchResult], 
                  top_k: int = 8) -> list[SearchResult]:
    """Cohere Rerank v4.0-Pro re-ranking."""
    if not candidates:
        return []
    
    response = await self.cohere.rerank(
        model="rerank-v4.0-pro",
        query=query,
        documents=[c.content for c in candidates],
        top_n=min(top_k, len(candidates)),
        max_tokens_per_doc=4096,
    )
    return [candidates[r.index] for r in response.results]
```

**Production thresholds:** `top_k=8` for generation, `top_k=50` for retrieval candidates. Reranker scores are normalized [0, 1] — use for ranking, not absolute confidence.

---

## Part 2: Multi-Hop Retrieval

For complex questions requiring information from multiple documents:

**Decompose → Parallel Retrieval → Merge → Rerank → Synthesize**

```python
class MultiHopRetriever:
    """Handles complex multi-step queries."""
    
    async def decompose_and_retrieve(self, query: str, org_id: UUID) -> list[SearchResult]:
        # Step 1: Decompose query
        sub_queries = await self._decompose(query)
        
        # Step 2: Parallel retrieval for each sub-query
        results = await asyncio.gather(*[
            self.hybrid_search.search(q, org_id) for q in sub_queries
        ])
        
        # Step 3: Merge via RRF across all sub-query results
        merged = self._rrf_merge(results)
        
        # Step 4: Rerank merged results
        return await self.reranker.rerank(query, merged[:50], top_k=8)
    
    async def _decompose(self, query: str) -> list[str]:
        """Break complex query into independent sub-questions."""
        prompt = f"""Break this complex question into 2-3 independent sub-questions.
Each sub-question should be answerable from a single document.
Original: {query}
Sub-questions (one per line):"""
        response = await self.llm.invoke(prompt)
        return [q.strip() for q in response.split("\n") if q.strip()]
```

### 3-Way Routing

Route based on estimated complexity:

| Hop Count | Strategy | Use Case |
|-----------|----------|----------|
| ≤ 2 hops | Dense vector only | "What is our deployment process?" |
| 3-5 hops | Decompose + BM25 seed + cross-reference | "Compare Auth v1 to Auth v2 decisions" |
| ≥ 6 hops | Graph DB deep traversal + vector retrieval | "Map all dependencies of the payments system" |

---

## Part 3: Graph-Enhanced Retrieval

When the query involves entities, combine vector search with graph traversal:

```python
async def graph_enhanced_retrieval(self, query: str, org_id: UUID) -> AnswerWithCitations:
    # Step 1: Extract entities from query
    entities = await self.entity_extractor.extract_from_query(query)
    
    # Step 2: Vector search for relevant documents
    vector_results = await self.hybrid_search.search(query, org_id, top_k=30)
    
    # Step 3: Find entities in KG, expand by 1 hop
    graph_entities = []
    for entity_name in entities:
        entity = await self.graph_querier.find_by_name(entity_name, org_id)
        if entity:
            neighbors = await self.graph_querier.get_entity_with_neighbors(entity.id, depth=1, org_id=org_id)
            graph_entities.append(neighbors)
    
    # Step 4: Retrieve documents linked to graph entities
    entity_doc_ids = set()
    for ge in graph_entities:
        for doc_id in ge.get("source_document_ids", []):
            entity_doc_ids.add(doc_id)
    
    # Step 5: Merge vector results + graph-expanded documents
    all_candidates = self._merge_sources(vector_results, entity_doc_ids)
    reranked = await self.reranker.rerank(query, all_candidates, top_k=8)
    
    return await self.synthesize(query, reranked, graph_entities)
```

---

## Part 4: Answer Synthesis

The final stage: generate a grounded, cited answer from the retrieved context.

```python
SYNTHESIS_PROMPT = """You are an organizational knowledge assistant. Answer the question using ONLY the provided context. 

RULES:
1. Begin with a direct, concise answer (1-2 sentences).
2. Follow with supporting details from the context.
3. Every factual claim MUST include a citation: [Source: Document Title]
4. If the context contradicts itself, say so explicitly: "⚠️ Note: The documents contain conflicting information..."
5. If the context is insufficient, say "I don't have enough information to answer this completely."
6. Include relevant entity references from the knowledge graph.

CONTEXT:
{context}

QUESTION: {question}
ANSWER:"""

async def synthesize(self, query: str, documents: list[SearchResult], 
                      graph_entities: list[dict] | None = None) -> AnswerWithCitations:
    """Generate cited answer from retrieved context."""
    
    # Build context string with citations
    context_parts = []
    for i, doc in enumerate(documents):
        source_info = f"[{doc.source_type}] {doc.title} by {doc.author_name} ({doc.source_updated_at:%Y-%m-%d})"
        context_parts.append(f"--- Document {i+1}: {source_info} ---\n{doc.content}\n")
    
    # Add graph entity info if available
    if graph_entities:
        entity_context = "\n".join(
            f"Entity: {e['name']} ({e['entity_type']}): {e.get('description', '')}"
            for e in graph_entities[:5]
        )
        context_parts.insert(0, f"--- Related Knowledge Graph Entities ---\n{entity_context}\n")
    
    context = "\n".join(context_parts)
    
    response = await self.llm.invoke(
        SYNTHESIS_PROMPT.format(context=context, question=query)
    )
    
    return AnswerWithCitations(
        answer=response,
        citations=[{
            "title": doc.title,
            "source_type": doc.source_type,
            "source_id": doc.id,
            "relevance_score": doc.score,
            "excerpt": doc.content[:200] + "..."
        } for doc in documents[:8]],
        entities=graph_entities or []
    )
```

---

## Part 5: Streaming via WebSocket

Builds on template's existing WebSocket streaming from the conversation service:

```python
async def stream_answer(self, query: str, org_id: UUID, websocket: WebSocket):
    """Stream answer generation token by token."""
    documents = await self.retrieve_and_rerank(query, org_id)
    
    await websocket.send_json({
        "type": "retrieval_complete",
        "document_count": len(documents),
        "sources": [{"title": d.title, "type": d.source_type} for d in documents[:5]]
    })
    
    async for token in self.llm.stream(generation_prompt):
        await websocket.send_json({"type": "token", "content": token})
    
    await websocket.send_json({"type": "complete", "citations": [...]})
```

---

## Part 6: Query Analytics

Every query is logged for analytics, quality tracking, and knowledge gap detection:

```python
async def log_query(self, user_id: UUID, org_id: UUID, query: str, 
                     answer: AnswerWithCitations, latency_ms: int):
    """Log query for analytics."""
    await self.repo.create(SearchQueryLog(
        organization_id=org_id,
        user_id=user_id,
        query_text=query,
        result_count=len(answer.citations),
        response_time_ms=latency_ms,
        token_count=answer.token_count,
        has_answer=len(answer.citations) > 0,
    ))
    
    # Detect knowledge gaps: queries with zero results
    if len(answer.citations) == 0:
        await self.analytics_service.record_knowledge_gap(org_id, query, "zero_results")
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | /api/v1/search/ask | Submit question, get answer with citations |
| POST | /api/v1/search/ask/stream | SSE streaming answer generation |
| GET | /api/v1/search/suggest?q= | Query autocomplete suggestions |
| POST | /api/v1/search/related | Find documents related to a given doc |

---

### OpenCode Delegation Notes

- **ultrabrain**: HybridSearchService (Qdrant prefetch + RRF + intent weights), MultiHopRetriever, GraphEnhancer, AnswerSynthesizer
- **quick**: API routes, query logging, suggest endpoint
- Template's `RetrievalService` already has hybrid search + reranker patterns — extend, don't rewrite

---

*Based on research: Qdrant hybrid search with RRF/DBSF fusion (qdrant.tech), Cohere Rerank v4.0 (docs.cohere.com), agentic RAG with LangGraph grader nodes (callsphere.ai), multi-hop decomposition + parallel retrieval (AXIOM Adaptive RAG), intent-aware dynamic weighting (github.com/gururaser), parent-child chunking (atlan.com).*
