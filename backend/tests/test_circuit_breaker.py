"""Circuit breaker behaviour and its use by the Ollama client."""

import httpx
import pytest

from app.core.resilience import CircuitBreaker
from app.integrations.ai_runtime import ollama_client
from app.integrations.ai_runtime.ollama_client import OllamaAIProvider


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_breaker_opens_after_threshold_then_half_opens_and_closes():
    clock = FakeClock()
    breaker = CircuitBreaker("t", failure_threshold=3, reset_timeout_sec=30, clock=clock)

    for _ in range(2):
        breaker.record_failure()
    assert breaker.allow() is True  # still closed

    breaker.record_failure()  # third failure opens it
    assert breaker.is_open and breaker.allow() is False

    clock.now = 31
    assert breaker.allow() is True  # trial call
    assert breaker.allow() is False  # others wait while the trial runs

    breaker.record_success()
    assert breaker.allow() is True and not breaker.is_open


def test_failed_trial_reopens_breaker():
    clock = FakeClock()
    breaker = CircuitBreaker("t", failure_threshold=1, reset_timeout_sec=10, clock=clock)
    breaker.record_failure()
    clock.now = 11
    assert breaker.allow() is True
    breaker.record_failure()
    assert breaker.allow() is False


@pytest.mark.asyncio
async def test_ollama_calls_are_skipped_once_breaker_is_open(monkeypatch):
    breaker = CircuitBreaker("ollama-test", failure_threshold=2, reset_timeout_sec=60)
    monkeypatch.setattr(ollama_client, "ollama_breaker", breaker)
    attempts: list[int] = []

    class FailingClient:
        def __init__(self, *a, **k): ...
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        async def post(self, *a, **k):
            attempts.append(1)
            raise httpx.ConnectError("down")

    monkeypatch.setattr(ollama_client.httpx, "AsyncClient", FailingClient)
    provider = OllamaAIProvider()

    for _ in range(5):
        result = await provider.generate_structured_output("wedding photographer in Pune", {})
        assert isinstance(result, dict)  # fallback still answers

    assert len(attempts) == 2  # after two failures the remaining three never touch the network
