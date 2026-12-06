"""Operations exposed by the provider-neutral CRM port (CF-030)."""

from enum import StrEnum


class CrmOperation(StrEnum):
    """The adapter call associated with a result or error."""

    TEST_CONNECTION = "test_connection"
    GET_ACCOUNT_CONTEXT = "get_account_context"
    SEARCH_CONTACT = "search_contact"
    UPSERT_CONTACT = "upsert_contact"
    ASSIGN_OWNER = "assign_owner"
    UPDATE_PIPELINE = "update_pipeline"
    NORMALIZE_WEBHOOK = "normalize_webhook"
