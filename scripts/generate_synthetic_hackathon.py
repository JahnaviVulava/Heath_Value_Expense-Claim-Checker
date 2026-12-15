"""Generate a new, reproducible synthetic Track A dataset in an isolated tree.

This script never reads the repository's canonical data directory. It writes
only beneath data/synthetic_hackathon and refuses output paths elsewhere.
"""

import argparse
import csv
import json
import random
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "synthetic_hackathon"
CLAIM_SEED = 20261215
HISTORY_SEED = 20261216
SPLIT_SEED = 20261217
CLAIM_COUNT = 100
DEVELOPMENT_COUNT = 70
TEST_COUNT = 30
HISTORY_COUNT = 50_000

AMOUNT_RANGES = {
    "meal": (Decimal("100.00"), Decimal("900.00")),
    "hotel": (Decimal("1800.00"), Decimal("4900.00")),
    "cab": (Decimal("150.00"), Decimal("1400.00")),
    "train": (Decimal("250.00"), Decimal("2400.00")),
}
VENDORS = (
    "Riverside Cafe", "Riverside Café", "Green Leaf Cafe", "Metro Cabs",
    "Cityline Hotel", "Rail Connect", "Northstar Rail", "Bluebird Taxi",
)
CATEGORIES = tuple(AMOUNT_RANGES)


def _money(rng, low, high):
    cents = rng.randint(int(low * 100), int(high * 100))
    return Decimal(cents) / Decimal(100)


def _scenario_plan():
    # Ground-truth classes are assigned from declared test scenarios, not from
    # service predictions. They remain policy-consistency labels, not human
    # adjudications or an independently blind test set.
    scenarios = ["duplicate_original", "duplicate_later"] + ["meal_cap"] * 10
    scenarios += ["valid"] * 31
    scenarios += ["missing_vendor", "missing_invoice", "missing_amount", "missing_purpose"] * 3
    scenarios += ["missing_receipt"] * 4
    scenarios += ["amount_mismatch"] * 8
    scenarios += ["unclear_total"] * 4
    scenarios += ["invalid_travel_range"] * 6
    scenarios += ["hotel_cap"] * 4 + ["cab_cap"] * 4
    scenarios += ["weekend_approval", "stale_submission", "train_upgrade"] * 5
    assert len(scenarios) == CLAIM_COUNT
    return scenarios


def _bill_text(claim, receipt_amount=None, unclear_total=False):
    amount = claim["amount"] if receipt_amount is None else receipt_amount
    lines = [
        claim["vendor"] or "Independent Merchant",
        f"VENDOR: {claim['vendor'] or ''}",
        f"DATE: {claim['bill_date'] or ''}",
        f"INVOICE: {claim['invoice_number'] or ''}",
    ]
    if unclear_total:
        lines += ["Subtotal: 80.00", "Tax: 10.00"]
    else:
        lines += [f"AMOUNT: {amount if amount is not None else Decimal('300.00'):.2f}"]
    lines += ["GSTIN: 27SYNTHETIC1234Z5", "Thank you for your business."]
    return "\n".join(lines) + "\n"


