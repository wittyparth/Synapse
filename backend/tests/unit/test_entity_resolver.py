import pytest
from uuid import uuid4, UUID
from unittest.mock import AsyncMock, MagicMock
from app.services.knowledge_graph.resolver import EntityResolver, ResolutionResult, ResolvableEntity
from app.db.models.entity import GraphEntity, EntityAlias

class MockEntity:
    def __init__(self, name: str, entity_type: str, description: str = "", properties: dict = None):
        self.name = name
        self.entity_type = entity_type
        self.description = description
        self.properties = properties or {}

@pytest.mark.asyncio
async def test_stage1_exact_match_success():
    # Setup mocks
    org_id = uuid4()
    target_id = uuid4()
    
    mock_entity_db = MagicMock(spec=GraphEntity)
    mock_entity_db.id = target_id
    mock_entity_db.name = "John Doe"
    mock_entity_db.entity_type = "person"
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=mock_entity_db)
    
    resolver = EntityResolver(repo=repo)
    entity = MockEntity(name="John Doe", entity_type="person")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "merge"
    assert result.canonical_id == target_id
    assert result.confidence == 1.0

@pytest.mark.asyncio
async def test_stage1_alias_match_success():
    org_id = uuid4()
    target_id = uuid4()
    
    mock_alias = MagicMock(spec=EntityAlias)
    mock_alias.canonical_entity_id = target_id
    
    mock_canonical = MagicMock(spec=GraphEntity)
    mock_canonical.id = target_id
    mock_canonical.name = "Synapse Project"
    mock_canonical.entity_type = "project"
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=mock_alias)
    repo.get_by_id = AsyncMock(return_value=mock_canonical)
    
    resolver = EntityResolver(repo=repo)
    entity = MockEntity(name="Synapse", entity_type="project")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "merge"
    assert result.canonical_id == target_id
    assert result.confidence == 1.0

@pytest.mark.asyncio
async def test_stage1_type_incompatibility():
    # If exact name matches but type is person vs team/organization, they should not merge
    org_id = uuid4()
    target_id = uuid4()
    
    mock_entity_db = MagicMock(spec=GraphEntity)
    mock_entity_db.id = target_id
    mock_entity_db.name = "Engineering"
    mock_entity_db.entity_type = "team"
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=mock_entity_db)
    
    resolver = EntityResolver(repo=repo)
    entity = MockEntity(name="Engineering", entity_type="person") # mismatch
    
    result = await resolver.resolve(entity, org_id)
    # Waterfall falls through because Stage 1 returns None due to incompatibility
    assert result.action == "create_new" # no other stages mock, so it returns create_new

@pytest.mark.asyncio
async def test_stage2_embedding_search_no_candidates():
    org_id = uuid4()
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[]) # no hits
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant)
    entity = MockEntity(name="Unknown", entity_type="concept")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "create_new"
    assert result.confidence == 1.0

@pytest.mark.asyncio
async def test_stage2_embedding_search_and_heuristic_merge():
    org_id = uuid4()
    target_id = uuid4()
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    mock_candidate = MagicMock(spec=GraphEntity)
    mock_candidate.id = target_id
    mock_candidate.name = "My Candidate"
    mock_candidate.entity_type = "concept"
    mock_candidate.is_current = True
    repo.get_by_id = AsyncMock(return_value=mock_candidate)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    mock_hit = MagicMock()
    mock_hit.id = str(target_id)
    mock_hit.score = 0.88 # >= 0.85
    
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[mock_hit])
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant)
    entity = MockEntity(name="My Candidate Alt", entity_type="concept")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "merge"
    assert result.canonical_id == target_id
    assert result.confidence == 0.88

@pytest.mark.asyncio
async def test_stage2_embedding_search_and_heuristic_alias():
    org_id = uuid4()
    target_id = uuid4()
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    mock_candidate = MagicMock(spec=GraphEntity)
    mock_candidate.id = target_id
    mock_candidate.name = "My Candidate"
    mock_candidate.entity_type = "concept"
    mock_candidate.is_current = True
    repo.get_by_id = AsyncMock(return_value=mock_candidate)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    mock_hit = MagicMock()
    mock_hit.id = str(target_id)
    mock_hit.score = 0.75 # 0.70 <= score < 0.85
    
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[mock_hit])
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant)
    entity = MockEntity(name="My Candidate Alt", entity_type="concept")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "alias"
    assert result.canonical_id == target_id
    assert result.alias_name == "My Candidate Alt"
    assert result.confidence == 0.75

@pytest.mark.asyncio
async def test_stage2_type_consistency_exclusion():
    org_id = uuid4()
    target_id = uuid4()
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    # Candidate is a team
    mock_candidate = MagicMock(spec=GraphEntity)
    mock_candidate.id = target_id
    mock_candidate.name = "Design Team"
    mock_candidate.entity_type = "team"
    mock_candidate.is_current = True
    repo.get_by_id = AsyncMock(return_value=mock_candidate)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    mock_hit = MagicMock()
    mock_hit.id = str(target_id)
    mock_hit.score = 0.90
    
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[mock_hit])
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant)
    # Queried entity is a person
    entity = MockEntity(name="Design Team", entity_type="person")
    
    result = await resolver.resolve(entity, org_id)
    # Should not merge or alias, because person and team are incompatible
    assert result.action == "create_new"

