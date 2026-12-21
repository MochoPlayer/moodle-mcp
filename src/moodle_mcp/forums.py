"""Read-only Moodle forums, announcements, and discussion threads."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .client import MoodleClient, MoodleError
from .config import Settings, load_course_map
from .grades import _clean_text, _fmt_time
from .sync import now_ts


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def _target_courses(client: MoodleClient, settings: Settings, resolve_course, course: str | int) -> tuple[list[dict], bool]:
    is_all = str(course).strip().lower() == "all"
    if is_all:
        enrolled = client.courses()
        if settings.setup_done and settings.course_ids:
            wanted = set(settings.course_ids)
            return [co for co in enrolled if int(co["id"]) in wanted], True
        return enrolled, True
    return [resolve_course(client, settings, course)], False


def _attachments(items: object) -> list[dict]:
    if not isinstance(items, list):
        return []
    out = []
    for row in items:
        if not isinstance(row, dict):
            continue
        name = row.get("filename")
        if name:
            entry: dict[str, Any] = {"filename": name}
            if row.get("filesize") is not None:
                entry["size"] = row.get("filesize")
            out.append(entry)
    return out


def list_forums(client: MoodleClient, settings: Settings, resolve_course,
                course: str | int = "all", only_announcements: bool = False) -> dict:
    targets, _ = _target_courses(client, settings, resolve_course, course)
    by_id = {int(co["id"]): co for co in targets}
    cmap = load_course_map(settings.master_dir)
    if not by_id:
        return {"count": 0, "forums": [], "checked_at": datetime.fromtimestamp(now_ts()).isoformat()}

    raw_forums = client.forums(list(by_id.keys()))
    rows: list[dict] = []
    for f in raw_forums:
        if not isinstance(f, dict):
            continue
        ftype = f.get("type") or ""
        if only_announcements and ftype != "news":
            continue
        cid = int(f.get("course") or 0)
        co = by_id.get(cid, {})
        sub = cmap.get(cid)
        rows.append({
            "forum_id": f.get("id"),
            "cmid": f.get("cmid"),
            "course_id": cid,
            "course": co.get("fullname") or co.get("shortname") or str(cid),
            "subject": sub.name if sub else None,
            "name": _clean_text(f.get("name")),
            "type": ftype,
            "discussion_count": int(f.get("numdiscussions") or 0),
            "intro": _clean_text(f.get("intro")),
        })
    rows.sort(key=lambda r: ((r["course"] or "").lower(), r["type"] != "news", (r["name"] or "").lower()))
    return {"count": len(rows), "forums": rows, "checked_at": datetime.fromtimestamp(now_ts()).isoformat()}


def _format_discussion(d: dict, forum_meta: dict | None = None, include_message: bool = True) -> dict:
    created = int(d.get("created") or 0)
    modified = int(d.get("timemodified") or d.get("modified") or created)
    item: dict[str, Any] = {
        "discussion_id": d.get("discussion") or d.get("id"),
        "post_id": d.get("id"),
        "subject": _clean_text(d.get("subject") or d.get("name")),
        "author": _clean_text(d.get("userfullname")),
        "created": _fmt_time(created),
        "modified": _fmt_time(modified),
        "modified_ts": modified,
        "replies": int(d.get("numreplies") or 0),
        "pinned": bool(d.get("pinned")),
        "locked": bool(d.get("locked")),
    }
    if forum_meta:
        item["forum_id"] = forum_meta.get("forum_id")
        item["forum_name"] = forum_meta.get("name")
        item["forum_type"] = forum_meta.get("type")
        item["course_id"] = forum_meta.get("course_id")
        item["course"] = forum_meta.get("course")
        item["subject_name"] = forum_meta.get("subject")
    if include_message:
        item["message"] = _clean_text(d.get("message"))
    atts = _attachments(d.get("attachments"))
    if atts:
        item["attachments"] = atts
    return item


def list_forum_discussions(client: MoodleClient, settings: Settings, resolve_course,
                           course: str | int = "all", forum_id: int | None = None,
                           only_announcements: bool = False, limit: int = 15,
                           include_message: bool = True) -> dict:
    cap = max(1, min(int(limit), 50))
    discussions: list[dict] = []
    errors: list[dict] = []

    if forum_id is not None:
        if not _positive_id(forum_id):
            raise MoodleError("Give a positive integer forum_id.", "call list_forums to find the forum_id.")
        res = client.forum_discussions(forum_id, page=0, per_page=cap)
        for d in (res.get("discussions") or []) if isinstance(res, dict) else []:
            if isinstance(d, dict):
                row = _format_discussion(d, {"forum_id": forum_id}, include_message=include_message)
                discussions.append(row)
    else:
        forum_listing = list_forums(client, settings, resolve_course, course=course,
                                    only_announcements=only_announcements)
        forums = forum_listing["forums"]
        multi = len(forums) > 1
        for fm in forums:
            fid = fm.get("forum_id")
            if not _positive_id(fid) or fm.get("discussion_count", 0) == 0:
                continue
            try:
                res = client.forum_discussions(fid, page=0, per_page=cap)
            except MoodleError as e:
                if not multi or e.code in {"invalidtoken", "invalidtokensession"}:
                    raise
                errors.append({"forum_id": fid, "forum_name": fm.get("name"), "course_id": fm.get("course_id"),
                               "error": e.message})
                continue
            for d in (res.get("discussions") or []) if isinstance(res, dict) else []:
                if isinstance(d, dict):
                    discussions.append(_format_discussion(d, fm, include_message=include_message))

    discussions.sort(key=lambda r: (not r["pinned"], -r["modified_ts"]))
    discussions = discussions[:cap]
    for r in discussions:
        r.pop("modified_ts", None)

    out: dict[str, Any] = {
        "count": len(discussions),
        "discussions": discussions,
        "checked_at": datetime.fromtimestamp(now_ts()).isoformat(),
    }
    if errors:
        out["errors"] = errors
    return out


def get_forum_discussion(client: MoodleClient, discussion_id: int) -> dict:
    if not _positive_id(discussion_id):
        raise MoodleError("Give a positive integer discussion_id.",
                          "call list_forum_discussions to find the discussion_id.")
    res = client.discussion_posts(discussion_id)
    if not isinstance(res, dict) or not isinstance(res.get("posts"), list):
        raise MoodleError("Moodle did not return posts for this discussion.",
                          "check the discussion_id with list_forum_discussions.")
    posts: list[dict] = []
    for p in res["posts"]:
        if not isinstance(p, dict):
            continue
        author = p.get("author") if isinstance(p.get("author"), dict) else {}
        urls = p.get("urls") if isinstance(p.get("urls"), dict) else {}
        created_ts = int(p.get("timecreated") or 0)
        entry: dict[str, Any] = {
            "id": p.get("id"),
            "parent_id": p.get("parentid"),
            "subject": _clean_text(p.get("subject")),
            "author": _clean_text(author.get("fullname")),
            "created": _fmt_time(created_ts),
            "modified": _fmt_time(p.get("timemodified")),
            "created_ts": created_ts,
            "message": _clean_text(p.get("message")),
        }
        atts = _attachments(p.get("attachments"))
        if atts:
            entry["attachments"] = atts
        if urls.get("view"):
            entry["url"] = urls["view"]
        posts.append(entry)
    posts.sort(key=lambda r: (r["created_ts"], r["id"] or 0))
    for r in posts:
        r.pop("created_ts", None)

    out: dict[str, Any] = {
        "discussion_id": discussion_id,
        "forum_id": res.get("forumid"),
        "course_id": res.get("courseid"),
        "post_count": len(posts),
        "posts": posts,
    }
    raw_warnings = res.get("warnings")
    if isinstance(raw_warnings, list) and raw_warnings:
        out["warnings"] = [
            _clean_text(w.get("message")) or str(w.get("warningcode") or "")
            for w in raw_warnings if isinstance(w, dict)
        ]
    return out
