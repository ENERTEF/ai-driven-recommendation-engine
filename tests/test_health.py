from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_health_returns_ok(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_index_returns_html(client: AsyncClient) -> None:
    response = await client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


async def test_index_uses_relative_paths(client: AsyncClient) -> None:
    # The app may be served under a path prefix (e.g. /chat/), so the page must not request root-absolute paths.
    html = (await client.get("/")).text
    for absolute in ('src="/', 'href="/static', "url('/", "fetch('/"):
        assert absolute not in html, absolute
    assert ".slice(1)" in html, "figure URLs from the API (/api/figures/N) must be made relative before use"