@pytest.mark.asyncio
async def test_stage3_cross_encoder_reordering():
    org_id = uuid4()
    cand1_id = uuid4()
    cand2_id = uuid4()
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    mock_cand1 = MagicMock(spec=GraphEntity)
    mock_cand1.id = cand1_id
    mock_cand1.name = "Candidate One"
    mock_cand1.entity_type = "concept"
    mock_cand1.is_current = True
    
    mock_cand2 = MagicMock(spec=GraphEntity)
    mock_cand2.id = cand2_id
    mock_cand2.name = "Candidate Two"
    mock_cand2.entity_type = "concept"
    mock_cand2.is_current = True
    
    def get_by_id_side_effect(entity_id):
        if entity_id == cand1_id:
            return mock_cand1
        if entity_id == cand2_id:
            return mock_cand2
        return None
    repo.get_by_id = AsyncMock(side_effect=get_by_id_side_effect)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    # Qdrant returns candidate 1 then candidate 2
    hit1 = MagicMock()
    hit1.id = str(cand1_id)
    hit1.score = 0.85
    hit2 = MagicMock()
    hit2.id = str(cand2_id)
    hit2.score = 0.80
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[hit1, hit2])
    
    # CrossEncoder scores candidate 2 higher than candidate 1
    cross_encoder = AsyncMock()
    # predict receives [ (entity_desc, cand1_desc), (entity_desc, cand2_desc) ]
    # we return scores: [0.6, 0.9] -> candidate 2 gets score 0.9, candidate 1 gets score 0.6
    cross_encoder.predict = AsyncMock(return_value=[0.6, 0.9])
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant, cross_encoder=cross_encoder)
    entity = MockEntity(name="Query Entity", entity_type="concept")
    
    result = await resolver.resolve(entity, org_id)
    # Since cross_encoder is used and there's no LLM, it uses heuristic decision on top candidate
    # Candidate 2 was reordered to top with score 0.9, which is >= 0.85 (merge)
    assert result.action == "merge"
    assert result.canonical_id == cand2_id
    assert result.confidence == 0.9

@pytest.mark.asyncio
async def test_stage4_llm_verify_merge():
    org_id = uuid4()
    target_id = uuid4()
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    mock_candidate = MagicMock(spec=GraphEntity)
    mock_candidate.id = target_id
    mock_candidate.name = "My Candidate"
    mock_candidate.entity_type = "concept"
    mock_candidate.is_current = True
    repo.get_by_id = AsyncMock(return_value=mock_candidate)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    mock_hit = MagicMock()
    mock_hit.id = str(target_id)
    mock_hit.score = 0.80 # ambiguous score
    
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[mock_hit])
    
    llm = AsyncMock()
    llm.invoke = AsyncMock(return_value="MERGE")
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant, llm=llm)
    entity = MockEntity(name="My Candidate Alt", entity_type="concept")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "merge"
    assert result.canonical_id == target_id
    assert result.confidence == 0.80

@pytest.mark.asyncio
async def test_stage4_llm_verify_alias():
    org_id = uuid4()
    target_id = uuid4()
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    mock_candidate = MagicMock(spec=GraphEntity)
    mock_candidate.id = target_id
    mock_candidate.name = "My Candidate"
    mock_candidate.entity_type = "concept"
    mock_candidate.is_current = True
    repo.get_by_id = AsyncMock(return_value=mock_candidate)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    mock_hit = MagicMock()
    mock_hit.id = str(target_id)
    mock_hit.score = 0.80 # ambiguous
    
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[mock_hit])
    
    llm = AsyncMock()
    llm.invoke = AsyncMock(return_value="ALIAS")
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant, llm=llm)
    entity = MockEntity(name="My Candidate Alt", entity_type="concept")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "alias"
    assert result.canonical_id == target_id
    assert result.alias_name == "My Candidate Alt"
    assert result.confidence == 0.80

@pytest.mark.asyncio
async def test_stage4_llm_verify_different():
    org_id = uuid4()
    target_id = uuid4()
    
    repo = AsyncMock()
    repo.get_by_normalized_name = AsyncMock(return_value=None)
    repo.get_alias = AsyncMock(return_value=None)
    
    mock_candidate = MagicMock(spec=GraphEntity)
    mock_candidate.id = target_id
    mock_candidate.name = "My Candidate"
    mock_candidate.entity_type = "concept"
    mock_candidate.is_current = True
    repo.get_by_id = AsyncMock(return_value=mock_candidate)
    
    embedder = AsyncMock()
    embedder.embed = AsyncMock(return_value=[0.1, 0.2])
    
    mock_hit = MagicMock()
    mock_hit.id = str(target_id)
    mock_hit.score = 0.80
    
    qdrant = AsyncMock()
    qdrant.search = AsyncMock(return_value=[mock_hit])
    
    llm = AsyncMock()
    llm.invoke = AsyncMock(return_value="DIFFERENT")
    
    resolver = EntityResolver(repo=repo, embedder=embedder, qdrant=qdrant, llm=llm)
    entity = MockEntity(name="My Candidate Alt", entity_type="concept")
    
    result = await resolver.resolve(entity, org_id)
    assert result.action == "create_new"
    assert result.confidence == 0.80
