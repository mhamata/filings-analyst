"""Provider failures as the OpenAI SDK raises them, built offline: no
network, no credentials, no paid calls."""
import httpx
import openai

# The real 401 message quotes the rejected key's last four characters. Tests
# assert this tail never reaches a frame, a card or a log line.
KEY_TAIL = "Q7zk"


def rejected_key_error() -> openai.AuthenticationError:
    """What the SDK raises when OpenAI answers 401 ``invalid_api_key``."""
    request = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    return openai.AuthenticationError(
        f"Error code: 401 - Incorrect API key provided: sk-proj-****{KEY_TAIL}.",
        response=httpx.Response(401, request=request),
        body={"error": {"code": "invalid_api_key", "type": "invalid_request_error"}})


def provider_outage_error() -> openai.InternalServerError:
    """A provider 500: transient, so a retry can help."""
    request = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    return openai.InternalServerError(
        "Error code: 500 - The server had an error.",
        response=httpx.Response(500, request=request), body=None)
