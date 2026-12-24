import json

import httpx
import pytest
from pydantic import BaseModel

from app.llm.client import LLMClient, LLMError, LLMNotConfigured, LLMRateLimited, strict_json_schema


class Item(BaseModel):
    name: str


class Answer(BaseModel):
    ok: bool
    items: list[Item]


def _reply(content: str, finish="stop") -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": finish}]})


GOOD = '{"ok": true, "items": [{"name": "a"}]}'


def _client(responses, fallback_model=None):
    queue, seen, slept = list(responses), [], []

    def handler(request):
        seen.append(json.loads(request.content) | {"_auth": request.headers.get("authorization")})
        return queue.pop(0)

    client = LLMClient(
        base_url="https://llm.test/v1/",
        api_key="k",
        model="m",
        fallback_model=fallback_model,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=slept.append,
    )
    return client, seen, slept


def test_strict_schema_inlines_refs_and_requires_everything():
    schema = strict_json_schema(Answer)
    assert "$defs" not in schema and "$ref" not in json.dumps(schema)
    assert schema["required"] == ["ok", "items"] and schema["additionalProperties"] is False
    assert schema["properties"]["items"]["items"]["additionalProperties"] is False


def test_success_sends_schema_and_bearer_key():
    client, seen, _ = _client([_reply(GOOD)])
    answer = client.complete_json(system="s", user="u", schema=Answer)
    assert answer.items[0].name == "a"
    assert seen[0]["model"] == "m" and seen[0]["_auth"] == "Bearer k"
    assert seen[0]["response_format"]["type"] == "json_schema"


def test_code_fenced_json_is_accepted():
    client, _, _ = _client([_reply(f"```json\n{GOOD}\n```")])
    assert client.complete_json(system="s", user="u", schema=Answer).ok is True


def test_falls_back_to_plain_json_mode_when_schema_mode_is_rejected():
    client, seen, _ = _client([httpx.Response(400, json={"error": "unsupported"}), _reply(GOOD), _reply(GOOD)])
    client.complete_json(system="s", user="u", schema=Answer)
    assert seen[1]["response_format"] == {"type": "json_object"}
    client.complete_json(system="s", user="u", schema=Answer)
    assert seen[2]["response_format"] == {"type": "json_object"}  # remembered


def test_rate_limit_is_retried_then_succeeds():
    client, _, slept = _client([httpx.Response(429, headers={"retry-after": "7"}), httpx.Response(503), _reply(GOOD)])
    assert client.complete_json(system="s", user="u", schema=Answer).ok
    assert slept == [7.0, 20]


def test_persistent_rate_limit_raises_a_clear_error():
    client, _, slept = _client([httpx.Response(429)] * 3)
    with pytest.raises(LLMRateLimited, match="usage limit"):
        client.complete_json(system="s", user="u", schema=Answer)
    assert len(slept) == 2


def test_invalid_answer_gets_one_correction_round():
    client, seen, _ = _client([_reply('{"ok": "maybe"}'), _reply(GOOD)])
    assert client.complete_json(system="s", user="u", schema=Answer).ok
    assert "did not match the schema" in seen[1]["messages"][-1]["content"]

    client, _, _ = _client([_reply("not json"), _reply("still not json")])
    with pytest.raises(LLMError, match="expected format"):
        client.complete_json(system="s", user="u", schema=Answer)


def test_bad_key_unknown_model_and_truncation():
    for status in (401, 404):
        client, _, _ = _client([httpx.Response(status)])
        with pytest.raises(LLMNotConfigured):
            client.complete_json(system="s", user="u", schema=Answer)
    client, _, _ = _client([_reply(GOOD[:10], finish="length")])
    with pytest.raises(LLMError, match="cut off"):
        client.complete_json(system="s", user="u", schema=Answer)


def test_overloaded_model_switches_to_the_fallback_and_stays_there():
    client, seen, _ = _client([httpx.Response(503)] * 2 + [_reply(GOOD), _reply(GOOD)], fallback_model="spare")
    assert client.complete_json(system="s", user="u", schema=Answer).ok
    assert [r["model"] for r in seen] == ["m"] * 2 + ["spare"] and client.model == "spare"
    client.complete_json(system="s", user="u", schema=Answer)
    assert seen[-1]["model"] == "spare"


def test_overload_without_a_fallback_reports_plainly():
    client, _, _ = _client([httpx.Response(503)] * 3)
    with pytest.raises(LLMError, match="overloaded"):
        client.complete_json(system="s", user="u", schema=Answer)


def test_timeouts_are_retried():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return _reply(GOOD)

    client = LLMClient(base_url="https://llm.test/v1", api_key="k", model="m", http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    assert client.complete_json(system="s", user="u", schema=Answer).ok and len(calls) == 2
