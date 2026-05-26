import pytest
from app.services.agents.staleness import compute_staleness_score

def test_staleness_isolated_factors():
    # Age factor in isolation
    score_fresh = compute_staleness_score(age_days=0)
    score_old = compute_staleness_score(age_days=730)
    assert score_fresh < score_old

    # Contradiction factor in isolation
    score_no_contra = compute_staleness_score(age_days=30, has_contradiction=False)
    score_contra = compute_staleness_score(age_days=30, has_contradiction=True)
    assert score_contra > score_no_contra

    # Update frequency factor (fewer days between expected updates = higher staleness score for same age)
    score_expected_often = compute_staleness_score(age_days=20, update_frequency_days=10)
    score_expected_rarely = compute_staleness_score(age_days=20, update_frequency_days=30)
    assert score_expected_often > score_expected_rarely


    # Source active status
    score_active = compute_staleness_score(age_days=30, source_is_active=True)
    score_inactive = compute_staleness_score(age_days=30, source_is_active=False)
    assert score_inactive > score_active

    # Access count factor
    score_accessed = compute_staleness_score(age_days=30, access_count_30d=100)
    score_unaccessed = compute_staleness_score(age_days=30, access_count_30d=0)
    assert score_unaccessed > score_accessed

@pytest.mark.parametrize(
    "age, contradiction, freq, active, access, expected_min, expected_max",
    [
        (0, False, None, True, 100, 0.0, 0.3),  # completely fresh
        (730, True, 10, False, 0, 0.8, 1.0),    # critical stale
    ]
)
def test_staleness_composite(age, contradiction, freq, active, access, expected_min, expected_max):
    score = compute_staleness_score(
        age_days=age,
        has_contradiction=contradiction,
        update_frequency_days=freq,
        source_is_active=active,
        access_count_30d=access
    )
    assert expected_min <= score <= expected_max
