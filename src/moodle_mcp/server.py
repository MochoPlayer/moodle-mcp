"""MCP server for UPM Moodle (login, courses, contents, downloads, assignments, grades, forums, workshops)."""
from __future__ import annotations

import json
from typing import Any, Callable

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import config, core, peer_review, setup_page, workshop
from .client import MoodleError

INSTRUCTIONS = """UPM Moodle tools. Start with moodle_status: it says the next step in plain words.
Not logged in -> moodle_login (opens a browser window; the owner logs in; the token is caught by itself).
Setup not done -> moodle_setup_questions, ask the owner using your client's question tool (or directly if none exists), then moodle_setup_apply
(or moodle_open_setup_page for the owner's own page). Never ask the owner to type commands.
For a Workshop PDF, check workshop_submission_status first. Get the owner's approval for the exact
Workshop, PDF, title and any submission text before calling submit_workshop_pdf."""

mcp = MCPServer("moodle", instructions=INSTRUCTIONS)


def _safe(fn: Callable[..., Any], *a, **kw) -> str:
    try:
        return json.dumps(fn(*a, **kw), ensure_ascii=False, indent=1)
    except MoodleError as e:
        return json.dumps({"error": e.message, "next_step": e.next_step}, ensure_ascii=False)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def moodle_status() -> str:
    """Is Moodle ready? Shows login, token check, setup state and the next step in plain words."""
    return _safe(core.status)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True))
def moodle_login(wait_seconds: int = 240) -> str:
    """Open the UPM Moodle login in a browser window and catch the token by itself when the owner logs in.
    Waits up to wait_seconds; the wait goes on in the background (15 min), so check with moodle_status."""
    return _safe(core.login, max(5, min(wait_seconds, 600)))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False))
def moodle_logout() -> str:
    """Remove the stored Moodle token from the system keychain."""
    return _safe(core.logout)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def moodle_setup_questions() -> str:
    """Questions (with options and the recommended pick) to ask the owner: which courses, which folder,
    what to do with courses that have no subject folder. Then call moodle_setup_apply."""
    return _safe(core.setup_questions)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def moodle_setup_apply(course_ids: list[int] | None = None, master_dir: str | None = None,
                       unmatched: str | None = None) -> str:
    """Save the setup answers. course_ids: courses to download. master_dir: base download folder.
    unmatched: 'random' or 'skip' (only used when moodle-watch.yaml exists)."""
    return _safe(core.setup_apply, course_ids, master_dir, unmatched)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False))
def moodle_open_setup_page() -> str:
    """Open the local setup page in the browser (login button, course checkboxes, folder)."""
    return _safe(lambda: {"opened": setup_page.start(open_browser=True)})


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def list_courses() -> str:
    """The owner's enrolled Moodle courses with id, subject and the folder their files go to."""
    return _safe(core.list_courses)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def get_course_contents(course: str) -> str:
    """Sections, activities and files of one course. course: id, or part of the name or subject."""
    return _safe(core.get_course_contents, course)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True))
def download(course: str = "all", only_new: bool = True) -> str:
    """Download course files into the configured download folder. course: id, name part, or 'all'
    (the courses chosen in setup). only_new=True skips files already downloaded and unchanged."""
    return _safe(core.download, course, only_new)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def list_assignments(course: str = "all", due_after: str = "today") -> str:
    """Assignments with due dates. course: id, name part or 'all'. due_after: 'today', 'all' or YYYY-MM-DD."""
    return _safe(core.list_assignments, course, due_after)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def get_grades(course: str = "all", only_graded: bool = False) -> str:
    """Read-only gradebook items and course totals (grade, range, percentage, weight, feedback).
    course: id, name part, subject or 'all' (the courses chosen in setup, or all enrolled).
    only_graded=True returns only items with a grade or feedback."""
    return _safe(core.get_grades, course, only_graded)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def list_forums(course: str = "all", only_announcements: bool = False) -> str:
    """Read-only list of forums and announcement boards. course: id, name part, subject or 'all'.
    only_announcements=True returns only course announcement/news forums."""
    return _safe(core.list_forums, course, only_announcements)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def list_forum_discussions(course: str = "all", forum_id: int | None = None,
                           only_announcements: bool = False, limit: int = 15,
                           include_message: bool = True) -> str:
    """Read-only recent discussions and announcements from Moodle forums. Pass forum_id for one forum,
    or course (id, name part, subject or 'all'). only_announcements=True reads only news/avisos forums."""
    return _safe(core.list_forum_discussions, course, forum_id, only_announcements, limit, include_message)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def get_forum_discussion(discussion_id: int) -> str:
    """Read-only full thread (all posts and replies) of one Moodle forum discussion."""
    return _safe(core.get_forum_discussion, discussion_id)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def workshop_submission_status(course_id: int, cmid: int) -> str:
    """Check Workshop readiness and your existing submission. cmid is the activity id in view.php?id=.
    This read-only check takes no file and makes no submission."""
    return _safe(workshop.submission_status, course_id, cmid)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True))
def submit_workshop_pdf(course_id: int, cmid: int, pdf_path: str, title: str, confirm: bool, content: str = "") -> str:
    """Create a new Workshop submission with one PDF. cmid is the activity id in view.php?id=.
    Give an absolute local pdf_path. Supply plain text in content if the Workshop requires it.
    Set confirm=true only after the owner approves this exact submission."""
    return _safe(workshop.submit_pdf, course_id, cmid, pdf_path, title, confirm, content)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
def workshop_peer_reviews(course_id: int, cmid: int) -> str:
    """List the signed-in user's assigned peer reviews, assessment statuses and rubric. Excludes their own paper."""
    return _safe(lambda: peer_review.list_reviews(core.client(), course_id, cmid))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True))
def download_workshop_peer_pdfs(course_id: int, cmid: int, assessment_id: int) -> str:
    """Read an assigned review's PDF attachments into a private local cache. Makes no changes in Moodle."""
    return _safe(lambda: peer_review.download_review(core.client(), course_id, cmid, assessment_id,
                                                   config.home() / "peer-reviews"))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
