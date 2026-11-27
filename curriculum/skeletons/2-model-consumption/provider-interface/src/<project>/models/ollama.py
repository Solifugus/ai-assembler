"""Ollama behind the Provider protocol.

Stage 2 (lesson 2, §1, §5, §6). Ollama speaks HTTP on localhost:11434; use
`httpx.AsyncClient` with a timeout on every call. What each method maps to:
- `complete` and `stream`: `/api/generate` (or `/api/chat`); `prompt_eval_count` and
  `eval_count` in the response are the token counts.
- `structured`: the `format` field takes the schema's JSON schema; validate with
  Pydantic anyway and raise StructuredOutputError with the text and usage on failure.
- `embed`: `/api/embed` with an embedding model (nomic-embed-text).
- `count_tokens`: Ollama has no tokenizer endpoint, so return an estimate and make the
  provider say so (a flag or a docstring); an estimate labelled as exact is a bug.
Cost is zero per token; the Usage still records latency and tokens.
"""

from collections.abc import AsyncIterator

from <project>.models.provider import Completion, Structured, T, Usage


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str, url: str = "http://localhost:11434") -> None:
        self.model = model
        self.url = url.rstrip("/")

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        raise NotImplementedError("stage 2")

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        raise NotImplementedError("stage 2")
        yield

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        raise NotImplementedError("stage 2")

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        raise NotImplementedError("stage 2")

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        raise NotImplementedError("stage 2: an estimate, labelled as one")
