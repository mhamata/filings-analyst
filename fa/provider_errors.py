"""Model-provider failures that no retry can fix.

When OpenAI rejects the configured key (HTTP 401, ``invalid_api_key``) every
question fails the same way until someone replaces the key, so the answer
stream must say who has to act instead of offering a retry. LangGraph, the
retriever's thread pool and wrapper code may re-raise the provider's error
as the cause of their own, so the check follows the chain the way a
traceback prints it.

No LangChain import here: the API's stream service uses this too.
"""
from __future__ import annotations

# A cause chain longer than this is not a wrapped provider error.
_CHAIN_LIMIT = 8


def _next_in_chain(error: BaseException) -> BaseException | None:
    """The exception a traceback would print as this one's cause."""
    if error.__cause__ is not None:
        return error.__cause__
    return None if error.__suppress_context__ else error.__context__


def is_provider_auth_failure(error: BaseException | None) -> bool:
    """True when OpenAI rejected the key itself, here or in the chain.

    Only the SDK's typed ``AuthenticationError`` counts; the provider's
    message is never read, because it quotes part of the key."""
    try:
        from openai import AuthenticationError
    except ImportError:
        return False
    for _ in range(_CHAIN_LIMIT):
        if error is None:
            return False
        if isinstance(error, AuthenticationError):
            return True
        error = _next_in_chain(error)
    return False
