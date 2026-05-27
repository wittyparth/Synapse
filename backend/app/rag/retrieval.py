from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from abc import ABC, abstractmethod

from app.core.metrics import rag_retrieval_latency_seconds as METRIC_RETRIEVAL_LATENCY
from app.rag.cache import RAGCache
from app.rag.config import RAGSettings
from app.rag.models import SearchResult
from app.rag.reranker import RerankService
from app.rag.vectorstore import BaseVectorStore

logger = logging.getLogger(__name__)


class BaseRetrievalService(ABC):
    """Abstract base class for retrieval service implementations.

    Defines the interface for querying the vector store and retrieving
    relevant document chunks based on a query.
    """

    @abstractmethod
    async def retrieve(
        self,
        query: str,
        collection_name: str,
        limit: int = 5,
        min_score: float = 0.0,
        filter: str = "",
        use_compression: bool = False,
    ) -> list[SearchResult]:
        """Execute the retrieval pipeline to find relevant chunks.

        Args:
            query: The search query text.
            collection_name: Name of the collection to search in.
            limit: Maximum number of results to return.
            min_score: Minimum similarity score threshold (0.0 to 1.0).
            filter: Optional filter expression for the search.
            use_compression: Whether to compress results using LLM.

        Returns:
            List of SearchResult objects sorted by relevance.
        """
        pass

    @abstractmethod
    async def retrieve_by_document(
        self, query: str, collection_name: str, document_id: str, limit: int = 3
    ) -> list[SearchResult]:
        """Specialized retrieval restricted to a single document.

        Useful for "Chat with this PDF" functionality where results
        should only come from a specific document.

        Args:
            query: The search query text.
            collection_name: Name of the collection to search in.
            document_id: ID of the document to restrict search to.
            limit: Maximum number of results to return.

        Returns:
            List of SearchResult objects from the specified document.
        """
        pass

    @abstractmethod
    async def retrieve_with_parent_context(
        self,
        query: str,
        collection_name: str,
        parent_collection_name: str,
        limit: int = 5,
        min_score: float = 0.0,
        filter: str = "",
        use_reranker: bool = False,
        use_compression: bool = False,
    ) -> list[SearchResult]:
        """Retrieve child chunks, then fetch their parent chunks for context.

        Args:
            query: The search query text.
            collection_name: Name of the child collection to search.
            parent_collection_name: Name of the parent collection.
            limit: Maximum number of results to return.
            min_score: Minimum similarity score threshold.
            filter: Optional filter expression.
            use_reranker: Whether to use reranking.
            use_compression: Whether to compress results using LLM.

        Returns:
            List of SearchResult objects containing parent content.
        """
        pass


