"""What can go wrong that a caller has to tell apart."""

from enum import Enum


class UnavailableReason(Enum):
    """Why a question cannot be answered now."""

    ALLOWANCE_SPENT = "allowance_spent"
    TEMPORARILY_UNAVAILABLE = "temporarily_unavailable"
    PROVIDER_ERROR = "provider_error"


class AnswerUnavailable(Exception):  # noqa: N818  # the name the proposal approved
    """A model or the vector store could not do its part of an answer."""

    def __init__(self, reason: UnavailableReason) -> None:
        """Take why; the message is the reason and nothing a provider sent."""
        super().__init__(reason.value)
        self.reason = reason


class DocumentRefusal(Enum):
    """Why an uploaded document cannot be used."""

    UNSUPPORTED = "unsupported_document"
    UNREADABLE = "unreadable_document"
    NO_TEXT = "document_without_text"
    TOO_LONG = "document_too_long"


class DocumentRefused(Exception):  # noqa: N818  # as `AnswerUnavailable`
    """An uploaded document cannot be used, whoever sends it again."""

    def __init__(self, reason: DocumentRefusal) -> None:
        """Take why; the message is the reason and nothing the document holds."""
        super().__init__(reason.value)
        self.reason = reason
