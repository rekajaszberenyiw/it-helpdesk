"""Shared test fixtures for the IT Helpdesk workflow."""

from pytest import fixture

from src.memory.short_term import InMemoryShortTermStore
from src.services.approval_service import ApprovalService


@fixture
def short_term_memory():
    return InMemoryShortTermStore(ttl_seconds=3600)


@fixture
def approval_service():
    return ApprovalService()