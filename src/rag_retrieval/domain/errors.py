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