def build_claims(seed=CLAIM_SEED):
    rng = random.Random(seed)
    scenarios = _scenario_plan()
    # Shuffle only the non-related cases; duplicate and same-day groups retain
    # explicit deterministic IDs and are kept together by build_split().
    movable = scenarios[12:]
    rng.shuffle(movable)
    scenarios[12:] = movable
    valid_dates = [date(2026, 11, 16) + timedelta(days=offset) for offset in range(29)
                   if (date(2026, 11, 16) + timedelta(days=offset)).weekday() < 5]
    claims = []
    for number, scenario in enumerate(scenarios, start=1):
        category = CATEGORIES[(number + rng.randrange(len(CATEGORIES))) % len(CATEGORIES)]
        amount = _money(rng, *AMOUNT_RANGES[category])
        employee = f"SYN-EMP-{rng.randrange(1, 31):03d}"
        bill_date = rng.choice(valid_dates)
        vendor = rng.choice(VENDORS)
        invoice = f"SYN-INV-{number:05d}"
        purpose = "Synthetic business travel"
        travel_start, travel_end = bill_date, bill_date + timedelta(days=2)
        manager_reference = None
        train_class = rng.choice(("SL", "CC", "3A")) if category == "train" else None
        receipt_amount = None
        unclear_total = False

        if scenario in {"duplicate_original", "duplicate_later"}:
            vendor, invoice = "Riverside Cafe", "SYN-DUP-0001"
            bill_date = date(2026, 12, 8 if scenario == "duplicate_original" else 9)
            travel_start, travel_end = bill_date, bill_date
            category, amount = "meal", Decimal("420.00")
            employee = "SYN-EMP-DUP"
        elif scenario == "meal_cap":
            # Five two-claim groups; each pair totals ₹1,400. This guarantees
            # both claims in a group violate B8 and must stay in one split.
            pair = (number - 3) // 2
            category, amount = "meal", Decimal("700.00")
            employee = f"SYN-EMP-MEAL-{pair:02d}"
            bill_date = date(2026, 11, 23) + timedelta(days=pair)
            travel_start = travel_end = bill_date
        elif scenario == "missing_vendor":
            vendor = None
        elif scenario == "missing_invoice":
            invoice = ""
        elif scenario == "missing_amount":
            amount = None
        elif scenario == "missing_purpose":
            purpose = None
        elif scenario == "missing_receipt":
            pass
        elif scenario == "amount_mismatch":
            receipt_amount = amount + Decimal("5.00")
        elif scenario == "unclear_total":
            amount = Decimal("90.00")
            unclear_total = True
        elif scenario == "invalid_travel_range":
            travel_start, travel_end = bill_date + timedelta(days=2), bill_date
        elif scenario == "hotel_cap":
            category, amount = "hotel", Decimal("5000.01")
        elif scenario == "cab_cap":
            category, amount = "cab", Decimal("1500.01")
        elif scenario == "weekend_approval":
            category, amount = "hotel", Decimal("800.00")
            bill_date = date(2026, 12, 12)  # Saturday
            travel_start = travel_end = bill_date
        elif scenario == "stale_submission":
            category, amount = "train", Decimal("600.00")
            train_class = "SL"
            bill_date = date(2026, 9, 1)
            travel_start = travel_end = bill_date
        elif scenario == "train_upgrade":
            category, amount, train_class = "train", Decimal("1900.00"), "1A"
            manager_reference = None

        # Bill text is generated only for this claim. Missing receipts have no
        # file and empty/invalid fields are represented exactly as generated.
        claim_id = f"SYN-CLM-{number:04d}"
        claim = {
            "claim_id": claim_id,
            "employee_id": employee,
            "employee_grade": "standard" if number % 4 else "senior",
            "trip_purpose": purpose,
            "travel_start": str(travel_start),
            "travel_end": str(travel_end),
            "vendor": vendor,
            "bill_date": str(bill_date),
            "invoice_number": invoice,
            "amount": float(amount) if amount is not None else None,
            "category": category,
            "bill_text_path": f"data/synthetic_hackathon/generated/bills/{claim_id}.txt"
                if scenario != "missing_receipt" else "",
            "manager_approval_reference": manager_reference,
            "train_class": train_class,
            "_submission_date": "2026-12-15",
            "_synthetic_scenario": scenario,
        }
        claim["_receipt_text"] = _bill_text(claim, receipt_amount, unclear_total)
        claims.append(claim)

    # Ensure the deliberate pairs are date ordered and the meal pairs remain
    # distinct invoice keys for duplicate detection.
    return claims


def build_history(seed=HISTORY_SEED, count=HISTORY_COUNT):
    rng = random.Random(seed)
    begin = date(2024, 1, 1)
    rows = []
    for record_id in range(1, count + 1):
        category = rng.choice(CATEGORIES)
        amount = _money(rng, *AMOUNT_RANGES[category])
        rows.append({
            "history_id": record_id,
            "employee_id": f"SYN-EMP-{rng.randrange(1, 501):03d}",
            "expense_date": str(begin + timedelta(days=rng.randrange(730))),
            "vendor": rng.choice(VENDORS),
            "invoice_number": f"SYN-HIST-{record_id:07d}",
            "amount": f"{amount:.2f}",
            "category": category,
        })
    return rows


def _norm(value):
    return str(value or "").strip(" \t\n\r\v\f").casefold()


