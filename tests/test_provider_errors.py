"""A rejected model key is recognised wherever it surfaces in the chain, and
nothing else is mistaken for one."""
from fa.provider_errors import is_provider_auth_failure
from tests.provider_helpers import provider_outage_error, rejected_key_error


def test_recognises_the_sdks_rejected_key_error():
    assert is_provider_auth_failure(rejected_key_error())


def test_recognises_a_rejected_key_wrapped_as_another_errors_cause():
    wrapper = RuntimeError("retrieval failed")
    wrapper.__cause__ = rejected_key_error()

    assert is_provider_auth_failure(wrapper)


def test_recognises_a_rejected_key_raised_while_handling_it():
    try:
        try:
            raise rejected_key_error()
        except Exception:
            raise ValueError("fallback failed")
    except ValueError as error:
        assert is_provider_auth_failure(error)


def test_ignores_a_context_the_wrapper_suppressed():
    try:
        try:
            raise rejected_key_error()
        except Exception:
            raise ValueError("unrelated") from None
    except ValueError as error:
        assert not is_provider_auth_failure(error)


def test_a_provider_outage_is_not_a_rejected_key():
    assert not is_provider_auth_failure(provider_outage_error())


def test_an_ordinary_failure_is_not_a_rejected_key():
    assert not is_provider_auth_failure(RuntimeError("model failed"))


def test_a_cyclic_chain_ends_without_a_match():
    first, second = RuntimeError("first"), RuntimeError("second")
    first.__cause__, second.__cause__ = second, first

    assert not is_provider_auth_failure(first)


def test_no_error_is_not_a_rejected_key():
    assert not is_provider_auth_failure(None)