class RetrievalService(BaseRetrievalService):
    """High-level retrieval service with multi-stage pipeline.

    Handles query execution against any vector store backend, including
    vector search, hybrid BM25 fusion, score filtering, and reranking.
    """

    def __init__(
        self,
        vector_store: BaseVectorStore,
        settings: RAGSettings,
        rerank_service: RerankService | None = None,
        cache: RAGCache | None = None,
    ):
        """Initialize the Milvus retrieval service.

        Args:
            vector_store: The vector store to query.
            settings: RAG configuration settings.
            rerank_service: Optional reranking service for improved results.
            cache: Optional RAG cache for embedding/search/reranker caching.
        """
        self.store = vector_store
        self.settings = settings
        self.rerank_service = rerank_service
        self.cache = cache
        self._reranker_enabled = rerank_service is not None and rerank_service.is_enabled
        self._hybrid_enabled = settings.enable_hybrid_search

    async def retrieve(
        self,
        query: str,
        collection_name: str,
        limit: int = 5,
        min_score: float = 0.0,
        filter: str = "",
        use_reranker: bool = False,
        dense_weight: float = 0.5,
        bm25_weight: float = 0.5,
        use_compression: bool = False,
        org_id: str = "",
    ) -> list[SearchResult]:
        """Execute the retrieval pipeline: Vector Search + Reranking (optional) + Filtering.

        Args:
            query: The search query text.
            collection_name: Name of the collection to search in.
            limit: Maximum number of results to return.
            min_score: Minimum similarity score threshold (0.0 to 1.0).
            filter: Optional filter expression for the search.
            use_reranker: Whether to use reranking (if configured).
            dense_weight: Dense vector search weight.
            bm25_weight: BM25 sparse search weight.
            use_compression: Whether to compress results using LLM.
            org_id: Organization ID for search result cache key.

        Returns:
            List of SearchResult objects sorted by relevance.
        """
        # Determine if we should actually use reranking
        should_rerank = use_reranker and self._reranker_enabled

        # --- Cache lookup ---
        if self.cache and org_id and self.settings.enable_search_cache:
            cached = await self.cache.get_search_results(
                org_id=org_id, query=query, mode="hybrid" if should_rerank else "vector",
                collection=collection_name,
            )
            if cached is not None:
                logger.info("[RETRIEVAL] Returning %d cached results", len(cached))
                return cached

        # Fetch more results if reranking is enabled (reranker will reduce)
        # We fetch 3x results to give reranker room to pick best ones
        fetch_multiplier = 3 if should_rerank else 2

        logger.info(
            f"[RETRIEVAL] Query: '{query[:50]}...', collection: {collection_name}, "
            f"limit: {limit}, filter: '{filter}', rerank: {should_rerank}"
        )

        start_time = time.time()

        # Step 1: Execute Vector Search via the Vector Store (which does native hybrid if supported)
        raw_results = await self.store.search(
            collection_name=collection_name,
            query=query,
            filter=filter,
            limit=limit * fetch_multiplier,
            dense_weight=dense_weight,
            bm25_weight=bm25_weight,
        )

        search_time = time.time() - start_time
        logger.info(
            f"[RETRIEVAL] Vector search completed in {search_time:.3f}s, "
            f"found {len(raw_results)} results"
        )

        # Log initial results
        for i, r in enumerate(raw_results[:3]):
            logger.debug(
                f"[RETRIEVAL] Initial result #{i + 1}: score={r.score:.4f}, "
                f"content='{r.content[:50]}...'"
            )

        results = raw_results

        # Step 2: Apply reranking if enabled and requested
        if should_rerank and self.rerank_service:
            logger.info("[RETRIEVAL] Applying reranking...")
            rerank_start = time.time()

            # Rerank the results - fetches more initially so reranker can pick best
            results = await self.rerank_service.rerank(
                query=query,
                results=raw_results,
                top_k=limit * 2,  # Get more from reranker before filtering
            )

            rerank_time = time.time() - rerank_start
            logger.info(
                f"[RETRIEVAL] Reranking completed in {rerank_time:.3f}s, "
                f"returned {len(results)} results"
            )
        elif use_reranker and not self._reranker_enabled:
            logger.warning("[RETRIEVAL] Reranking requested but not configured - skipping")

        # Step 3: Post-processing: Filter by score
        # Cosine similarity is higher = better.
        filtered_results = [res for res in results if res.score >= min_score]

        # Step 4: Deduplicate — keep highest-scored result per unique chunk
        seen_keys: set[str] = set()
        deduped_results: list[SearchResult] = []
        for r in filtered_results:
            key = (
                f"{r.parent_doc_id}:{r.metadata.get('chunk_num', '')}"
                if r.parent_doc_id
                else hashlib.md5(r.content.encode()).hexdigest()
            )
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_results.append(r)

        if len(deduped_results) < len(filtered_results):
            logger.info(
                f"[RETRIEVAL] Deduplicated: {len(filtered_results)} -> {len(deduped_results)} results"
            )

        # Log final results
        for i, r in enumerate(deduped_results[:3]):
            logger.debug(
                f"[RETRIEVAL] Final result #{i + 1}: score={r.score:.4f}, "
                f"content='{r.content[:50]}...'"
            )

        # Apply final limit
        final_results = deduped_results[:limit]

        if use_compression:
            logger.info(f"[RETRIEVAL] Compressing retrieval results for query: '{query[:50]}...'")
            final_results = await self.compress_documents(query, final_results)

        total_time = time.time() - start_time
        mode_label = "hybrid" if should_rerank else "vector"
        METRIC_RETRIEVAL_LATENCY.labels(mode=mode_label).observe(total_time)
        logger.info(
            f"[RETRIEVAL] Total retrieval time: {total_time:.3f}s, "
            f"returning {len(final_results)} results"
        )

        # --- Cache store ---
        if self.cache and org_id and self.settings.enable_search_cache and final_results:
            await self.cache.set_search_results(
                org_id=org_id, query=query, mode="hybrid" if should_rerank else "vector",
                collection=collection_name, results=final_results,
            )

        return final_results

    async def retrieve_multi(
        self,
        query: str,
        collection_names: list[str],
        limit: int = 5,
        min_score: float = 0.0,
        use_reranker: bool = False,
    ) -> list[SearchResult]:
        """Search across multiple collections and merge results.

        Searches each collection, merges results, sorts by score.
        """
        all_results: list[SearchResult] = []
        for name in collection_names:
            try:
                results = await self.retrieve(
                    query=query,
                    collection_name=name,
                    limit=limit,
                    min_score=min_score,
                    use_reranker=use_reranker,
                )
                # Tag results with collection name in metadata
                for r in results:
                    r.metadata["collection"] = name
                all_results.extend(results)
            except Exception as e:
                logger.warning(f"[RETRIEVAL] Failed to search collection '{name}': {e}")

        all_results.sort(key=lambda r: r.score, reverse=True)

        # Deduplicate across collections
        seen_keys: set[str] = set()
        deduped: list[SearchResult] = []
        for r in all_results:
            key = (
                f"{r.parent_doc_id}:{r.metadata.get('chunk_num', '')}"
                if r.parent_doc_id
                else hashlib.md5(r.content.encode()).hexdigest()
            )
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(r)

        return deduped[:limit]

    async def retrieve_by_document(
        self,
        query: str,
        collection_name: str,
        document_id: str,
        limit: int = 3,
        use_reranker: bool = False,
    ) -> list[SearchResult]:
        """Specialized retrieval restricted to a single document.

        Useful for "Chat with this PDF" functionality where results
        should only come from a specific document.

        Args:
            query: The search query text.
            collection_name: Name of the collection to search in.
            document_id: ID of the document to restrict search to.
            limit: Maximum number of results to return.
            use_reranker: Whether to use reranking (if configured).

        Returns:
            List of SearchResult objects from the specified document.
        """
        # Sanitize document_id to prevent filter injection
        sanitized_id = document_id.replace('"', "").replace("\\", "")
        filter_expr = f'parent_doc_id == "{sanitized_id}"'
        logger.info(
            f"[RETRIEVAL] Retrieve by document: doc_id={document_id}, "
            f"query='{query[:30]}...', limit={limit}, rerank={use_reranker}"
        )
        return await self.retrieve(
            query=query,
            collection_name=collection_name,
            limit=limit,
            filter=filter_expr,
            use_reranker=use_reranker,
        )

    async def retrieve_with_parent_context(
        self,
        query: str,
        collection_name: str,
        parent_collection_name: str,
        limit: int = 5,
        min_score: float = 0.0,
        filter: str = "",
        use_reranker: bool = False,
        use_compression: bool = False,
    ) -> list[SearchResult]:
        """Retrieve child chunks, then fetch their parent chunks for context."""
        child_results = await self.retrieve(
            query=query,
            collection_name=collection_name,
            limit=limit,
            min_score=min_score,
            filter=filter,
            use_reranker=use_reranker,
        )
        if not child_results:
            return []

        # Extract parent_ids from the child metadata
        parent_ids = []
        for r in child_results:
            pid = r.metadata.get("parent_id")
            if pid:
                parent_ids.append(pid)

        if not parent_ids:
            return child_results

        # Retrieve parent chunks from parent_collection_name
        parent_map = {}
        try:
            if hasattr(self.store, "client"):
                records = await self.store.client.retrieve(
                    collection_name=parent_collection_name,
                    ids=parent_ids,
                    with_payload=True,
                )
                for rec in records:
                    parent_map[str(rec.id)] = rec.payload.get("content", "")
        except Exception as e:
            logger.warning(
                f"[RETRIEVAL] Failed to retrieve parent chunks from "
                f"'{parent_collection_name}': {e}"
            )

        # Map parent content back to results
        final_results = []
        for r in child_results:
            pid = r.metadata.get("parent_id")
            parent_content = parent_map.get(str(pid)) if pid else None
            
            if parent_content:
                # Keep child content in metadata in case it's needed
                r.metadata["child_content"] = r.content
                r.content = parent_content
            final_results.append(r)

        if use_compression:
            logger.info(f"[RETRIEVAL] Compressing parent-context retrieval results for query: '{query[:50]}...'")
            final_results = await self.compress_documents(query, final_results)

        return final_results

    async def compress_documents(
        self,
        query: str,
        results: list[SearchResult],
        llm: object | None = None,
    ) -> list[SearchResult]:
        """Compress retrieved document chunks by extracting only the relevant parts using an LLM.

        If LLM extraction fails or returns NO_RELEVANT_INFO, the chunk is excluded.
        If all chunks are excluded, falls back to the original results.
        """
        if not results:
            return []

        if not llm:
            from app.services.llm import get_default_llm
            try:
                llm = get_default_llm()
            except Exception as e:
                logger.warning(f"Could not get default LLM for contextual compression: {e}")
                return results

        async def compress_one(r: SearchResult) -> SearchResult | None:
            prompt = (
                "You are an information extraction assistant. Your task is to extract ONLY the relevant facts, sentences, or paragraphs "
                "from the provided context that directly help answer the user query. Do not add, explain, or interpret anything.\n\n"
                f"User Query: {query}\n\n"
                f"Context:\n\"\"\"\n{r.content}\n\"\"\"\n\n"
                "Instructions:\n"
                "- Extract only the relevant snippets verbatim or near-verbatim.\n"
                "- If the context does not contain any relevant information to help answer the query, output exactly: NO_RELEVANT_INFO.\n"
                "- Keep your response short and concise.\n\n"
                "Extraction:"
            )
            try:
                extracted = await llm.invoke(prompt)
                extracted = extracted.strip()
                if "NO_RELEVANT_INFO" in extracted or not extracted:
                    return None
                
                # Copy metadata and keep original content
                metadata = r.metadata.copy()
                metadata["original_content"] = r.content
                return SearchResult(
                    content=extracted,
                    score=r.score,
                    metadata=metadata,
                    parent_doc_id=r.parent_doc_id,
                )
            except Exception as exc:
                logger.warning(f"Error compressing chunk: {exc}")
                return r

        tasks = [compress_one(res) for res in results]
        compressed_raw = await asyncio.gather(*tasks)

        compressed_results = [c for c in compressed_raw if c is not None]
        if not compressed_results:
            logger.info("All chunks filtered out by compression, falling back to original results")
            return results

        return compressed_results
