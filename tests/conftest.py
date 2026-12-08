import pytest

from piravel_validation import MemoryPresenceVerifier, Validator

USERS = [
    {"id": 1, "email": "ada@example.com", "role": "admin", "deleted_at": None},
    {"id": 2, "email": "grace@example.com", "role": "member", "deleted_at": None},
    {"id": 3, "email": "linus@example.com", "role": "member", "deleted_at": "2026-01-01"},
]


@pytest.fixture
def memoryVerifier():
    previous = Validator.presenceVerifier
    Validator.usePresenceVerifier(MemoryPresenceVerifier({"users": USERS}))
    yield Validator.presenceVerifier
    Validator.presenceVerifier = previous


@pytest.fixture
def noVerifier():
    previous = Validator.presenceVerifier
    Validator.presenceVerifier = None
    yield
    Validator.presenceVerifier = previous
