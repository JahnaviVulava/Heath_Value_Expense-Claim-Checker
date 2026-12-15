from scripts.evaluate_rag import precision_recall_at_k


def test_precision_recall_at_k_handles_hits_and_empty_relevance():
    precision, recall = precision_recall_at_k({"a", "b"}, ["a", "x", "b"], 2)
    assert precision == 0.5 and recall == 0.5
    assert precision_recall_at_k(set(), ["a"], 5) == (0.0, 0.0)
