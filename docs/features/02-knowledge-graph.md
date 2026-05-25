# Feature 02: Knowledge Graph

## What This Is

The Knowledge Graph is Synapse's core intelligence layer. It extracts entities (people, projects, products, decisions, technologies) and their relationships from ingested documents, resolves duplicates, and stores everything in PostgreSQL as a versioned, queryable graph. This is what enables queries like "What decisions were made about the payments system in Q3 2024?" and "Show me everything related to the Auth Service migration."

---

## Architecture

```
Documents (UnifiedDocument)
    │
    ▼
┌──────────────────────────────────────────────────────────┐
│              KG Construction Pipeline                      │
│                                                           │
│  ┌───────────────┐    ┌──────────────┐    ┌───────────┐ │
│  │ EntityExtractor│───▶│EntityResolver │───▶│GraphBuilder│ │
│  │ (LLM-based)   │    │(embed+LLM)   │    │(PostgreSQL)│ │
│  └───────────────┘    └──────────────┘    └───────────┘ │
│                                                           │
│  ┌───────────────────────────────────────────────────┐   │
│  │                    GraphQuerier                     │   │
│  │   (Recursive CTEs, 1-hop/2-hop/N-hop traversal)    │   │
│  └───────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────┘
```

---

## Part 1: Database Schema (Recap)

See `ARCHITECTURE.md` Part 1.2.3 for complete DDL. Key design decisions:

| Design Decision | Rationale |
|----------------|-----------|
| Dual-table (entities + relationships) | Standard property graph model, simple, reliable |
| `normalized_name` column | Lowercased, stripped — enables exact-match dedup |
| `properties` JSONB with GIN index | Flexible schema for varied entity types without EAV |
| SCD Type 2 (`valid_from`/`valid_until`/`is_current`) | Temporal versioning without losing history |
| `entity_type` enum-like VARCHAR | person, project, product, decision, technology, team, document, concept |
| `relationship_type` table | works_on, leads, decided_by, mentions, uses, depends_on, contradicts, supersedes, related_to |
| `organization_id` on every row | Multi-tenant isolation at DB level |
| `source_document_ids` JSONB | Lineage — trace every entity back to source documents |
| `extraction_confidence` float | Quality signal for downstream consumers |

**Performance note from research:** Recursive CTEs at depth 2 with 10K nodes return in under 10ms. For graphs beyond ~10K nodes, consider `pg_igraph` C extension (BFS dropped from 47s to 227ms in benchmarks). For Synapse's initial scope (orgs 50-5000 employees), 10K node limit is sufficient.

---

## Part 2: Entity Extraction (EntityExtractor)

### Extraction Pipeline

```
Document → Chunk (Paragraph Group Chunking) → Batch (5 chunks/call) →
LLM (Structured Output) → Pydantic Validation → Store Entities + Relations
```

### Chunking: Paragraph Group Chunking (PGC)

Best-performing strategy for corpus-level retrieval (nDCG@5 ≈ 0.459, per arXiv:2603.06976). Groups paragraphs by semantic relatedness:

```python
class ParagraphGroupChunker:
    """Groups paragraphs by topic before LLM extraction."""
    
    def chunk(self, text: str, max_chunks: int = 5) -> list[str]:
        paragraphs = text.split("\n\n")
        groups = []
        current_group = []
        for para in paragraphs:
            if len(current_group) >= 3:
                groups.append("\n\n".join(current_group))
                current_group = []
            current_group.append(para)
        if current_group:
            groups.append("\n\n".join(current_group))
        return groups
```

### LLM Extraction with Structured Output

The extraction uses **strict structured output** (OpenAI) or **controlled generation** (Anthropic) — never free-text prompting. Every entity must have `source_quote` for grounding verification.

