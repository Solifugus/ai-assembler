"""The Claude API behind the Provider protocol.

Stage 2 (lesson 2, §1, §2, §6). Use the `anthropic` SDK (`uv sync --extra
model-consumption`), never raw HTTP. What each method maps to:
- `complete` and `stream`: `messages.create` / `messages.stream`; read the token counts
  from the response's `usage`, including cache reads.
- `structured`: the API's constrained decoding into the Pydantic schema's JSON schema
  (`output_format`), then validate with Pydantic anyway; raise StructuredOutputError
  with the text and the usage when validation fails. One attempt here.
- `embed`: raise NotSupportedError; the Claude API has no embeddings endpoint.
- `count_tokens`: the API's token counting endpoint, which is exact for the model you
  will call. Another vendor's tokenizer counts differently and looks right.
Read the SDK's documentation for the current method names rather than recalling them.
"""

from collections.abc import AsyncIterator

from <project>.models.provider import Completion, Structured, T, Usage


class ClaudeProvider:
    name = "claude"

    def __init__(self, model: str, api_key: str) -> None:
        self.model = model
        self._api_key = api_key

    async def complete(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> Completion:
        raise NotImplementedError("stage 2")

    async def stream(
        self, prompt: str, *, system: str | None = None, purpose: str = ""
    ) -> AsyncIterator[str | Usage]:
        raise NotImplementedError("stage 2")
        yield  # an async generator: yields text, then one Usage

    async def structured(
        self, prompt: str, schema: type[T], *, system: str | None = None, purpose: str = ""
    ) -> Structured[T]:
        raise NotImplementedError("stage 2")

    async def embed(
        self, texts: list[str], *, purpose: str = ""
    ) -> tuple[list[list[float]], Usage]:
        raise NotImplementedError("stage 2: NotSupportedError; the API has no embeddings")

    async def count_tokens(self, prompt: str, *, system: str | None = None) -> int:
        raise NotImplementedError("stage 2")
