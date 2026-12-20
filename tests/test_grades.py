import asyncio
import json

import pytest

from fake_moodle import TOKEN
from moodle_mcp import core
from moodle_mcp.client import MoodleError


def logged_in(env):
    env["store"][env["fake"].url] = TOKEN


def test_get_grades_single_course_by_id_and_name(env):
    logged_in(env)
    res = core.get_grades("736")
    assert res["course_count"] == 1
    c = res["courses"][0]
    assert c["course_id"] == 736
    assert c["subject"] == "Dirección Financiera"
    assert c["course_total"] is None
    assert c["graded_count"] == 1
    assert c["item_count"] == 2
    by_name = {it["name"]: it for it in c["items"]}
    pe1 = by_name["NOTAS PE1"]
    assert pe1["grade"] == 6.5
    assert pe1["grade_formatted"] == "6,50"
    assert pe1["range"] == "0–10"
    assert pe1["percentage"] == 65.0
    assert pe1["percentage_formatted"] == "65.00 %"
    assert pe1["weight"] == 1.0
    assert pe1["weight_formatted"] == "100,00 %"
    assert pe1["feedback"] == "Buen examen & claro"
    assert pe1["graded_at"] != ""
    assert by_name["Entrega GMC"]["grade"] is None
    assert by_name["Entrega GMC"]["percentage"] is None

    # Same course resolved by partial name without accents.
    res_name = core.get_grades("financiera")
    assert res_name["courses"][0]["course_id"] == 736


def test_get_grades_html_cleaning_scale_and_categories(env):
    logged_in(env)
    res = core.get_grades("2702")
    c = res["courses"][0]
    assert c["course_total"]["grade"] == 8.75
    assert c["course_total"]["percentage"] == 87.5
    assert c["course_total"]["range"] == "0–10"

    by_id = {it["id"]: it for it in c["items"]}
    # HTML pass icon stripped; HTML entity in name unescaped; subcategory populated.
    pid = by_id[101]
    assert pid["name"] == "Diagramas P&ID"
    assert pid["grade_formatted"] == "8,5"
    assert pid["category"] == "Evaluación Continua"
    assert pid["submitted_at"] != ""

    # Scale item keeps formatted text and avoids bogus numeric percentage.
    scale = by_id[102]
    assert scale["grade"] == 4.0
    assert scale["grade_formatted"] == "PB"
    assert scale["percentage"] is None
    assert scale["percentage_formatted"] == ""

    # Unnamed category aggregate resolved via grades_table.
    cat_total = by_id[103]
    assert cat_total["type"] == "category"
    assert cat_total["name"] == "Total Evaluación Continua"
    assert cat_total["grade"] == 8.5

    # Top-level item under root course category does not repeat course name as category.
    assert "category" not in by_id[104]


def test_get_grades_category_fallback_when_table_unavailable(env):
    logged_in(env)
    env["fake"].grades_table_error = {
        "exception": "webservice_access_exception",
        "errorcode": "accessexception",
        "message": "not allowed",
    }
    res = core.get_grades("2702")
    by_id = {it["id"]: it for it in res["courses"][0]["items"]}
    # Falls back cleanly to idnumber when grades_table fails.
    assert by_id[103]["name"] == "Total EC"


def test_get_grades_all_and_only_graded(env):
    logged_in(env)
    # Before setup: checks all enrolled courses.
    all_res = core.get_grades("all")
    assert {c["course_id"] for c in all_res["courses"]} == {2702, 736, 3692}
    # Does not call grades_table for courses with maxdepth <= 2 and no unnamed categories.
    assert env["fake"].calls.count("gradereport_user_get_grades_table") == 1

    # only_graded filters ungraded items while keeping courses with 0 graded items.
    only = core.get_grades("all", only_graded=True)
    by_cid = {c["course_id"]: c for c in only["courses"]}
    assert [it["name"] for it in by_cid[736]["items"]] == ["NOTAS PE1"]
    assert by_cid[3692]["graded_count"] == 0
    assert by_cid[3692]["items"] == []

    # After setup: respects selected course_ids just like list_assignments.
    core.setup_apply([736], None, "random")
    selected = core.get_grades("all")
    assert [c["course_id"] for c in selected["courses"]] == [736]


def test_get_grades_course_access_error_handling(env):
    logged_in(env)
    env["fake"].grade_errors[3692] = {
        "exception": "webservice_access_exception",
        "errorcode": "accessexception",
        "message": "gradebook hidden",
    }
    # For "all", one inaccessible course records an error without failing the rest.
    res = core.get_grades("all")
    by_cid = {c["course_id"]: c for c in res["courses"]}
    assert "error" in by_cid[3692]
    assert by_cid[736]["graded_count"] == 1

    # For a single course, raises MoodleError cleanly.
    with pytest.raises(MoodleError):
        core.get_grades("3692")


def test_get_grades_expired_token_raises_even_for_all(env):
    env["store"][env["fake"].url] = "expired"
    with pytest.raises(MoodleError) as e:
        core.get_grades("all")
    assert "moodle_login" in e.value.next_step


def test_mcp_get_grades_tool_is_read_only(env):
    logged_in(env)
    from moodle_mcp.server import mcp

    async def run():
        tools = {t.name: t for t in await mcp.list_tools()}
        raw = await mcp.call_tool("get_grades", {"course": "736", "only_graded": True})
        return tools["get_grades"], raw

    tool, raw = asyncio.run(run())
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert not raw.is_error
    assert TOKEN not in raw.content[0].text
    data = json.loads(raw.content[0].text)
    assert data["courses"][0]["course_id"] == 736
    assert [it["name"] for it in data["courses"][0]["items"]] == ["NOTAS PE1"]
