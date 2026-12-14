from ccode.account_profile import directory, profile
from ccode.conversations import ConversationStore
from ccode.web import account_context


def test_recent_keyset(tmp_path):
    store = ConversationStore(tmp_path / "recent.db")
    for n in range(5):
        store.save(str(n), [{"role": "user", "content": f"question {n}"}])
    page = store.recent_page(limit=2)
    assert [row["title"] for row in page["items"]] == ["question 4", "question 3"]
    store.save("new", [{"role": "user", "content": "newer"}])
    rest = store.recent_page(page["before"])
    assert [row["cid"] for row in rest["items"]] == ["2","1","0"]
    assert rest["before"] is None


def test_excerpts_filter():
    history = [dict(role="user", content=str(n)) for n in range(20)]
    history += [dict(role="assistant", content="local", local_only=True), dict(role="tool", content="private")]
    stats = {}
    context = account_context(history, stats)
    assert stats["context_compacted"] and len(context) == 16
    assert "local" not in str(context) and "private" not in str(context)
    assert context[-1]["content"] == "19"
    assert "user · 0" in context[0]["content"]
    assert sum(len(m["content"]) for m in account_context([dict(role="user", content="x"*30000)])) <= 24000


def test_profile_path():
    token = profile.set("2")
    try:
        assert directory("account") == "account-2"
    finally:
        profile.reset(token)
    assert directory("account") == "account"


def test_profile_header_is_bounded_and_request_scoped():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ccode.account_profile import ProfileMiddleware

    app = FastAPI()
    app.add_middleware(ProfileMiddleware)

    @app.get("/")
    async def selected():
        return directory("account")

    with TestClient(app) as client:
        assert client.get("/", headers={"x-ccode-profile": "3"}).json() == "account-3"
        assert client.get("/", headers={"x-ccode-profile": "../"}).status_code == 400
        assert client.get("/").json() == "account"
