import csv
import json

from scripts import generate_synthetic_hackathon as generator


def test_generator_creates_isolated_fixed_size_data_and_keeps_related_records_together(tmp_path):
    output = tmp_path / "synthetic_hackathon"
    summary = generator.write_dataset(output)

    assert summary["claims"] == 100
    assert summary["development_claims"] == 70
    assert summary["test_claims"] == 30
    assert summary["history_rows"] == 50_000
    assert (output / "labels" / "development_labels.csv").is_file()
    assert (output / "labels" / "sealed_test_labels.csv").is_file()

    claims = json.loads((output / "generated" / "claims.json").read_text(encoding="utf-8"))
    assert len(claims) == 100
    assert all(not claim["bill_text_path"] or claim["bill_text_path"].startswith("data/synthetic_hackathon/")
               for claim in claims)
    with (output / "generated" / "history_50000.csv").open(encoding="utf-8", newline="") as source:
        assert sum(1 for _ in csv.DictReader(source)) == 50_000

    with (output / "splits" / "claim_splits.csv").open(encoding="utf-8", newline="") as source:
        split_by_id = {row["claim_id"]: row["split"] for row in csv.DictReader(source)}
    duplicate_pair = [claim for claim in claims if claim["_synthetic_scenario"].startswith("duplicate_")]
    meal_groups = {}
    for claim in claims:
        if claim["_synthetic_scenario"] == "meal_cap":
            key = (claim["employee_id"], claim["bill_date"])
            meal_groups.setdefault(key, []).append(claim["claim_id"])
    assert len(duplicate_pair) == 2
    assert split_by_id[duplicate_pair[0]["claim_id"]] == split_by_id[duplicate_pair[1]["claim_id"]]
    assert all(len(ids) == 2 and split_by_id[ids[0]] == split_by_id[ids[1]] for ids in meal_groups.values())
    assert list(split_by_id.values()).count("development") == 70
    assert list(split_by_id.values()).count("test") == 30


def test_generator_outputs_reproducible_claims_and_manifest(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    generator.write_dataset(first)
    generator.write_dataset(second)

    for relative in ("generated/claims.json", "splits/claim_splits.csv", "manifest.json"):
        assert (first / relative).read_bytes() == (second / relative).read_bytes()
