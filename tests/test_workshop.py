import asyncio
import json

import pytest

from fake_moodle import TOKEN
from moodle_mcp.server import mcp


@pytest.fixture
def workshop_env(env):
    fake = env["fake"]
    env["store"][fake.url] = TOKEN
    pdf = env["tmp"] / "Eólica test.pdf"
    pdf.write_bytes(b"%PDF-1.7\nFake PDF\x00\xff\n%%EOF\n")
    return fake, pdf


def call_tool(name, **args):
    result = asyncio.run(mcp.call_tool(name, args))
    assert not result.is_error
    assert TOKEN not in result.content[0].text
    return json.loads(result.content[0].text)


def status(**args):
    return call_tool("workshop_submission_status", **({"course_id": 2702, "cmid": 61} | args))


def submit(pdf, **args):
    inputs = {"course_id": 2702, "cmid": 61, "pdf_path": str(pdf), "title": "Eólica test", "confirm": True}
    return call_tool("submit_workshop_pdf", **(inputs | args))


def test_workshop_mcp_interfaces():
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    read = tools["workshop_submission_status"]
    write = tools["submit_workshop_pdf"]
    assert read.annotations.read_only_hint is True
    assert set(read.input_schema["required"]) == {"course_id", "cmid"}
    assert write.annotations.read_only_hint is False
    assert set(write.input_schema["required"]) == {"course_id", "cmid", "pdf_path", "title", "confirm"}
    assert write.input_schema["properties"]["content"]["default"] == ""


def test_workshop_status_submit_and_prevent_duplicate(workshop_env):
    fake, pdf = workshop_env
    check = status()
    assert check["ready"] and check["workshop_id"] == 42 and check["existing_submission"] is None
    assert fake.calls == ["core_webservice_get_site_info", "mod_workshop_get_workshops_by_courses",
                          "mod_workshop_get_submissions", "mod_workshop_get_workshop_access_information"]
    assert fake.drafts == {} and fake.workshop_submission is None

    receipt = submit(pdf, content="One PDF attachment.")
    assert receipt == {"submitted": True, "attachment_verified": True, "submission_id": 91,
                       "course_id": 2702, "cmid": 61, "workshop_id": 42, "filename": pdf.name}
    assert fake.drafts == {100: (pdf.name, pdf.read_bytes())}
    assert fake.workshop_submission["content"] == "One PDF attachment."
    assert fake.calls[-3:] == ["/webservice/upload.php", "mod_workshop_add_submission", "mod_workshop_get_submissions"]

    check = status()
    assert not check["ready"] and check["existing_submission"]["id"] == 91
    assert check["existing_submission"]["attachments"] == [{"filename": pdf.name, "size_bytes": pdf.stat().st_size}]
    assert "already have" in submit(pdf, title="Duplicate")["error"]
    assert fake.calls.count("/webservice/upload.php") == 1
    assert fake.calls.count("mod_workshop_add_submission") == 1
    assert fake.workshop_submission["title"] == "Eólica test"


def test_closed_workshop_blocks_upload_and_add(workshop_env):
    fake, pdf = workshop_env
    fake.workshop["phase"] = 50
    assert not status()["ready"]
    assert "closed" in submit(pdf)["error"]
    assert "/webservice/upload.php" not in fake.calls
    assert "mod_workshop_add_submission" not in fake.calls


def test_preflight_skips_access_call_when_examples_required(workshop_env):
    fake, pdf = workshop_env
    fake.workshop.update(useexamples=True, examplesmode=1)
    assert not status()["ready"]
    assert "example reviews" in submit(pdf)["error"]
    assert "mod_workshop_get_workshop_access_information" not in fake.calls
    assert fake.drafts == {} and fake.workshop_submission is None


@pytest.mark.parametrize("response", [[], [{"itemid": 100, "error": TOKEN}], {"exception": "upload_failed"}])
def test_workshop_failed_draft_upload_never_adds(workshop_env, response):
    fake, pdf = workshop_env
    fake.upload_response = response
    assert "did not confirm the PDF draft upload" in submit(pdf)["error"]
    assert fake.calls[-1] == "/webservice/upload.php"
    assert "mod_workshop_add_submission" not in fake.calls


def test_workshop_checks_confirmation_file_and_service_before_upload(workshop_env):
    fake, pdf = workshop_env
    assert "Confirm" in submit(pdf, confirm=False)["error"]
    assert fake.calls == []
    assert "No visible Workshop" in submit(pdf, cmid=42)["error"]
    fake.uploadfiles = False
    assert "does not allow file uploads" in submit(pdf)["error"]
    fake.uploadfiles = True
    fake.workshop["maxbytes"] = 5
    assert "exceeds" in submit(pdf)["error"]
    pdf.write_bytes(b"invalid")
    assert "PDF header" in submit(pdf)["error"]
    assert "/webservice/upload.php" not in fake.calls
    assert "mod_workshop_add_submission" not in fake.calls


def test_workshop_does_not_retry_uncertain_add(workshop_env, monkeypatch):
    fake, pdf = workshop_env
    original = fake.ws

    def ws(fn, params):
        response = original(fn, params)
        return {"status": True} if fn == "mod_workshop_add_submission" else response

    monkeypatch.setattr(fake, "ws", ws)
    result = submit(pdf)
    assert "did not confirm the submission result" in result["error"]
    assert "workshop_submission_status" in result["next_step"]
    assert status()["existing_submission"]["id"] == 91
    assert "already have" in submit(pdf)["error"]
    assert fake.calls.count("mod_workshop_add_submission") == 1


def test_workshop_stops_when_duplicate_check_is_inconclusive(workshop_env, monkeypatch):
    fake, pdf = workshop_env
    original = fake.ws

    def ws(fn, params):
        response = original(fn, params)
        if fn == "mod_workshop_get_submissions":
            return {"submissions": [], "totalcount": 1}
        return response

    monkeypatch.setattr(fake, "ws", ws)
    assert "whether you already have a submission" in submit(pdf)["error"]
    assert "/webservice/upload.php" not in fake.calls
    assert "mod_workshop_add_submission" not in fake.calls


def test_workshop_honors_moodle_rejection_if_it_closes_during_upload(workshop_env, monkeypatch):
    fake, pdf = workshop_env
    original = fake.upload

    def upload(content_type, body):
        response = original(content_type, body)
        fake.workshop["phase"] = 50
        return response

    monkeypatch.setattr(fake, "upload", upload)
    assert "refused to create" in submit(pdf)["error"]
    assert fake.calls.count("mod_workshop_add_submission") == 1
    assert fake.workshop_submission is None
