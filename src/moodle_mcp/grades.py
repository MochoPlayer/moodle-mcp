"""Read-only Moodle gradebook items and course totals."""
from __future__ import annotations

import math
import re
from datetime import datetime
from html.parser import HTMLParser
from typing import Any

from .client import MoodleClient, MoodleError
from .config import Settings, load_course_map
from .sync import now_ts

_CAT_ID_RE = re.compile(r"^cat_(\d+)_\d+$")


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("script", "style"):
            self.hidden = True
        elif tag in ("p", "br", "li", "tr", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.hidden = False

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def _clean_text(value: object) -> str:
    if not isinstance(value, str) or not value:
        return ""
    parser = _HTMLText()
    parser.feed(value)
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line)


def _fmt_time(ts: object) -> str:
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or ts <= 0:
        return ""
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        n = float(value)
    except (ValueError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def _fmt_num(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:g}"


def _parse_category_names(table_res: Any) -> tuple[dict[int, str], int | None]:
    """Extract category_id -> category_name and the root category id from grades_table."""
    names: dict[int, str] = {}
    root_id: int | None = None
    tables = table_res.get("tables") if isinstance(table_res, dict) else None
    if not isinstance(tables, list) or not tables or not isinstance(tables[0], dict):
        return names, root_id
    for row in tables[0].get("tabledata") or []:
        if not isinstance(row, dict):
            continue
        cell = row.get("itemname")
        if not isinstance(cell, dict):
            continue
        match = _CAT_ID_RE.match(str(cell.get("id") or ""))
        if not match:
            continue
        cat_id = int(match.group(1))
        label = _clean_text(cell.get("content"))
        if label:
            names[cat_id] = label
        if root_id is None and not row.get("parentcategories"):
            root_id = cat_id
    return names, root_id


def _is_graded(item: dict) -> bool:
    return (
        item.get("grade") is not None
        or item.get("grade_formatted", "") not in ("", "-")
        or bool(item.get("feedback"))
    )


def _format_grade_item(raw: dict, cat_names: dict[int, str], root_cat_id: int | None) -> dict:
    item_type = raw.get("itemtype") or ""
    item_instance = raw.get("iteminstance")
    name = _clean_text(raw.get("itemname"))
    if not name:
        if item_type == "course":
            name = "Total del curso"
        elif item_type == "category":
            cat_label = cat_names.get(item_instance) if isinstance(item_instance, int) else None
            idnum = _clean_text(raw.get("idnumber"))
            if cat_label:
                name = f"Total {cat_label}"
            elif idnum:
                name = f"Total {idnum}"
            else:
                name = "Total categoría"

    grade = _number(raw.get("graderaw"))
    grade_fmt = _clean_text(raw.get("gradeformatted")) or "-"
    gmin = _number(raw.get("grademin"))
    gmax = _number(raw.get("grademax"))
    rng = _clean_text(raw.get("rangeformatted"))
    if not rng and gmin is not None and gmax is not None:
        rng = f"{_fmt_num(gmin)}–{_fmt_num(gmax)}"

    pct_fmt = _clean_text(raw.get("percentageformatted"))
    if pct_fmt == "-":
        pct_fmt = ""
    pct: float | None = None
    if grade is not None and not raw.get("scaleid") and gmin is not None and gmax is not None and gmax > gmin:
        pct = round((grade - gmin) / (gmax - gmin) * 100.0, 2)
        if not pct_fmt:
            pct_fmt = f"{pct:.2f} %"
    elif pct_fmt:
        pct = _number(pct_fmt.rstrip("%").strip().replace(",", "."))

    feedback = _clean_text(raw.get("feedback"))
    item: dict[str, Any] = {
        "id": raw.get("id"),
        "name": name,
        "type": item_type,
        "grade": grade,
        "grade_formatted": grade_fmt,
        "min": gmin,
        "max": gmax,
        "range": rng,
        "percentage": pct,
        "percentage_formatted": pct_fmt,
        "feedback": feedback,
        "graded_at": _fmt_time(raw.get("gradedategraded")),
    }
    if raw.get("itemmodule"):
        item["module"] = raw["itemmodule"]
    if raw.get("cmid"):
        item["cmid"] = raw["cmid"]
    cat_id = raw.get("categoryid")
    if isinstance(cat_id, int) and cat_id in cat_names and cat_id != root_cat_id:
        item["category"] = cat_names[cat_id]
    weight = _number(raw.get("weightraw"))
    weight_fmt = _clean_text(raw.get("weightformatted"))
    if weight is not None:
        item["weight"] = weight
    if weight_fmt:
        item["weight_formatted"] = weight_fmt
    submitted_at = _fmt_time(raw.get("gradedatesubmitted"))
    if submitted_at:
        item["submitted_at"] = submitted_at
    if raw.get("gradeishidden") or raw.get("gradehiddenbydate"):
        item["hidden"] = True
    return item


def _course_total_summary(item: dict) -> dict:
    return {
        "grade": item["grade"],
        "grade_formatted": item["grade_formatted"],
        "min": item["min"],
        "max": item["max"],
        "range": item["range"],
        "percentage": item["percentage"],
        "percentage_formatted": item["percentage_formatted"],
        "feedback": item["feedback"],
        "graded_at": item["graded_at"],
    }


def course_grades(client: MoodleClient, course: dict, subject: str | None = None,
                  only_graded: bool = False, user_id: int | None = None) -> dict:
    cid = int(course["id"])
    cname = course.get("fullname") or course.get("shortname") or str(cid)
    uid = client.site_info()["userid"] if user_id is None else user_id
    res = client.grade_items(cid, uid)
    usergrades = res.get("usergrades") if isinstance(res, dict) else None
    ug = None
    if isinstance(usergrades, list):
        ug = next((row for row in usergrades if isinstance(row, dict) and row.get("userid") == uid), None)
        if ug is None and usergrades and isinstance(usergrades[0], dict):
            ug = usergrades[0]
    raw_items = [row for row in (ug.get("gradeitems") or []) if isinstance(row, dict)] if ug else []

    cat_names: dict[int, str] = {}
    root_cat_id: int | None = None
    needs_table = (
        (ug is not None and (ug.get("maxdepth") or 0) > 2)
        or any(it.get("itemtype") == "category" and not _clean_text(it.get("itemname")) for it in raw_items)
    )
    if needs_table:
        try:
            cat_names, root_cat_id = _parse_category_names(client.grades_table(cid, uid))
        except MoodleError as e:
            if e.code in {"invalidtoken", "invalidtokensession"}:
                raise

    if root_cat_id is None:
        course_row = next((it for it in raw_items if it.get("itemtype") == "course"), None)
        if course_row and isinstance(course_row.get("iteminstance"), int):
            root_cat_id = course_row["iteminstance"]

    course_total: dict | None = None
    all_items: list[dict] = []
    for raw in raw_items:
        formatted = _format_grade_item(raw, cat_names, root_cat_id)
        if raw.get("itemtype") == "course":
            course_total = _course_total_summary(formatted)
        else:
            all_items.append(formatted)

    graded_count = sum(1 for it in all_items if _is_graded(it))
    items = [it for it in all_items if _is_graded(it)] if only_graded else all_items

    out: dict[str, Any] = {
        "course_id": cid,
        "course": cname,
        "subject": subject,
        "course_total": course_total,
        "graded_count": graded_count,
        "item_count": len(all_items),
        "items": items,
    }
    raw_warnings = res.get("warnings") if isinstance(res, dict) else None
    if isinstance(raw_warnings, list) and raw_warnings:
        out["warnings"] = [
            _clean_text(w.get("message")) or str(w.get("warningcode") or "")
            for w in raw_warnings if isinstance(w, dict)
        ]
    return out


def get_grades(client: MoodleClient, settings: Settings, resolve_course,
               course: str | int = "all", only_graded: bool = False) -> dict:
    cmap = load_course_map(settings.master_dir)
    is_all = str(course).strip().lower() == "all"
    if is_all:
        enrolled = client.courses()
        if settings.setup_done and settings.course_ids:
            wanted = set(settings.course_ids)
            targets = [co for co in enrolled if int(co["id"]) in wanted]
        else:
            targets = enrolled
    else:
        targets = [resolve_course(client, settings, course)]

    uid = client.site_info()["userid"]
    results: list[dict] = []
    for co in targets:
        cid = int(co["id"])
        sub = cmap.get(cid)
        sub_name = sub.name if sub else None
        try:
            results.append(course_grades(client, co, subject=sub_name, only_graded=only_graded, user_id=uid))
        except MoodleError as e:
            if not is_all or e.code in {"invalidtoken", "invalidtokensession"}:
                raise
            results.append({
                "course_id": cid,
                "course": co.get("fullname") or co.get("shortname") or str(cid),
                "subject": sub_name,
                "error": e.message,
            })

    return {
        "course_count": len(results),
        "courses": results,
        "checked_at": datetime.fromtimestamp(now_ts()).isoformat(),
    }
