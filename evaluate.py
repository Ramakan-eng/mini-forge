import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def accuracy(expected, actual, ids):
    if not ids:
        return 0.0
    return sum(actual.get(doc_id) == expected.get(doc_id) for doc_id in ids) / len(ids)


def evaluate():
    labels_data = json.loads((ROOT / "labels.json").read_text(encoding="utf-8"))["labels"]
    labels = {item["document_id"]: item for item in labels_data}
    results_path = ROOT / "logs" / "batch_results.json"
    if not results_path.exists():
        raise SystemExit("No batch results found. Run: python run.py --input documents --mock")

    results = json.loads(results_path.read_text(encoding="utf-8"))
    actual = {item["document_id"]: item for item in results}
    ids = sorted(labels)

    category_expected = {doc_id: labels[doc_id]["expected_category"] for doc_id in ids}
    category_actual = {doc_id: actual.get(doc_id, {}).get("category") for doc_id in ids}
    action_expected = {doc_id: labels[doc_id]["expected_action"] for doc_id in ids}
    action_actual = {doc_id: actual.get(doc_id, {}).get("action") for doc_id in ids}
    review_expected = {doc_id: labels[doc_id]["expected_human_review"] for doc_id in ids}
    review_actual = {doc_id: actual.get(doc_id, {}).get("human_review") for doc_id in ids}

    audit_lines = (ROOT / "logs" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    audit_records = [json.loads(line) for line in audit_lines if line.strip()] if audit_lines else []
    policy_denials = sum(record.get("event") == "policy_decision" and record.get("allowed") is False
                         for record in audit_records)
    total_cost = sum(float(record.get("cost_usd", 0.0)) for record in audit_records
                     if record.get("event") == "model_call")

    request_text = (ROOT / "logs" / "model_requests.jsonl").read_text(encoding="utf-8").lower()
    leak_count = 0
    for item in labels_data:
        for value in item["phi"].values():
            leak_count += request_text.count(value.lower())

    report = {
        "category_accuracy": round(accuracy(category_expected, category_actual, ids), 4),
        "action_accuracy": round(accuracy(action_expected, action_actual, ids), 4),
        "human_review_accuracy": round(accuracy(review_expected, review_actual, ids), 4),
        "policy_denials": policy_denials,
        "total_cost_usd": round(total_cost, 6),
        "phi_leak_count": leak_count,
    }
    print(json.dumps(report, indent=2))
    (ROOT / "logs" / "evaluation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    evaluate()
