"""POST /api/title: a short conversation title from the LLM, for the page's conversation list."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.llm.base import LLMMessage, LLMResponse
from app.main import app
from app.routers.chat import get_llm_provider

SIGNED_IN = {"X-Debug-Sub": "alice"}
BODY = {"question": "I need anomaly detection for our DSO grid", "answer": "Here are two services that fit."}


class Recorder:
    """Answers with a fixed text, or raises, and records what it was sent."""

    def __init__(self, text: str = "", error: Exception | None = None) -> None:
        self.text, self.error, self.calls = text, error, []

    def complete(self, messages: list[LLMMessage], *, temperature: float = 0.2, max_tokens: int = 1024) -> LLMResponse:
        self.calls.append(messages)
        if self.error:
            raise self.error
        return LLMResponse(text=self.text, model="stub")


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.pop(get_llm_provider, None)


def use(provider: Recorder) -> Recorder:
    app.dependency_overrides[get_llm_provider] = lambda: provider
    return provider


async def test_signed_in_user_gets_the_model_title(client: AsyncClient) -> None:
    llm = use(Recorder("Anomaly detection for DSO grids"))
    resp = await client.post("/api/title", json=BODY, headers=SIGNED_IN)
    assert resp.status_code == 200
    assert resp.json() == {"title": "Anomaly detection for DSO grids"}
    sent = "\n".join(m.content for m in llm.calls[0])
    assert BODY["question"] in sent
    assert BODY["answer"] in sent


async def test_json_reply_is_read(client: AsyncClient) -> None:
    # The llama.cpp provider runs the model in JSON mode, so the prompt asks for {"title": ...}.
    use(Recorder('```json\n{"title": "Voltage stability tools"}\n```'))
    assert (await client.post("/api/title", json=BODY, headers=SIGNED_IN)).json() == {
        "title": "Voltage stability tools"
    }


async def test_title_is_cleaned_to_one_short_line(client: AsyncClient) -> None:
    use(Recorder('Title: "Grid load forecasting."\nThis title fits because...'))
    resp = await client.post("/api/title", json=BODY, headers=SIGNED_IN)
    assert resp.json() == {"title": "Grid load forecasting"}


async def test_long_title_is_cut(client: AsyncClient) -> None:
    use(Recorder("word " * 40))
    title = (await client.post("/api/title", json=BODY, headers=SIGNED_IN)).json()["title"]
    assert len(title) <= 60
    assert not title.endswith(" ")


async def test_empty_reply_gives_no_title(client: AsyncClient) -> None:
    use(Recorder('  ""  '))
    assert (await client.post("/api/title", json=BODY, headers=SIGNED_IN)).json() == {"title": None}


async def test_guest_without_llm_access_gets_no_title_and_no_llm_call(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "anonymous_llm", False)
    llm = use(Recorder("Some title"))
    resp = await client.post("/api/title", json=BODY)
    assert resp.json() == {"title": None}
    assert llm.calls == []


async def test_guest_gets_a_title_where_guests_get_llm_answers(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "anonymous_llm", True)
    use(Recorder("Some title"))
    assert (await client.post("/api/title", json=BODY)).json() == {"title": "Some title"}


async def test_llm_failure_gives_no_title_and_logs_no_content(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    use(Recorder(error=RuntimeError("model unavailable")))
    with caplog.at_level(logging.DEBUG):
        resp = await client.post("/api/title", json=BODY, headers=SIGNED_IN)
    assert resp.status_code == 200
    assert resp.json() == {"title": None}
    assert BODY["question"] not in caplog.text
    assert BODY["answer"] not in caplog.text


@pytest.mark.parametrize("body", [{"question": "", "answer": "a"}, {"question": "q" * 2001, "answer": "a"}])
async def test_question_must_be_one_to_2000_characters(client: AsyncClient, body: dict) -> None:
    use(Recorder("x"))
    assert (await client.post("/api/title", json=body, headers=SIGNED_IN)).status_code == 422


async def test_title_requests_share_the_chat_rate_limit(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import ratelimit

    monkeypatch.setattr(ratelimit.CHAT, "limit", 1)
    use(Recorder("x"))
    assert (await client.post("/api/title", json=BODY, headers=SIGNED_IN)).status_code == 200
    assert (await client.post("/api/title", json=BODY, headers=SIGNED_IN)).status_code == 429
