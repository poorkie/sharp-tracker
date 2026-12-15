import pytest


@pytest.fixture(autouse=True)
def _any_book(monkeypatch):
    """Scorer tests price picks at any US book unless a test sets MY_BOOKS itself."""
    from sharp import scorers
    monkeypatch.setattr(scorers, "MY_BOOKS", set())
