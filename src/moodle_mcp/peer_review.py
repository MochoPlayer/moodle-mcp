"""Read the authenticated user's assigned Workshop peer reviews."""

from __future__ import annotations

from html.parser import HTMLParser
import math
from pathlib import Path
import re
from tempfile import mkdtemp
from urllib.parse import parse_qsl, unquote, urlsplit

from .client import MoodleClient, MoodleError


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("script", "style"):
            self.hidden = True
        if tag in ("p", "br", "li", "td", "th", "tr", "div", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.hidden = False

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def _text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    parser = _Text()
    parser.feed(value)
    return "\n".join(" ".join(line.split()) for line in "".join(parser.parts).splitlines() if line.strip())


def _id(value: object) -> bool:
    return type(value) is int and value > 0


def _read(client: MoodleClient, function: str, message: str, **params) -> dict:
    try:
        data = client.call(function, **params)
    except MoodleError as error:
        code = error.code
        detail = f" ({code})" if code and code.isascii() and code.replace("_", "").isalnum() else ""
        raise MoodleError(message + detail) from None
    if not isinstance(data, dict) or data.get("warnings"):
        raise MoodleError(message)
    return data


def _assigned(client: MoodleClient, course_id: int, cmid: int) -> tuple[dict, list[dict]]:
    if not _id(course_id) or not _id(cmid):
        raise MoodleError("Give positive course and activity IDs.")
    site = client.site_info()
    reviewer_id = site.get("userid") if isinstance(site, dict) else None
    if not _id(reviewer_id):
        raise MoodleError("Moodle could not verify the signed-in reviewer.")

    course = _read(client, "mod_workshop_get_workshops_by_courses",
                   "Moodle could not verify the Workshop.", courseids=[course_id])
    workshops = course.get("workshops")
    if not isinstance(workshops, list):
        raise MoodleError("Moodle did not return the Workshops for this course.")
    workshop = next((row for row in workshops if isinstance(row, dict) and row.get("course") == course_id
                     and row.get("coursemodule") == cmid and _id(row.get("id"))), None)
    if workshop is None:
        raise MoodleError("No visible Workshop matches this course and activity ID.")
    workshop_id = workshop["id"]

    own = _read(client, "mod_workshop_get_submissions", "Moodle could not verify the self-assessment exclusion.",
                workshopid=workshop_id, userid=reviewer_id)
    submissions = own.get("submissions")
    if (not isinstance(submissions, list) or type(own.get("totalcount")) is not int
            or own["totalcount"] != len(submissions) or len(submissions) > 1
            or any(not isinstance(row, dict) or not _id(row.get("id"))
                   or row.get("authorid", reviewer_id) != reviewer_id for row in submissions)):
        raise MoodleError("Moodle could not verify the self-assessment exclusion.")
    own_ids = {row["id"] for row in submissions}

    allocations = _read(client, "mod_workshop_get_reviewer_assessments",
                        "Moodle could not list the authenticated reviewer's allocations.",
                        workshopid=workshop_id, userid=reviewer_id).get("assessments")
    if not isinstance(allocations, list) or any(
        not isinstance(row, dict) or not _id(row.get("id")) or not _id(row.get("submissionid"))
        or row.get("reviewerid") != reviewer_id for row in allocations
    ):
        raise MoodleError("Moodle did not verify which assessments belong to the authenticated reviewer.")
    if len({row["id"] for row in allocations}) != len(allocations):
        raise MoodleError("Moodle returned duplicate assessment IDs.")
    return workshop, sorted((row for row in allocations if row["submissionid"] not in own_ids), key=lambda row: row["id"])


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _rubric(client: MoodleClient, assessment_id: int) -> list[dict]:
    form = _read(client, "mod_workshop_get_assessment_form_definition",
                 "Moodle could not return the assessment form for the assigned review.",
                 assessmentid=assessment_id, mode="assessment")
    fields, dimensions, count = form.get("fields"), form.get("dimensionsinfo"), form.get("dimenssionscount")
    if not isinstance(fields, list) or not isinstance(dimensions, list) or type(count) is not int or not 0 <= count <= 100:
        raise MoodleError("Moodle returned an unrecognized Workshop assessment form.")
    values = {row["name"]: row.get("value") for row in fields
              if isinstance(row, dict) and isinstance(row.get("name"), str)}
    bounds = {row["id"]: row for row in dimensions if isinstance(row, dict) and _id(row.get("id"))}
    rubric = []
    for index in range(count):
        key = f"__idx_{index}"
        dimension_id = _number(values.get("dimensionid" + key))
        info = bounds.get(dimension_id, {})
        level_count = _number(values.get("numoflevels" + key, 0))
        if level_count is None or level_count != int(level_count) or not 0 <= level_count <= 100:
            raise MoodleError("Moodle returned invalid assessment levels.")
        levels = []
        for level in range(int(level_count)):
            suffix = f"{key}__idy_{level}"
            level_id = _number(values.get("levelid" + suffix))
            grade = _number(values.get("grade" + suffix))
            if level_id is None or not _id(int(level_id)) or level_id != int(level_id) or grade is None:
                raise MoodleError("Moodle did not confirm the assessment level IDs and scores.")
            levels.append({"id": int(level_id), "grade": grade, "description": _text(values.get("definition" + suffix))})
        rubric.append({"description": _text(values.get("description" + key)), "levels": levels,
                       "min": _number(info.get("min")), "max": _number(info.get("max")),
                       "weight": _number(info.get("weight")), "scale": _text(info.get("scale"))})
    return rubric


def _review_status(row: dict) -> str:
    if _number(row.get("grade")) is not None:
        return "graded"
    if _id(row.get("timemodified")):
        return "saved_without_grade"
    return "ungraded" if "grade" in row else "unknown"


def list_reviews(client: MoodleClient, course_id: int, cmid: int) -> dict:
    workshop, allocations = _assigned(client, course_id, cmid)
    reviews = [{"assessment_id": row["id"], "status": _review_status(row)} for row in allocations]
    return {"course_id": course_id, "cmid": cmid, "workshop_id": workshop["id"],
            "name": _text(workshop.get("name")), "phase": workshop.get("phase"),
            "assessment_end": workshop.get("assessmentend"), "strategy": workshop.get("strategy"),
            "reviewer_instructions": _text(workshop.get("instructreviewers")),
            "activity_instructions": _text(workshop.get("intro")),
            "overall_feedback_required": workshop.get("overallfeedbackmode") == 2,
            "reviews": reviews, "rubric": _rubric(client, reviews[0]["assessment_id"]) if reviews else []}


def _attachment_url(client: MoodleClient, value: object, submission_id: int, filename: str) -> str:
    message = "Moodle did not return a URL scoped to the assigned attachment."
    if not isinstance(value, str):
        raise MoodleError(message)
    try:
        url, base = urlsplit(value), urlsplit(client.base_url)
    except ValueError:
        raise MoodleError(message) from None
    decoded = unquote(url.path)
    prefix = re.escape(base.path.rstrip("/"))
    match = re.fullmatch(rf"{prefix}/(?:webservice/)?pluginfile\.php/[1-9]\d*/mod_workshop/"
                         rf"submission_attachment/{submission_id}/(.+)", decoded)
    if ((url.scheme, url.netloc) != (base.scheme, base.netloc) or not match or url.fragment
            or "\\" in decoded or any(part in ("", ".", "..") for part in match[1].split("/"))
            or match[1].split("/")[-1] != filename
            or any(key != "forcedownload" or val not in ("0", "1") for key, val in parse_qsl(url.query, keep_blank_values=True))):
        raise MoodleError(message)
    return value


def download_review(client: MoodleClient, course_id: int, cmid: int, assessment_id: int, directory: Path) -> dict:
    if not _id(assessment_id):
        raise MoodleError("Give a positive assessment ID from the assigned peer reviews.")
    workshop, allocations = _assigned(client, course_id, cmid)
    review = next((row for row in allocations if row["id"] == assessment_id), None)
    if review is None:
        raise MoodleError("That assessment is not an assigned peer review for the authenticated reviewer.")
    submission_id = review["submissionid"]
    result = _read(client, "mod_workshop_get_submission", "Moodle denied or could not verify the assigned submission.",
                   submissionid=submission_id)
    submission = result.get("submission")
    if (not isinstance(submission, dict) or submission.get("id") != submission_id
            or submission.get("workshopid") != workshop["id"] or submission.get("example", False) not in (False, 0)):
        raise MoodleError("Moodle did not return the assigned submission for this Workshop.")
    files = submission.get("attachmentfiles")
    if not isinstance(files, list) or not files:
        raise MoodleError("There are no accessible attachments for the assigned review.")

    limit = workshop.get("maxbytes")
    limit = limit if _id(limit) else 50 * 1024 * 1024
    pdfs = []
    for row in files:
        if not isinstance(row, dict):
            raise MoodleError("Moodle returned an invalid assigned attachment.")
        filename, size = row.get("filename"), row.get("filesize")
        if not isinstance(filename, str) or not filename.lower().endswith(".pdf"):
            continue
        if not _id(size) or size > limit:
            raise MoodleError("Moodle could not verify an allowed PDF attachment size.")
        pdfs.append((_attachment_url(client, row.get("fileurl"), submission_id, filename), size))
    if not pdfs:
        raise MoodleError("The assigned review has no accessible PDF attachments.")

    directory.mkdir(parents=True, exist_ok=True)
    local_folder = Path(mkdtemp(prefix=f"workshop-{workshop['id']}-assessment-{assessment_id}-", dir=directory))
    paths: list[Path] = []
    attachments = []
    try:
        for index, (url, size) in enumerate(pdfs, start=1):
            path = local_folder / f"attachment-{index}.pdf"
            paths.append(path)
            written = client.download(url, str(path))
            with path.open("rb") as handle:
                if written != size or handle.read(5) != b"%PDF-":
                    raise MoodleError("Moodle did not return the complete assigned PDF.")
            attachments.append({"path": str(path), "size_bytes": written})
    except (OSError, MoodleError):
        for path in paths:
            path.unlink(missing_ok=True)
        local_folder.rmdir()
        raise MoodleError("The assigned PDF could not be downloaded and verified.") from None
    return {"assessment_id": assessment_id, "status": _review_status(review), "files": attachments}
