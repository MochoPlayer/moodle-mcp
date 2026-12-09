"""Read Workshop submission status and create one PDF submission."""
from __future__ import annotations

import os
import re
from pathlib import Path
from threading import Lock

from . import core
from .client import MoodleClient, MoodleError

WORKSHOPS = "mod_workshop_get_workshops_by_courses"
ACCESS = "mod_workshop_get_workshop_access_information"
SUBMISSIONS = "mod_workshop_get_submissions"
ADD = "mod_workshop_add_submission"
EXAMPLES_BEFORE_SUBMISSION = 1
FORMAT_PLAIN = 2
_submit_lock = Lock()


def _read(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except MoodleError as e:
        if e.code in {"invalidtoken", "invalidtokensession"}:
            raise MoodleError("The Moodle login token has expired or was removed.", "run moodle_login.") from None
        raise MoodleError("Could not check the Workshop in Moodle.",
                          "check your access to the activity and run workshop_submission_status again.") from None


def _positive_id(value) -> bool:
    return type(value) is int and value > 0


def _own_submission(c: MoodleClient, workshop_id: int, user_id: int) -> dict | None:
    result = _read(c.call, SUBMISSIONS, workshopid=workshop_id, userid=user_id)
    rows = result.get("submissions") if isinstance(result, dict) else None
    if (not isinstance(rows, list) or result.get("warnings") or type(result.get("totalcount")) is not int
            or result["totalcount"] != len(rows)
            or any(not isinstance(row, dict) or not _positive_id(row.get("id")) for row in rows)):
        raise MoodleError("Moodle did not confirm whether you already have a submission.",
                          "check your submission on the Workshop page.")
    return rows[0] if rows else None


def _status(c: MoodleClient, course_id: int, cmid: int) -> dict:
    if not _positive_id(course_id) or not _positive_id(cmid):
        raise MoodleError("The course ID and course module ID must be positive integers.")
    site = _read(c.site_info)
    user_id = site.get("userid") if isinstance(site, dict) else None
    if not _positive_id(user_id):
        raise MoodleError("Moodle did not identify the signed-in user.")
    result = _read(c.call, WORKSHOPS, courseids=[course_id])
    rows = result.get("workshops") if isinstance(result, dict) else None
    if not isinstance(rows, list) or result.get("warnings"):
        raise MoodleError("Moodle did not return the Workshops for this course.")
    workshop = next((row for row in rows if isinstance(row, dict) and row.get("course") == course_id
                     and row.get("coursemodule") == cmid and _positive_id(row.get("id"))), None)
    if workshop is None:
        raise MoodleError("No visible Workshop matches this course and course module ID.",
                          "check the activity ID with get_course_contents.")

    workshop_id = workshop["id"]
    existing = _own_submission(c, workshop_id, user_id)
    blockers = []
    if existing is not None:
        blockers.append("You already have a submission for this Workshop.")
    # This Moodle endpoint can allocate mandatory example reviews as a side effect.
    if (workshop.get("useexamples") in (False, 0)
            or workshop.get("examplesmode") in (0, 2)):
        access = _read(c.call, ACCESS, workshopid=workshop_id)
        if not isinstance(access, dict) or access.get("warnings"):
            raise MoodleError("Moodle did not confirm Workshop submission access.")
        if access.get("cansubmit") not in (True, 1):
            blockers.append("Moodle does not grant you permission to submit.")
        if access.get("creatingsubmissionallowed") not in (True, 1):
            blockers.append("This Workshop is closed to new submissions for you.")
        if access.get("examplesassessedbeforesubmission") not in (True, 1):
            blockers.append("Moodle did not confirm the example review requirement.")
    else:
        blockers.append("Check required example reviews on the Workshop page. This tool skips that access check.")

    if site.get("uploadfiles") not in (True, 1):
        blockers.append("The Moodle mobile service does not allow file uploads for this login.")
    functions = site.get("functions")
    if not isinstance(functions, list) or not any(isinstance(row, dict) and row.get("name") == ADD for row in functions):
        blockers.append("The Moodle mobile service does not allow creating Workshop submissions for this login.")
    if workshop.get("submissiontypefile") not in (1, 2) or not _positive_id(workshop.get("nattachments")):
        blockers.append("Moodle did not confirm that the Workshop accepts attachments.")
    file_types = workshop.get("submissionfiletypes")
    if isinstance(file_types, str):
        allowed = set(re.split(r"[\s,;:\"']+", file_types.lower())) - {""}
        if allowed and not allowed & {"*", ".pdf", "*.pdf", "pdf", "application/pdf", "document"}:
            blockers.append("The Workshop file types do not allow PDF attachments.")
    elif file_types is not None:
        blockers.append("The Workshop file types do not allow PDF attachments.")
    text_mode = workshop.get("submissiontypetext")
    if text_mode not in (0, 1, 2):
        blockers.append("Moodle did not return the Workshop text requirements.")
    return {"course_id": course_id, "cmid": cmid, "workshop_id": workshop_id,
            "name": workshop.get("name"), "phase": workshop.get("phase"),
            "submission_end": workshop.get("submissionend"), "max_bytes": workshop.get("maxbytes"),
            "text_required": text_mode == 2, "text_allowed": text_mode in (1, 2),
            "existing_submission": _submission_summary(existing) if existing else None,
            "ready": not blockers, "blockers": blockers}


def _submission_summary(row: dict) -> dict:
    files = row.get("attachmentfiles", [])
    return {"id": row["id"], "title": row.get("title"), "attachments": [
        {"filename": file.get("filename"), "size_bytes": file.get("filesize")}
        for file in files if isinstance(file, dict)
    ] if isinstance(files, list) else []}


def submission_status(course_id: int, cmid: int) -> dict:
    return _status(core.client(), course_id, cmid)


def submit_pdf(course_id: int, cmid: int, pdf_path: str, title: str, confirm: bool, content: str = "") -> dict:
    if confirm is not True:
        raise MoodleError("Confirm the Workshop, PDF and title with the owner before submitting.")
    title = title.strip()
    content = content.strip()
    if not title or title == "0":
        raise MoodleError("Enter a submission title.")
    path = Path(pdf_path)
    if not path.is_absolute() or path.suffix.lower() != ".pdf":
        raise MoodleError("Give the absolute path of a local PDF file.")

    with _submit_lock:
        c = core.client()
        status = _status(c, course_id, cmid)
        if not status["ready"]:
            raise MoodleError(" ".join(status["blockers"]))
        if status["text_required"] and not content:
            raise MoodleError("This Workshop requires submission text. Supply content with the PDF.")
        if not status["text_allowed"] and content:
            raise MoodleError("This Workshop accepts an attachment only. Leave content empty.")

        try:
            if not path.is_file():
                raise MoodleError("The PDF path must point to a readable file.")
            with path.open("rb") as file:
                if file.read(5) != b"%PDF-":
                    raise MoodleError("The file does not have a PDF header.")
                file.seek(0)
                size = os.fstat(file.fileno()).st_size
                limit = status["max_bytes"]
                if _positive_id(limit) and size > limit:
                    raise MoodleError(f"The PDF exceeds the Workshop limit of {limit} bytes.")
                draft_id, filename = c.upload_draft_pdf(file, path.name, size)
        except (OSError, ValueError):
            raise MoodleError("Could not read the PDF.") from None

        workshop_id = status["workshop_id"]
        check_status = "run workshop_submission_status and check the Workshop before trying again."
        try:
            result = c.call(ADD, workshopid=workshop_id, title=title, content=content,
                            contentformat=FORMAT_PLAIN, inlineattachmentsid=0, attachmentsid=draft_id)
        except MoodleError:
            raise MoodleError("Moodle did not confirm the submission result.", check_status) from None
        if isinstance(result, dict) and result.get("status") in (False, 0):
            raise MoodleError("Moodle refused to create the Workshop submission.", check_status)
        if (not isinstance(result, dict) or result.get("status") not in (True, 1)
                or not _positive_id(result.get("submissionid"))):
            raise MoodleError("Moodle did not confirm the submission result.", check_status)

        submission_id = result["submissionid"]
        try:
            saved = _own_submission(c, workshop_id, c.site_info()["userid"])
        except MoodleError:
            saved = None
        verified = bool(saved and saved["id"] == submission_id and
                        {"filename": filename, "size_bytes": size} in _submission_summary(saved)["attachments"])
        receipt = {"submitted": True, "course_id": course_id, "cmid": cmid, "workshop_id": workshop_id,
                   "submission_id": submission_id, "filename": filename, "attachment_verified": verified}
        if not verified:
            receipt["next_step"] = "Moodle created the submission. Check its attachment on the Workshop page."
        return receipt