def _related_groups(claims):
    parent = list(range(len(claims)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    key_first = {}
    for i, claim in enumerate(claims):
        vendor, invoice = _norm(claim.get("vendor")), _norm(claim.get("invoice_number"))
        keys = []
        if vendor and invoice:
            keys.append(("invoice", vendor, invoice))
        if claim.get("category") == "meal" and claim.get("employee_id") and claim.get("bill_date"):
            keys.append(("meal-day", claim["employee_id"], claim["bill_date"]))
        for key in keys:
            if key in key_first:
                union(i, key_first[key])
            else:
                key_first[key] = i
    groups = defaultdict(list)
    for index, claim in enumerate(claims):
        groups[find(index)].append(claim["claim_id"])
    return list(groups.values())


def build_split(claims, seed=SPLIT_SEED, test_size=TEST_COUNT):
    groups = _related_groups(claims)
    random.Random(seed).shuffle(groups)
    test_ids = set()
    for group in groups:
        if len(test_ids) == test_size:
            break
        if len(test_ids) + len(group) <= test_size:
            test_ids.update(group)
    if len(test_ids) != test_size:
        raise ValueError("Related-record groups cannot produce the requested exact test size.")
    manifest = [
        {"claim_id": claim["claim_id"], "split": "test" if claim["claim_id"] in test_ids else "development"}
        for claim in claims
    ]
    if sum(row["split"] == "development" for row in manifest) != DEVELOPMENT_COUNT:
        raise ValueError("Development split does not contain exactly 70 claims.")
    return manifest


def expected_decision(scenario):
    if scenario in {"valid", "duplicate_original"}:
        return "APPROVE"
    if scenario in {"hotel_cap", "cab_cap", "duplicate_later", "meal_cap"}:
        return "REJECT"
    return "NEEDS_INFO"


def write_dataset(output_dir=DEFAULT_OUTPUT, claim_seed=CLAIM_SEED,
                  history_seed=HISTORY_SEED, split_seed=SPLIT_SEED):
    output = Path(output_dir)
    generated = output / "generated"
    bills = generated / "bills"
    splits = output / "splits"
    labels = output / "labels"
    for directory in (bills, splits, labels):
        directory.mkdir(parents=True, exist_ok=True)
    claims = build_claims(claim_seed)
    history = build_history(history_seed)
    manifest = build_split(claims, split_seed)
    split_by_id = {row["claim_id"]: row["split"] for row in manifest}

    for claim in claims:
        receipt = claim.pop("_receipt_text")
        if claim["bill_text_path"]:
            (bills / f"{claim['claim_id']}.txt").write_text(receipt, encoding="utf-8")

    generated_claims_path = generated / "claims.json"
    generated_history_path = generated / "history_50000.csv"
    generated_claims_path.write_text(json.dumps(claims, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with generated_history_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(history[0]))
        writer.writeheader()
        writer.writerows(history)

    with (splits / "claim_splits.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=("claim_id", "split"))
        writer.writeheader()
        writer.writerows(manifest)

    for split, filename in (("development", "development_labels.csv"), ("test", "sealed_test_labels.csv")):
        with (labels / filename).open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=("claim_id", "decision"))
            writer.writeheader()
            writer.writerows(
                {"claim_id": claim["claim_id"], "decision": expected_decision(claim["_synthetic_scenario"])}
                for claim in claims if split_by_id[claim["claim_id"]] == split
            )

    metadata = {
        "claims": CLAIM_COUNT,
        "development_claims": DEVELOPMENT_COUNT,
        "test_claims": TEST_COUNT,
        "history_rows": HISTORY_COUNT,
        "claim_seed": claim_seed,
        "history_seed": history_seed,
        "split_seed": split_seed,
        "label_method": "scenario-derived policy consistency; not human adjudication or blind holdout",
    }
    (output / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return metadata


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    output = args.output_dir.resolve()
    allowed = DEFAULT_OUTPUT.resolve()
    if output != allowed:
        parser.error("--output-dir must be the isolated data/synthetic_hackathon directory.")
    result = write_dataset(output)
    print("Created isolated synthetic dataset:")
    print(f"  claims={result['claims']}; development={result['development_claims']}; test={result['test_claims']}")
    print(f"  history={result['history_rows']}; seeds={result['claim_seed']}/{result['history_seed']}/{result['split_seed']}")
    print("  test labels are stored separately and are not a blind holdout.")


if __name__ == "__main__":
    main()