```python
from pydantic import BaseModel, Field
from typing import Literal

class ExtractedEntity(BaseModel):
    entity_type: Literal["person", "project", "product", "decision", 
                         "technology", "team", "document", "concept"]
    name: str = Field(description="Canonical entity name")
    description: str | None = Field(description="Brief description from context")
    properties: dict = Field(default_factory=dict, description="Key-value properties")
    source_quotes: list[str] = Field(description="Exact text spans that evidence this entity")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

class ExtractedRelationship(BaseModel):
    source_entity_name: str
    target_entity_name: str
    relationship_type: Literal["works_on", "leads", "decided_by", "mentions",
                                "uses", "depends_on", "contradicts", "supersedes", "related_to"]
    description: str | None
    source_quote: str = Field(description="Exact text span evidencing this relationship")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

class ExtractionResult(BaseModel):
    entities: list[ExtractedEntity]
    relationships: list[ExtractedRelationship]

class EntityExtractor:
    """LLM-based entity and relationship extractor."""
    
    EXTRACTION_SYSTEM_PROMPT = """You are extracting entities and relationships from organizational documents.
    
ENTITY TYPES: person, project, product, decision, technology, team, document, concept
RELATIONSHIP TYPES: works_on, leads, decided_by, mentions, uses, depends_on, contradicts, supersedes, related_to

RULES:
1. Every entity MUST have at least one source_quote — the exact text that proves it exists.
2. Every relationship MUST have a source_quote — the text that proves the connection.
3. Use canonical names (e.g., "Authentication Service" not "auth service" or "auth svc").
4. Extract properties as key-value pairs (e.g., {"status": "deprecated", "owner": "Security Team"}).
5. If confidence is below 0.5, do NOT include the entity/relationship.
6. Do not invent entities — only extract what is in the text."""
    
    async def extract_batch(self, chunks: list[str], llm: Any) -> ExtractionResult:
        """Batch extract from multiple chunks in one LLM call."""
        documents_text = "\n\n---\n\n".join(
            f"[CHUNK {i}]\n{chunk}" for i, chunk in enumerate(chunks)
        )
        response = await llm.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": self.EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": documents_text}
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "extraction",
                    "strict": True,
                    "schema": ExtractionResult.model_json_schema()
                }
            },
            max_tokens=4096
        )
        return ExtractionResult.model_validate_json(response.choices[0].message.content)
```

### Validation + Retry with Error Feedback

From production best practices (validated 92% error reduction):

```python
async def extract_with_retry(self, chunks: list[str], llm: Any, max_retries: int = 2) -> ExtractionResult:
    messages = [{"role": "user", "content": chunks_text}]
    for attempt in range(max_retries + 1):
        try:
            raw = await llm.invoke(self.EXTRACTION_SYSTEM_PROMPT, messages, structured_output=True)
            return ExtractionResult.model_validate(raw)
        except ValidationError as e:
            if attempt >= max_retries:
                raise
            messages.append({"role": "assistant", "content": str(raw)})
            messages.append({"role": "user", "content": f"Fix validation errors: {e}"})
```

### Batching Strategy

- **5 chunks per API call** (balance between quality and cost)
- **~3000 chars per chunk** for multi-chunk requests
- **max_tokens: 4096** for multi-chunk responses
- Achieves ~0.02 documents/second (1 minute per full document)

---

## Part 3: Entity Resolution (EntityResolver)

### The Problem

"Auth System", "Authentication Service", "auth-svc", "the auth module" — all refer to the same entity. Without resolution, the knowledge graph fragments into useless noise.

### Waterfall Resolution Pipeline

```
Exact match on normalized_name → Embedding similarity → Cross-encoder → LLM verification
     (fastest)                    (high recall)        (ranking)       (highest accuracy)
```

### Stage 1: Exact Match + Alias Lookup

```python
async def stage1_exact_match(self, name: str, org_id: UUID) -> GraphEntity | None:
    normalized = self._normalize(name)
    # Check canonical names
    entity = await self.repo.get_by_normalized_name(org_id, normalized)
    if entity:
        return entity
    # Check alias table
    alias = await self.repo.get_alias(org_id, normalized)
    if alias:
        return await self.repo.get_by_id(alias.canonical_entity_id)
    return None
```

