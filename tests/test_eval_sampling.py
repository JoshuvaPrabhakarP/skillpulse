import pytest

from eval.sampling import QUOTAS, assign_split, select_sample


def pool(per_family=100):
    return [dict(job_id=i * 1000 + n, role_family=fam, title=f"{fam} {n}")
            for i, fam in enumerate(QUOTAS) for n in range(per_family)]


def test_quotas_add_up_to_200_and_cover_every_role_family():
    assert sum(QUOTAS.values()) == 200
    assert len(QUOTAS) == 16 and "Other" in QUOTAS


def test_each_family_gets_exactly_its_quota():
    chosen = select_sample(pool(), QUOTAS, seed=7)
    assert len(chosen) == 200
    for fam, quota in QUOTAS.items():
        assert sum(1 for r in chosen if r["role_family"] == fam) == quota


def test_selection_is_reproducible_and_independent_of_input_order():
    a = select_sample(pool(), QUOTAS, seed=7)
    b = select_sample(list(reversed(pool())), QUOTAS, seed=7)
    assert [r["job_id"] for r in a] == [r["job_id"] for r in b]


def test_a_different_seed_gives_a_different_sample():
    a = {r["job_id"] for r in select_sample(pool(), QUOTAS, seed=7)}
    b = {r["job_id"] for r in select_sample(pool(), QUOTAS, seed=8)}
    assert a != b


def test_no_duplicates_and_excluded_ids_are_skipped():
    first = select_sample(pool(), QUOTAS, seed=7)
    skip = {r["job_id"] for r in first[:20]}
    second = select_sample(pool(), QUOTAS, seed=7, exclude=skip)
    ids = [r["job_id"] for r in second]
    assert len(ids) == len(set(ids)) and not skip & set(ids)


def test_a_stratum_that_is_too_small_fails_loudly():
    with pytest.raises(ValueError, match="Data Science"):
        select_sample([r for r in pool() if r["role_family"] != "Data Science"] +
                      [dict(job_id=1, role_family="Data Science", title="x")], QUOTAS, seed=7)


def test_split_is_about_a_quarter_dev_in_every_family_and_stable():
    chosen = select_sample(pool(), QUOTAS, seed=7)
    split = assign_split(chosen)
    assert split == assign_split(list(reversed(chosen)))
    dev = [r for r in chosen if split[r["job_id"]] == "dev"]
    assert len(dev) == 50
    for fam in QUOTAS:
        in_fam = [split[r["job_id"]] for r in chosen if r["role_family"] == fam]
        assert "dev" in in_fam and "test" in in_fam
