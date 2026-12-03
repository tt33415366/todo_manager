from datetime import timedelta

from todo_manager.domain.models import utcnow
from todo_manager.domain.tokens import (
    ensure_owner_token,
    issue_agent_token,
    list_agent_tokens,
    reset_owner_token,
    revoke_agent_token,
    verify_agent_token,
    verify_owner_token,
)


def test_issue_and_verify_agent_token(session):
    row, plaintext = issue_agent_token(session, "claude@laptop")

    assert row.token_hash != plaintext
    assert len(plaintext) >= 40
    assert verify_agent_token(session, plaintext) is row
    assert row.last_used_at is not None
    assert verify_agent_token(session, "wrong") is None
    assert list_agent_tokens(session) == [row]


def test_last_used_at_is_throttled_to_once_a_minute(session):
    row, plaintext = issue_agent_token(session, "claude@laptop")

    verify_agent_token(session, plaintext)
    first = row.last_used_at
    verify_agent_token(session, plaintext)
    assert row.last_used_at == first

    stale = utcnow() - timedelta(minutes=2)
    row.last_used_at = stale
    verify_agent_token(session, plaintext)
    assert row.last_used_at > stale


def test_revoked_agent_token_is_rejected(session):
    row, plaintext = issue_agent_token(session, "codex")

    revoke_agent_token(session, row.id)

    assert row.revoked_at is not None
    assert verify_agent_token(session, plaintext) is None


def test_owner_token_is_created_once_and_can_be_reset(session):
    assert not verify_owner_token(session, "anything")

    first = ensure_owner_token(session)
    assert first is not None
    assert ensure_owner_token(session) is None
    assert verify_owner_token(session, first)

    second = reset_owner_token(session)
    assert not verify_owner_token(session, first)
    assert verify_owner_token(session, second)