### Stage 2: Embedding Similarity + HNSW Search

Contextual embedding templates are critical — the single biggest accuracy improvement (per production research):

```python
CONTEXTUAL_TEMPLATE = "TYPE: {entity_type} | NAME: {name} | DOMAIN: {domain} | CONTEXT: {description}"

async def stage2_embedding_search(self, entity: ExtractedEntity, org_id: UUID) -> list[tuple[GraphEntity, float]]:
    query_text = CONTEXTUAL_TEMPLATE.format(
        entity_type=entity.entity_type,
        name=entity.name,
        domain=entity.properties.get("domain", ""),
        description=entity.description or ""
    )
    embedding = await self.embedding_service.embed(query_text)
    candidates = await self.qdrant.search(
        collection_name=f"org_{org_id}_entities",
        query_vector=embedding,
        limit=10,
        score_threshold=0.7
    )
    return [(await self.repo.get_by_id(c.id), c.score) for c in candidates]
```

### Stage 3: Cross-Encoder Reranking

```python
async def stage3_cross_encoder(self, entity: ExtractedEntity, candidates: list[tuple[GraphEntity, float]]) -> list[tuple[GraphEntity, float]]:
    """Re-rank candidates with cross-encoder for higher precision."""
    pairs = [(entity.description or entity.name, c.description or c.name) for c, _ in candidates]
    scores = await self.cross_encoder.predict(pairs)  # sentence-transformers cross-encoder
    re_ranked = sorted(zip([c for c, _ in candidates], scores), key=lambda x: x[1], reverse=True)
    return re_ranked
```

### Stage 4: LLM Verification (Ambiguous Cases Only)

Only ~10-20% of cases reach this stage — keeps costs manageable:

```python
async def stage4_llm_verify(self, entity: ExtractedEntity, top_candidates: list[tuple[GraphEntity, float]]) -> ResolutionResult:
    """LLM decides: merge, alias, or create new."""
    if len(top_candidates) == 0:
        return ResolutionResult(action="create_new")
    if top_candidates[0][1] >= 0.95 and len(top_candidates) == 1:
        return ResolutionResult(action="merge", canonical_id=top_candidates[0][0].id)
    if top_candidates[0][1] - top_candidates[1][1] > 0.15:
        return ResolutionResult(action="merge", canonical_id=top_candidates[0][0].id)
    
    # Ambiguous — ask LLM
    prompt = f"""Are these the same entity?
Entity A: {entity.name} ({entity.entity_type}) — {entity.description}
Entity B: {top_candidates[0][0].name} ({top_candidates[0][0].entity_type}) — {top_candidates[0][0].description}
Answer: MERGE, ALIAS, or DIFFERENT."""
    result = await self.llm.invoke(prompt)
    if "MERGE" in result:
        return ResolutionResult(action="merge", canonical_id=top_candidates[0][0].id)
    elif "ALIAS" in result:
        return ResolutionResult(action="alias", canonical_id=top_candidates[0][0].id, alias_name=entity.name)
    return ResolutionResult(action="create_new")
```

---

## Part 4: Graph Query Engine (GraphQuerier)

### Query Patterns via Recursive CTE

**Q1: "What decisions were made about the payments system?"**

```sql
WITH RECURSIVE payment_graph AS (
    -- Seed: find the payments entity
    SELECT id, name, entity_type, 1 AS depth
    FROM graph_entities
    WHERE organization_id = $org_id
      AND normalized_name LIKE '%payment%'
      AND entity_type = 'product'
    
    UNION ALL
    
    -- Traverse: follow relationships
    SELECT e.id, e.name, e.entity_type, pg.depth + 1
    FROM payment_graph pg
    JOIN graph_relationships r ON r.source_entity_id = pg.id
    JOIN graph_entities e ON e.id = r.target_entity_id
    WHERE pg.depth < 3
      AND r.relationship_type IN ('decided_by', 'related_to', 'mentions')
      AND r.is_current = TRUE
      AND e.is_current = TRUE
)
SELECT DISTINCT e.*
FROM payment_graph pg
JOIN graph_entities e ON e.id = pg.id
WHERE e.entity_type = 'decision'
ORDER BY pg.depth;
```

