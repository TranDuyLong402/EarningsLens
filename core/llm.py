"""Thin LLM wrapper so every agent talks to the model the same way.

Supports Anthropic Claude (default) and Google Gemini. Agents only ever call
`LLM.json(...)` or `LLM.text(...)`, so swapping providers never touches agent code.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import requests

DEFAULT_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "gemini": "gemini-3.8-flash",
}
# The Fact-Check Agent's verdicts are what the app is about, so it gets the stronger model. Its input is a short
# evidence sheet, not the whole call, so this costs a few cents a run. The other four agents read the whole call.
FACTCHECK_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "gemini": "gemini-3.8-flash",
}


# Haiku 5.5 thinks before it answers, and its thinking counts toward max_tokens. Each agent's max_tokens is the room
# for its answer, so this much more is added for the thinking. High effort lets it think harder on every agent.
THINKING_ROOM = 16_000
EFFORT = "high"


class LLMError(RuntimeError):
    pass


class Truncated(LLMError):
    """The model stopped because it hit max_tokens, so the end of its reply is missing."""

    def __init__(self):
        super().__init__("The model's reply was cut off at the length limit.")


@dataclass
class LLM:
    provider: str
    api_key: str
    model: str | None = None
    timeout: int = 180

    def __post_init__(self):
        self.provider = self.provider.lower()
        if self.provider not in DEFAULT_MODELS:
            raise LLMError(f"Unknown provider '{self.provider}'")
        if not self.api_key:
            raise LLMError(f"No API key set for {self.provider}")
        self.model = self.model or DEFAULT_MODELS[self.provider]
        self._client = None

    # ---- public helpers -------------------------------------------------
    def text(self, system: str, prompt: str, max_tokens: int = 4000) -> str:
        if self.provider == "anthropic":
            return self._anthropic(system, prompt, max_tokens)
        return self._gemini(system, prompt, max_tokens, json_mode=False)

    def json(self, system: str, prompt: str, max_tokens: int = 4000) -> dict | list:
        """Ask for JSON and parse it. A cut-off reply is asked for again with double the room,
        because a repair pass could only invent the missing part. A complete but malformed
        reply gets one repair nudge."""
        system = system + ("\n\nRespond with valid JSON only. No markdown fences, no commentary. In the text you write, "
                           "do not use em dashes or semicolons. Verbatim quotes are the exception: copy those exactly.")
        for room in (max_tokens, max_tokens * 2):
            try:
                raw = (
                    self._anthropic(system, prompt, room)
                    if self.provider == "anthropic"
                    else self._gemini(system, prompt, room, json_mode=True)
                )
                break
            except Truncated:
                if room != max_tokens:  # still cut off with double the room: give up with a clear error
                    raise
        try:
            return parse_json(raw)
        except ValueError:
            repair = (
                "The text below was supposed to be valid JSON but failed to parse. "
                "Return the same content as strictly valid JSON only.\n\n" + raw
            )
            raw2 = self.text("You fix malformed JSON.", repair, max_tokens)
            return parse_json(raw2)

    # ---- providers --------------------------------------------------------
    def _anthropic(self, system: str, prompt: str, max_tokens: int) -> str:
        import anthropic

        if self._client is None:
            self._client = anthropic.Anthropic(api_key=self.api_key, timeout=self.timeout)
        try:
            # streamed, because the SDK refuses a request this large without streaming. Only the finished reply is used.
            with self._client.messages.stream(
                model=self.model,
                max_tokens=max_tokens + THINKING_ROOM,
                output_config={"effort": EFFORT},
                system=system,
                messages=[{"role": "user", "content": prompt}],
            ) as stream:
                msg = stream.get_final_message()
        except Exception as e:  # surface a clean message to the UI
            raise LLMError(f"Claude API error: {e}") from e
        if msg.stop_reason == "max_tokens":
            raise Truncated()
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")

    def _gemini(self, system: str, prompt: str, max_tokens: int, json_mode: bool) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        try:
            r = requests.post(url, params={"key": self.api_key}, json=body, timeout=self.timeout)
        except requests.RequestException as e:
            # requests puts the full URL, API key included, in its error text, so keep that off the screen
            raise LLMError(f"Could not reach Gemini ({type(e).__name__})") from None
        if r.status_code != 200:
            raise LLMError(f"Gemini API error {r.status_code}: {r.text[:300]}")
        data = r.json()
        try:
            parts = data["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError) as e:
            raise LLMError(f"Gemini returned no content: {str(data)[:300]}") from e
        if data["candidates"][0].get("finishReason") == "MAX_TOKENS":
            raise Truncated()
        return "".join(p.get("text", "") for p in parts)


def parse_json(raw: str):
    s = raw.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        # fall back to the outermost {...} or [...]
        m = re.search(r"(\{.*\}|\[.*\])", s, re.S)
        if m:
            try:
                return json.loads(m.group(1))
            except json.JSONDecodeError:
                pass
    raise ValueError("Model did not return valid JSON")
