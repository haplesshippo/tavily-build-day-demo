from src import budget


def test_cap_counts_down_and_stops(monkeypatch):
    monkeypatch.setenv("LIVE_LOOKUP_LIMIT", "2")
    budget.reset()
    assert budget.remaining() == 2
    assert budget.take() and budget.take()
    assert not budget.take()
    assert budget.remaining() == 0
    budget.reset()


def test_zero_turns_paid_calls_off(monkeypatch):
    monkeypatch.setenv("LIVE_LOOKUP_LIMIT", "0")
    budget.reset()
    assert not budget.take()


def test_bad_value_uses_default(monkeypatch):
    monkeypatch.setenv("LIVE_LOOKUP_LIMIT", "lots")
    budget.reset()
    assert budget.limit() == budget.DEFAULT_LIMIT