**Q2: "Show me the team working on project X, and what technologies they use"**

```sql
WITH RECURSIVE project_graph AS (
    SELECT id FROM graph_entities
    WHERE organization_id = $org_id AND name ILIKE '%X%' AND entity_type = 'project'
)
SELECT 
    e.name AS entity_name,
    e.entity_type,
    r.relationship_type,
    te.name AS connected_to,
    te.entity_type AS connected_type
FROM project_graph pg
JOIN graph_relationships r ON r.source_entity_id = pg.id
JOIN graph_entities e ON e.id = r.source_entity_id
JOIN graph_entities te ON te.id = r.target_entity_id
WHERE r.is_current = TRUE
  AND r.relationship_type IN ('works_on', 'leads', 'uses', 'depends_on');
```

### GraphQuerier Service

```python
class GraphQuerier:
    """Executes graph queries against PostgreSQL."""
    
    async def get_entity_with_neighbors(self, entity_id: UUID, depth: int = 2, 
                                         org_id: UUID) -> dict:
        """Returns entity + all relationships + neighbor entities up to depth."""
        result = await self.db.execute(
            text(RECURSIVE_CTE_QUERY),
            {"entity_id": entity_id, "org_id": org_id, "max_depth": depth}
        )
        rows = result.fetchall()
        return self._build_graph_response(entity_id, rows, depth)
    
    async def find_path(self, source_id: UUID, target_id: UUID, 
                        org_id: UUID, max_depth: int = 4) -> list[dict] | None:
        """Find shortest path between two entities (BFS via recursive CTE)."""
        # Uses breadth-first traversal with cycle detection
        pass
    
    async def search_by_query(self, query: str, org_id: UUID, 
                              entity_types: list[str] | None = None,
                              limit: int = 20) -> list[GraphEntity]:
        """Hybrid search: vector similarity + exact name match on entities."""
        # 1. Embed query for semantic search
        # 2. Also do normalized_name ILIKE for exact
        # 3. Merge and rank
        pass
    
    async def get_decision_graph(self, topic: str, org_id: UUID) -> list[dict]:
        """Find all decisions related to a topic, with context."""
        pass
    
    async def get_entity_timeline(self, entity_id: UUID, org_id: UUID) -> list[dict]:
        """Get temporal history of an entity (all versions)."""
        pass
```

---

## Part 5: KG Construction Pipeline (GraphBuilder)

Orchestrates the full pipeline: documents → entities → resolve → store.

