import re
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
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


async def test_index_loads_theme_after_own_styles(client: AsyncClient) -> None:
    # A deployment restyles the page by replacing static/theme.css, so it must load after the built-in styles.
    html = (await client.get("/")).text
    assert 'href="static/theme.css"' in html
    assert html.index("</style>") < html.index('href="static/theme.css"')


async def test_theme_css_is_served(client: AsyncClient) -> None:
    response = await client.get("/static/theme.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]


async def test_footer_carries_cinea_disclaimer(client: AsyncClient) -> None:
    html = (await client.get("/")).text
    assert "European Climate, Infrastructure and Environment Executive Agency (CINEA)" in html
    assert "Neither the European Union nor CINEA can be held responsible for them." in html


async def test_footer_has_no_home_link_by_default(client: AsyncClient) -> None:
    html = (await client.get("/")).text
    assert 'class="home-link"' not in html


async def test_footer_links_home_when_configured(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "home_url", "https://example.org/")
    monkeypatch.setattr(settings, "home_label", "Example Node")
    html = (await client.get("/")).text
    assert '<a class="home-link" href="https://example.org/">Example Node</a>' in html


async def test_new_conversation_button_is_part_of_the_chat(client: AsyncClient) -> None:
    html = (await client.get("/")).text
    main = html[html.index('<main class="main-content">') : html.index("</main>")]
    assert 'id="new-btn"' in main
    assert html.index('id="new-btn"') < html.index('id="chat"'), "the button sits above the chat log"


async def test_prototype_notice_sits_below_the_message_box(client: AsyncClient) -> None:
    html = (await client.get("/")).text
    main = html[html.index('<main class="main-content">') : html.index("</main>")]
    assert 'class="notice"' in main
    assert html.index("</form>") < html.index('class="notice"')


def _storage_key(html: str) -> str:
    return re.search(r'data-storage-key="([^"]+)"', html).group(1)


async def test_guests_share_one_storage_key(client: AsyncClient) -> None:
    assert _storage_key((await client.get("/")).text) == "enertef-chat:guest"


async def test_each_user_gets_own_storage_key_without_their_id(client: AsyncClient) -> None:
    # The conversation is saved in the browser under this key: a second person on the same browser must not see it.
    alice = _storage_key((await client.get("/", headers={"X-Debug-Sub": "alice"})).text)
    bob = _storage_key((await client.get("/", headers={"X-Debug-Sub": "bob"})).text)
    assert alice != bob
    assert alice.startswith("enertef-chat:")
    assert "alice" not in alice


async def test_conversation_list_sits_beside_the_chat(client: AsyncClient) -> None:
    html = (await client.get("/")).text
    assert '<aside id="history-panel"' in html
    assert html.index('id="history-panel"') < html.index('<main class="main-content">')
    main = html[html.index('<main class="main-content">') : html.index("</main>")]
    assert 'id="history-toggle"' in main, "on a phone the panel opens from the chat toolbar"


async def test_waiting_placeholder_does_not_claim_a_search(client: AsyncClient) -> None:
    # Shown for every message, including a greeting that searches nothing.
    html = (await client.get("/")).text
    assert "Searching the catalogue" not in html
    assert '<div class="summary typing">Thinking</div>' in html
