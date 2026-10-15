"""Unit tests for email client and service."""

import pytest

from src.api.models.email import EmailLabel, EmailPriority


@pytest.mark.asyncio
async def test_fetch_inbox(email_client):
    emails = await email_client.fetch_inbox(limit=10)
    assert len(emails) > 0
    assert len(emails) <= 10


@pytest.mark.asyncio
async def test_get_email(email_client):
    email = await email_client.get_email("msg-001")
    assert email is not None
    assert email.id == "msg-001"
    assert email.subject == "Q3 Budget Review - Action Needed"


@pytest.mark.asyncio
async def test_get_email_not_found(email_client):
    email = await email_client.get_email("nonexistent")
    assert email is None


@pytest.mark.asyncio
async def test_get_thread(email_client):
    thread = await email_client.get_thread("thread-001")
    assert thread is not None
    assert len(thread.messages) == 2
    assert thread.participant_count == 3


@pytest.mark.asyncio
async def test_apply_labels(email_client):
    success = await email_client.apply_labels("msg-001", [EmailLabel.ACTION_REQUIRED])
    assert success is True
    email = await email_client.get_email("msg-001")
    assert EmailLabel.ACTION_REQUIRED in email.labels


@pytest.mark.asyncio
async def test_set_priority(email_client):
    success = await email_client.set_priority("msg-001", EmailPriority.HIGH)
    assert success is True
    email = await email_client.get_email("msg-001")
    assert email.priority == EmailPriority.HIGH


@pytest.mark.asyncio
async def test_reply_to_email(email_client):
    reply_id = await email_client.reply_to_email("msg-001", "Thank you for the update.")
    assert reply_id is not None
    assert reply_id.startswith("msg-")


@pytest.mark.asyncio
async def test_mark_read(email_client):
    await email_client.mark_read("msg-001")
    email = await email_client.get_email("msg-001")
    assert email.is_read is True