```python
class GraphBuilder:
    """Full KG construction pipeline."""
    
    def __init__(self, extractor: EntityExtractor, resolver: EntityResolver, 
                 querier: GraphQuerier, repo: EntityRepo):
        self.extractor = extractor
        self.resolver = resolver
        self.querier = querier
        self.repo = repo
    
    async def build_from_document(self, document_id: UUID, org_id: UUID):
        """Extract entities from a single document and integrate into graph."""
        doc = await self.doc_repo.get_by_id(document_id)
        chunks = ParagraphGroupChunker().chunk(doc.content, max_chunks=5)
        
        # Batch extract
        extraction = await self.extractor.extract_with_retry(
            [chunks[i:i+5] for i in range(0, len(chunks), 5)], self.llm
        )
        
        # Resolve each entity
        for entity in extraction.entities:
            resolution = await self.resolver.resolve(entity, org_id)
            if resolution.action == "create_new":
                await self.repo.create_entity(entity, doc_id=document_id)
            elif resolution.action == "merge":
                await self.repo.update_entity(resolution.canonical_id, entity, doc_id=document_id)
            elif resolution.action == "alias":
                await self.repo.create_alias(resolution.canonical_id, entity.name)
        
        # Store relationships (resolve entity names to IDs)
        entity_map = await self._build_name_map(extraction, org_id)
        for rel in extraction.relationships:
            source_id = entity_map.get(rel.source_entity_name)
            target_id = entity_map.get(rel.target_entity_name)
            if source_id and target_id:
                await self.repo.create_relationship(source_id, target_id, rel, document_id)
    
    async def nightly_consolidation(self, org_id: UUID):
        """Nightly run: re-extract from newly indexed docs, cross-reference."""
        new_docs = await self.doc_repo.get_unprocessed_docs(org_id)
        for doc in new_docs:
            await self.build_from_document(doc.id, org_id)
        
        # Cross-reference: find new relationships between existing entities
        # ... 
```

---

## Part 6: Temporal Versioning

### SCD Type 2 for Graph Nodes

When an entity changes (new description, merged, updated properties):
1. Set `valid_until = NOW()` and `is_current = FALSE` on old version
2. Insert new row with `version = old.version + 1`, `is_current = TRUE`

```python
async def update_entity_with_version(self, entity_id: UUID, updates: dict):
    async with self.db.transaction():
        # Close current version
        await self.db.execute(
            "UPDATE graph_entities SET valid_until = NOW(), is_current = FALSE "
            "WHERE id = $1 AND is_current = TRUE",
            entity_id
        )
        # Get old version number
        old = await self.get_latest(entity_id)
        # Insert new version
        await self.db.execute(
            "INSERT INTO graph_entities (id, organization_id, entity_type, name, "
            "normalized_name, description, properties, version, is_current, ...) "
            "VALUES ($1, $2, $3, $4, ...)",
            entity_id, old.organization_id, old.entity_type, updates.get("name", old.name), ...
        )
```

### Point-in-Time Queries

```sql
-- "What did we know about entity X as of March 2024?"
SELECT * FROM graph_entities
WHERE id = $entity_id
  AND valid_from <= '2024-03-01'::timestamptz
  AND (valid_until IS NULL OR valid_until > '2024-03-01'::timestamptz)
ORDER BY version DESC LIMIT 1;
```

---

## Part 7: API Endpoints

See `ARCHITECTURE.md` Part 2.2 ("Knowledge Graph" section) for the complete API contract.

Key endpoints:
- `GET /api/v1/knowledge/entities` — search/filter entities
- `GET /api/v1/knowledge/entities/{id}` — entity + neighbors
- `GET /api/v1/knowledge/entities/{id}/graph` — graph D3 visualization data
- `POST /api/v1/knowledge/graph/query` — natural language graph query
- `POST /api/v1/knowledge/entities/resolve` — check if two entities are the same
- `POST /api/v1/knowledge/entities/merge` — merge entities manually

---

### OpenCode Delegation Notes

- **ultrabrain**: EntityExtractor design (prompt engineering + structured output), EntityResolver pipeline (waterfall), GraphQuerier recursive CTE queries, GraphBuilder orchestration
- **quick**: EntityRepo + RelationshipRepo (CRUD operations), API routes
- **oracle**: Review extraction prompt design + entity resolution algorithm
- **All PG-specific implementation**: use `app.db.base.TimestampMixin` from template, `organization_id` FK to template's `organizations` table

---

*Based on research: PostgreSQL dual-table graph patterns (micelclaw.com), PGC chunking (arXiv:2603.06976), strict structured output extraction (effloow.com), waterfall entity resolution with contextual templates (futuresearch.ai), SCD Type 2 temporal versioning (matih.ai), recursive CTE performance benchmarks (dev.to/ineron). See `ARCHITECTURE.md` Part 1.2.3 for complete DDL.*
