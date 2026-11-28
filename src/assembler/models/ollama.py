"""Ollama provider: local models over Ollama's HTTP API.

Structured output uses Ollama's `format` parameter, which constrains decoding to a
JSON schema; the text is then validated into the Pydantic model, because a grammar
guarantees shape but not every Pydantic constraint (ranges, patterns).
"""

import json
import time
from collections.abc import AsyncIterator

import httpx
from pydantic import ValidationError

from assembler.models.provider import Completion, Structured, StructuredOutputError, T, Usage

CHARS_PER_TOKEN_ESTIMATE = 4


class OllamaProvider:
    name = "ollama"

    def __init__(
        self,
        model: str = "llama3.2:3b",
        *,
        base_url: str = "http://localhost:11434",
        embed_model: str = "nomic-embed-text",
        num_ctx: int = 8192,
        num_predict: int = 1536,
        timeout_seconds: float = 300,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self.embed_model = embed_model
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=timeout_seconds)

    def _usage(self, body: dict, started: float, purpose: str, model: str | None = None) -> Usage:
        return Usage(
            provider=self.name,
            model=model or body.get("model", self.model),
            purpose=purpose,
            input_tokens=body.get("prompt_eval_count", 0),
            output_tokens=body.get("eval_count", 0),
            latency_ms=(time.perf_counter() - started) * 1000,
            cost_usd=0.0,
        )

    def _request(self, prompt: str, system: str | None, *, stream: bool) -> dict:
        messages = [{"role": "user", "content": prompt}]
        if system:
            messages.insert(0, {"role": "system", "content": system})
        return {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "think": False,
            # Ollama's default context window (4096 or less) silently truncates a grounded
            # prompt from the front, which drops the system prompt first. Its default output
            # length is unbounded, so a model that starts repeating runs until the window is
            # full; num_predict turns that into a short, visible failure the retry can act on.
            "options": {"num_ctx": self.num_ctx, "num_predict": self.num_predict},
        }

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        started = time.perf_counter()
        response = await self._client.post(
            "/api/chat", json=self._request(prompt, system, stream=False)
        )
        response.raise_for_status()
        body = response.json()
        return Completion(
            text=body["message"]["content"], usage=self._usage(body, started, purpose)
        )

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        started = time.perf_counter()
        async with self._client.stream(
            "POST", "/api/chat", json=self._request(prompt, system, stream=True)
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if content := chunk.get("message", {}).get("content"):
                    yield content
                if chunk.get("done"):
                    yield self._usage(chunk, started, purpose)

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        started = time.perf_counter()
        request = self._request(prompt, system, stream=False)
        request["format"] = schema.model_json_schema()
        request["options"]["temperature"] = 0
        response = await self._client.post("/api/chat", json=request)
        response.raise_for_status()
        body = response.json()
        text = body["message"]["content"]
        usage = self._usage(body, started, purpose)
        try:
            value = schema.model_validate_json(text)
        except ValidationError as e:
            raise StructuredOutputError(str(e), text, usage) from e
        return Structured[schema](value=value, usage=usage)

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        started = time.perf_counter()
        response = await self._client.post(
            "/api/embed", json={"model": self.embed_model, "input": texts}
        )
        response.raise_for_status()
        body = response.json()
        return body["embeddings"], self._usage(body, started, purpose, model=self.embed_model)

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        """Ollama has no tokenizer endpoint, so this is an estimate (about 4 chars per token)."""
        return (len(prompt) + len(system or "")) // CHARS_PER_TOKEN_ESTIMATE
