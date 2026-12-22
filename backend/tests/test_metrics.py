from prometheus_client import generate_latest

from tests.harness import Backend


async def test_metrics_never_name_a_client_case_or_repo(tmp_path):
    backend = Backend(tmp_path)
    case_id = backend.add_case()
    backend.runner.start(case_id)
    await backend.until(case_id, "needs_review")
    output = generate_latest().decode()
    assert "split174_items_total" in output
    row = backend.store.get(case_id).case
    for secret in (case_id, row.invoice.client, "Harbor", row.repo, "PR-4", "8000"):
        assert secret not in output, secret
