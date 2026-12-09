import asyncio
import json
from pathlib import Path

import pytest

from fake_moodle import FILES, TOKEN
from moodle_mcp import core
from moodle_mcp.client import MoodleError


@pytest.fixture
def peer_env(env, monkeypatch):
    fake = env["fake"]
    env["store"][fake.url] = TOKEN
    fake.workshop.update(phase=30, strategy="rubric", instructreviewers="<p>Documenta tu valoración.</p>")
    original = fake.ws
    env["peer_calls"] = []
    env["file_path"] = "/91/mod_workshop/submission_attachment/22/private-name.pdf"
    env["file_url"] = f"{fake.url}/webservice/pluginfile.php{env['file_path']}?forcedownload=1"
    monkeypatch.setitem(FILES, env["file_path"], b"%PDF-1.7\nFake peer attachment")

    def respond(function, params):
        env["peer_calls"].append((function, params))
        if function == "mod_workshop_get_submissions":
            assert params["userid"] == "7"
            return {"totalcount": 1, "submissions": [{"id": 11, "authorid": 7}]}
        if function == "mod_workshop_get_reviewer_assessments":
            assert params["userid"] == "7"
            return {"assessments": [
                {"id": 102, "reviewerid": 7, "submissionid": 22, "grade": None, "timemodified": 0},
                {"id": 101, "reviewerid": 7, "submissionid": 11, "grade": None},
                {"id": 103, "reviewerid": 7, "submissionid": 23, "grade": 0, "timemodified": 150},
            ], "warnings": []}
        if function == "mod_workshop_get_assessment_form_definition":
            assert params["assessmentid"] in {"102", "103"}
            assert params["mode"] == "assessment"
            return {"dimenssionscount": 1, "fields": [{"name": name, "value": value} for name, value in {
                "dimensionid__idx_0": "60", "description__idx_0": "<p>Criterio A</p>",
                "numoflevels__idx_0": "2", "levelid__idx_0__idy_0": "601", "grade__idx_0__idy_0": "1",
                "definition__idx_0__idy_0": "Inicial", "levelid__idx_0__idy_1": "604",
                "grade__idx_0__idy_1": "4", "definition__idx_0__idy_1": "Autónomo",
            }.items()], "dimensionsinfo": [{"id": 60, "min": 1, "max": 4, "weight": "1"}], "warnings": []}
        if function == "mod_workshop_get_submission":
            assert params["submissionid"] == "22"
            return {"submission": {"id": 22, "workshopid": 42, "authorid": 0, "example": False,
                "title": "Private Student Name", "attachmentfiles": [{"filename": "private-name.pdf",
                    "fileurl": env["file_url"], "filesize": len(FILES[env["file_path"]])}]}, "warnings": []}
        return original(function, params)

    monkeypatch.setattr(fake, "ws", respond)
    return env


def test_assigned_peer_reviews_include_rubric_and_saved_state_only(peer_env):
    from moodle_mcp import peer_review

    result = peer_review.list_reviews(core.client(), 2702, 61)
    assert result["rubric"][0]["description"] == "Criterio A"
    assert result["rubric"][0]["levels"][1] == {"id": 604, "grade": 4.0, "description": "Autónomo"}
    assert result["reviewer_instructions"] == "Documenta tu valoración."
    assert [(row["assessment_id"], row["status"]) for row in result["reviews"]] == [(102, "ungraded"), (103, "graded")]
    assert "reviewerid" not in str(result) and "submissionid" not in str(result)


def test_only_assigned_peer_pdf_is_saved_under_anonymous_name(peer_env):
    from moodle_mcp import peer_review

    result = peer_review.download_review(core.client(), 2702, 61, 102, peer_env["tmp"])
    path = Path(result["files"][0]["path"])
    assert path.is_relative_to(peer_env["tmp"])
    assert path.name == "attachment-1.pdf"
    assert path.read_bytes() == FILES[peer_env["file_path"]]
    assert "private-name" not in str(result) and "Private Student Name" not in str(result)


@pytest.mark.parametrize("assessment_id", [101, 999])
def test_self_or_unassigned_review_is_blocked_before_reading_submission(peer_env, assessment_id):
    from moodle_mcp import peer_review

    with pytest.raises(MoodleError, match="assigned peer review"):
        peer_review.download_review(core.client(), 2702, 61, assessment_id, peer_env["tmp"])
    assert not any(name == "mod_workshop_get_submission" for name, _ in peer_env["peer_calls"])
    assert peer_env["fake"].downloads == []


def test_attachment_url_for_a_different_submission_is_blocked(peer_env):
    from moodle_mcp import peer_review

    peer_env["file_url"] = peer_env["file_url"].replace("/22/", "/24/")
    with pytest.raises(MoodleError, match="assigned attachment"):
        peer_review.download_review(core.client(), 2702, 61, 102, peer_env["tmp"])
    assert peer_env["fake"].downloads == []


def test_mcp_exposes_review_reads_with_no_student_names(peer_env):
    from moodle_mcp.server import mcp

    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    listing = tools["workshop_peer_reviews"]
    assert listing.annotations.read_only_hint is True
    assert set(listing.input_schema["required"]) == {"course_id", "cmid"}
    result = asyncio.run(mcp.call_tool("download_workshop_peer_pdfs", {"course_id": 2702, "cmid": 61, "assessment_id": 102}))
    assert not result.is_error
    assert TOKEN not in result.content[0].text
    data = json.loads(result.content[0].text)
    path = Path(data["files"][0]["path"])
    assert path.is_relative_to(peer_env["tmp"] / "home" / "peer-reviews")
    assert path.name == "attachment-1.pdf"
