# Feature 07: Staleness Detection

## What This Is

Documents and decisions age. A stale architecture doc from 2022 may contradict the actual current system. The Staleness Agent runs periodically, scores every piece of knowledge for freshness, checks for contradictions with newer content, and surfaces stale items for human review.

---

## Staleness Scoring Algorithm

```python
class StalenessScorer:
    """Scores documents/decisions/entities for staleness (0-1, higher = more stale)."""
    
    BASE_WEIGHTS = {
        "age": 0.40,          # How old is it?
        "contradiction": 0.30, # Does newer content contradict it?
        "update_frequency": 0.15, # How often is this topic updated?
        "source_reliability": 0.10, # Is the source still active?
        "access_pattern": 0.05, # Is anyone still reading this?
    }
    
    def score(self, resource: dict, newer_related: list[dict]) -> float:
        age_days = (datetime.now() - resource["updated_at"]).days
        
        # Age component: logarithmic decay (6 months = 0.5, 2 years = 1.0)
        age_score = min(1.0, math.log(age_days + 1, 2) / math.log(730 + 1, 2))
        
        # Contradiction component: how much newer content disagrees
        contradiction_count = sum(1 for n in newer_related if n.get("contradicts", False))
        contradiction_score = min(1.0, contradiction_count / 3.0)
        
        # Combined weighted score
        return (
            self.BASE_WEIGHTS["age"] * age_score +
            self.BASE_WEIGHTS["contradiction"] * contradiction_score
        )
```

## Staleness Agent (Celery Task)

```python
@celery_app.task
def run_staleness_check(org_id: UUID):
    """Nightly task: score all resources for staleness."""
    scorer = StalenessScorer()
    
    # Get all documents older than 90 days
    old_docs = await doc_repo.get_older_than(org_id, days=90)
    
    for doc in old_docs:
        # Find newer documents on same topic
        newer = await doc_repo.get_newer_on_topic(org_id, doc.topics, since=doc.updated_at)
        
        # Score
        staleness_score = scorer.score(doc, newer)
        
        # Thresholds
        if staleness_score >= 0.8:
            status = "auto_archive_candidate"
        elif staleness_score >= 0.6:
            status = "pending_review"
        else:
            continue  # Fresh enough
        
        # Upsert review
        await staleness_repo.upsert(StalenessReview(
            organization_id=org_id,
            resource_type="document",
            resource_id=doc.id,
            resource_title=doc.title,
            age_days=(datetime.now() - doc.updated_at).days,
            staleness_score=staleness_score,
            has_contradiction=scorer._has_contradiction(newer),
            status=status,
        ))
```

## Review Queue

Managers see a prioritized list of stale items:
- **Red (≥0.8)**: Auto-archive candidates — immediate action needed
- **Yellow (≥0.6)**: Needs review — consider archiving or updating
- **Green (<0.6)**: Acceptably fresh

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | /api/v1/staleness/reviews?status=&limit= | List reviews |
| PATCH | /api/v1/staleness/reviews/{id} | Mark reviewed, keep, or archive |
| POST | /api/v1/staleness/trigger-check | Manually trigger staleness run |

---

### OpenCode Delegation Notes
- **ultrabrain**: StalenessScorer algorithm design (weights, logarithmic decay)
- **quick**: StalenessAgent celery task, review queue API, StalenessReview repo
