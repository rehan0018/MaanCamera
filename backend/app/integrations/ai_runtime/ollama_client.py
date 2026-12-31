"""Open-source AI runtime integration via Ollama and local models."""

import json
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.core.config import settings
from app.core.resilience import CircuitBreaker

# Shared by all Ollama calls: when the model server is down, skip it instead of waiting out the timeout.
ollama_breaker = CircuitBreaker("ollama", failure_threshold=5, reset_timeout_sec=30.0)


class AIProvider(ABC):
    """Abstract interface for local/pluggable AI model execution."""

    @abstractmethod
    async def generate_structured_output(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        """Generate structured JSON conforming to a specific schema."""
        pass

    @abstractmethod
    async def generate_embedding(self, text: str) -> list[float]:
        """Generate vector embedding for semantic search."""
        pass

    @abstractmethod
    async def summarize_reviews(self, review_texts: list[str]) -> dict[str, Any]:
        """Summarize verified reviews into sentiment themes and key highlights."""
        pass


class OllamaAIProvider(AIProvider):
    """Local Ollama client implementing the open-source AI specification."""

    def __init__(self):
        self.base_url = settings.OLLAMA_BASE_URL
        self.model = settings.OLLAMA_LLM_MODEL
        self.fallback_model = settings.OLLAMA_FALLBACK_MODEL
        self.timeout = settings.AI_TIMEOUT_SECONDS

    async def generate_structured_output(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        system_instruction = (
            "You are the MaanCamera Intelligent Requirement Parser. "
            "Extract structured search constraints from the user's inquiry into valid JSON strictly matching the provided schema. "
            "Never invent details. All currency amounts should be in Indian Rupee paise (1 INR = 100 paise). Output only valid JSON."
        )

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": f"{system_instruction}\nSchema:\n{json.dumps(schema)}"},
                {"role": "user", "content": prompt},
            ],
            "format": "json",
            "stream": False,
            "options": {
                "temperature": 0.1,
            },
        }

        if not ollama_breaker.allow():
            return self._heuristic_fallback_extraction(prompt)
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(f"{self.base_url}/api/chat", json=payload)
                if response.status_code == 200:
                    data = response.json()
                    content = data.get("message", {}).get("content", "{}")
                    parsed = json.loads(content)
                    ollama_breaker.record_success()
                    return parsed
            ollama_breaker.record_failure()
        except Exception:
            # Safe deterministic fallback when Ollama is offline or model is warming up
            ollama_breaker.record_failure()
            return self._heuristic_fallback_extraction(prompt)

        return self._heuristic_fallback_extraction(prompt)

    async def generate_embedding(self, text: str) -> list[float]:
        """Generate 384/512-dim embedding via Ollama /embeddings endpoint."""
        if not ollama_breaker.allow():
            return [0.0] * 512
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                res = await client.post(
                    f"{self.base_url}/api/embeddings",
                    json={"model": "all-minilm", "prompt": text},
                )
                if res.status_code == 200:
                    embedding = res.json().get("embedding", [0.0] * 512)
                    ollama_breaker.record_success()
                    return embedding
            ollama_breaker.record_failure()
        except Exception:
            ollama_breaker.record_failure()
        return [0.0] * 512

    async def summarize_reviews(self, review_texts: list[str]) -> dict[str, Any]:
        """Synthesize multiple customer reviews into positive aspects and constructive feedback."""
        if not review_texts:
            return {"summary": "No verified reviews available yet.", "highlights": []}

        joined_reviews = "\n- ".join(review_texts[:10])
        prompt = (
            f"Synthesize the following verified customer reviews:\n- {joined_reviews}\n\n"
            "Respond in JSON format with keys 'summary' (2 concise sentences) and 'highlights' (list of up to 4 bullet points)."
        )

        if ollama_breaker.allow():
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/api/chat",
                        json={
                            "model": self.model,
                            "messages": [{"role": "user", "content": prompt}],
                            "format": "json",
                            "stream": False,
                        },
                    )
                    if response.status_code == 200:
                        summary = json.loads(response.json().get("message", {}).get("content", "{}"))
                        ollama_breaker.record_success()
                        return summary
                ollama_breaker.record_failure()
            except Exception:
                ollama_breaker.record_failure()

        return {
            "summary": "Automated AI review summary is unavailable; please read verified customer reviews directly.",
            "highlights": [],
        }

    def _heuristic_fallback_extraction(self, prompt: str) -> dict[str, Any]:
        """High-reliability deterministic keyword parser for offline/fallback scenarios."""
        lower = prompt.lower()
        extracted: dict[str, Any] = {
            "categories": [],
            "city": None,
            "style": [],
            "duration_days": 1,
            "budget_max_paise": None,
        }

        # Categories
        if "wedding" in lower or "shaadi" in lower:
            extracted["categories"].append("wedding-photography")
        if "video" in lower or "film" in lower or "cinema" in lower:
            extracted["categories"].append("videography")
        if "drone" in lower or "aerial" in lower:
            extracted["categories"].append("aerial-drone")
        if "fashion" in lower or "lookbook" in lower:
            extracted["categories"].append("fashion-editorial")

        # Cities (Top Indian markets)
        for city in ["pune", "mumbai", "bengaluru", "delhi", "jaipur", "goa", "hyderabad", "chennai"]:
            if city in lower:
                extracted["city"] = city.capitalize()
                break

        # Styles
        if "candid" in lower:
            extracted["style"].append("candid")
        if "cinematic" in lower:
            extracted["style"].append("cinematic")

        # Budget extraction (e.g. 50k, 50,000, 1 lakh)
        if "50k" in lower or "50000" in lower or "50,000" in lower:
            extracted["budget_max_paise"] = 5000000
        elif "1 lakh" in lower or "100000" in lower or "1,00,000" in lower:
            extracted["budget_max_paise"] = 10000000

        # Duration
        if "2 days" in lower or "two days" in lower:
            extracted["duration_days"] = 2

        return extracted


ai_provider = OllamaAIProvider()
