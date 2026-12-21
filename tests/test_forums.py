import asyncio
import json

import pytest

from fake_moodle import TOKEN
from moodle_mcp import core
from moodle_mcp.client import MoodleError


def logged_in(env):
    env["store"][env["fake"].url] = TOKEN


def test_list_forums_and_only_announcements(env):
    logged_in(env)
    res = core.list_forums("736")
    assert res["count"] == 2
    assert [f["name"] for f in res["forums"]] == ["Novedades", "Foro de dudas"]
    assert res["forums"][0]["intro"] == "Avisos oficiales"

    news = core.list_forums("all", only_announcements=True)
    assert all(f["type"] == "news" for f in news["forums"])
    assert {f["forum_id"] for f in news["forums"]} == {4444, 2701}


def test_list_forum_discussions_sorting_html_and_filters(env):
    logged_in(env)
    res = core.list_forum_discussions("financiera", limit=10)
    assert res["count"] == 3
    # Pinned discussion comes first, then newest modified.
    assert [d["discussion_id"] for d in res["discussions"]] == [901, 910, 900]
    first = res["discussions"][0]
    assert first["subject"] == "Cambio de aula & hora"
    assert first["message"] == "Hola a todos\nPasamos al aula B2."
    assert first["attachments"] == [{"filename": "plano.pdf", "size": 1234}]
    assert first["replies"] == 1
    assert first["pinned"] is True

    # only_announcements skips general forum.
    only_news = core.list_forum_discussions("736", only_announcements=True)
    assert [d["discussion_id"] for d in only_news["discussions"]] == [901, 900]

    # By explicit forum_id, without message bodies.
    by_fid = core.list_forum_discussions(forum_id=4445, include_message=False)
    assert [d["discussion_id"] for d in by_fid["discussions"]] == [910]
    assert "message" not in by_fid["discussions"][0]


def test_list_forum_discussions_multi_forum_error_resilience(env):
    logged_in(env)
    env["fake"].forum_errors[4445] = {
        "exception": "webservice_access_exception",
        "errorcode": "accessexception",
        "message": "forum restricted",
    }
    res = core.list_forum_discussions("736")
    assert [d["discussion_id"] for d in res["discussions"]] == [901, 900]
    assert len(res["errors"]) == 1 and res["errors"][0]["forum_id"] == 4445

    with pytest.raises(MoodleError):
        core.list_forum_discussions(forum_id=4445)


def test_get_forum_discussion_chronological_and_clean(env):
    logged_in(env)
    thread = core.get_forum_discussion(901)
    assert thread["discussion_id"] == 901
    assert thread["forum_id"] == 4444
    assert thread["course_id"] == 736
    assert thread["post_count"] == 2
    # Sorted chronologically even though Moodle returned reply first.
    assert [p["id"] for p in thread["posts"]] == [501, 502]
    assert thread["posts"][0]["subject"] == "Cambio de aula & hora"
    assert thread["posts"][0]["message"] == "Pasamos al aula B2."
    assert thread["posts"][1]["parent_id"] == 501
    assert thread["posts"][1]["message"] == "Gracias profesor."

    with pytest.raises(MoodleError):
        core.get_forum_discussion(0)


def test_mcp_forum_tools_are_read_only(env):
    logged_in(env)
    from moodle_mcp.server import mcp

    async def run():
        tools = {t.name: t for t in await mcp.list_tools()}
        raw = await mcp.call_tool("list_forum_discussions", {"course": "736", "only_announcements": True})
        return tools, raw

    tools, raw = asyncio.run(run())
    for name in ("list_forums", "list_forum_discussions", "get_forum_discussion"):
        assert tools[name].annotations is not None
        assert tools[name].annotations.read_only_hint is True
    assert not raw.is_error
    assert TOKEN not in raw.content[0].text
    data = json.loads(raw.content[0].text)
    assert [d["discussion_id"] for d in data["discussions"]] == [901, 900]
