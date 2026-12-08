"""The Anthropic adapter: one Messages API call on the official SDK.

The same call the brief makes (`episode_intelligence._ask`): the rule books
and instructions as one cacheable system block, the material as the user
turn, and the answer constrained to the request's JSON schema through
`output_config.format`. The client is `anthropic_client.build_async_client`,
so there is still one HTTP configuration in the project.

The SDK's own retries are turned off for these calls: an agent makes at
most one call per task plus one retry, and that retry is Netenyahu's to
make (the Cost rules, docs/FAM_AGENTS.md), not a hidden second or third
request inside the time limit.
"""
from __future__ import annotations

import logging
from typing import Optional

from agents.adapters import Answer

log = logging.getLogger("fam.agents")


class AnthropicAdapter:
    vendor = "anthropic"

    def __init__(self) -> None:
        self._client = None

    def client(self):
        """The shared client, built on first use with the key in force."""
        if self._client is None:
            import credentials
            from anthropic_client import build_async_client

            self._client = build_async_client(
                credentials.active("ANTHROPIC_API_KEY") or None)
        return self._client

    def params(self, *, model: str, system: str, user: str, schema: dict,
               max_tokens: int, effort: str, cache_ttl: str = "") -> dict:
        """The Messages API parameters of one call: what `send` sends, and
        what a batch carries for each request (§501), so a batched call is
        the same request as a live one. `cache_ttl` "1h" asks the longer
        cache for the system block (a batch is answered over minutes, so
        the five-minute cache would mostly have expired between requests)."""
        cache = {"type": "ephemeral"}
        if cache_ttl:
            cache["ttl"] = cache_ttl
        return {
            "model": model,
            "max_tokens": int(max_tokens),
            "system": [{"type": "text", "text": system, "cache_control": cache}],
            "output_config": {"effort": effort,
                              "format": {"type": "json_schema", "schema": schema}},
            "messages": [{"role": "user", "content": user}],
        }

    @staticmethod
    def answer_from(response) -> Answer:
        """A Messages API response - live or a batch's - as an `Answer`."""
        text = ""
        for block in getattr(response, "content", None) or ():
            if getattr(block, "type", "") == "text":
                text = str(getattr(block, "text", "") or "")
                break
        return Answer(text=text,
                      stop_reason=str(getattr(response, "stop_reason", "") or ""),
                      served_model=str(getattr(response, "model", "") or ""),
                      usage=getattr(response, "usage", None),
                      raw=response)

    @staticmethod
    def transient(exc: BaseException) -> bool:
        """Whether `exc` is Anthropic being unable to answer just then (§810):
        a lost or timed-out connection, 408, 409, 429, or any 5xx (529 is
        "overloaded"). Not a 400/401/403/404: those are a request or key
        that will not do, and stay `failed`."""
        try:
            import anthropic
        except ImportError:  # pragma: no cover - the SDK is a requirement
            return False
        if isinstance(exc, anthropic.APIConnectionError):
            return True
        code = getattr(exc, "status_code", None)
        if isinstance(exc, anthropic.APIStatusError) and isinstance(code, int):
            return code in (408, 409, 429) or code >= 500
        return False

    async def send(self, *, model: str, system: str, user: str, schema: dict,
                   max_tokens: int, effort: str, client: Optional[object] = None
                   ) -> Answer:
        """One call. Raises whatever the SDK raises; `agents.models.ask`
        turns every exception into a fallback."""
        client = client or self.client()
        with_options = getattr(client, "with_options", None)
        if callable(with_options):
            client = with_options(max_retries=0)
        response = await client.messages.create(**self.params(
            model=model, system=system, user=user, schema=schema,
            max_tokens=max_tokens, effort=effort))
        return self.answer_from(response)


ADAPTER = AnthropicAdapter()
