"""Small Moodle web-service client (REST, JSON)."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException
from itertools import chain
from typing import Any, BinaryIO
from uuid import uuid4


class MoodleError(Exception):
    """An error with a plain-words message and the next step."""

    def __init__(self, message: str, next_step: str = "", code: str = ""):
        super().__init__(message)
        self.message = message
        self.next_step = next_step
        self.code = code

    def __str__(self) -> str:
        return f"{self.message} Next step: {self.next_step}" if self.next_step else self.message


def _flatten(prefix: str, value: Any, out: list[tuple[str, str]]) -> None:
    if isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _flatten(f"{prefix}[{i}]", v, out)
    elif isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}[{k}]", v, out)
    elif isinstance(value, bool):
        out.append((prefix, "1" if value else "0"))
    elif value is not None:
        out.append((prefix, str(value)))


def plain_error(code: str, raw: str) -> MoodleError:
    if code in {"invalidtoken", "invalidtokensession"}:
        return MoodleError("Moodle says the login token is not valid (it expired or was removed).",
                           "run moodle_login and log in again in the browser.", code)
    if code in {"accessexception", "servicenotavailable", "webservicesnotenabled"}:
        return MoodleError(f"Moodle does not allow this action for the app token ({raw}).",
                           "nothing to fix here; this part of Moodle is closed to the app.", code)
    if code in {"requireloginerror", "errorcoursecontextnotvalid", "notenrolled"}:
        return MoodleError(f"You have no access to this course ({raw}).",
                           "check the course id with list_courses.", code)
    return MoodleError(f"Moodle returned an error: {raw}", "try again; if it repeats, run moodle_status.", code)


class MoodleClient:
    def __init__(self, base_url: str, token: str, timeout: float = 60):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._site: dict | None = None

    # --- web service -----------------------------------------------------
    def call(self, function: str, **params: Any) -> Any:
        fields: list[tuple[str, str]] = [("wstoken", self.token), ("wsfunction", function),
                                         ("moodlewsrestformat", "json")]
        for k, v in params.items():
            _flatten(k, v, fields)
        data = urllib.parse.urlencode(fields).encode()
        url = f"{self.base_url}/webservice/rest/server.php"
        result = self._post_json(urllib.request.Request(url, data=data))
        if isinstance(result, dict) and "exception" in result:
            raise plain_error(result.get("errorcode", ""), result.get("message", ""))
        return result

    def _post_json(self, request: urllib.request.Request) -> Any:
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            raise MoodleError(f"Moodle answered HTTP {e.code}.", "try again later; Moodle may be down.") from None
        except (urllib.error.URLError, TimeoutError, OSError, HTTPException) as e:
            raise MoodleError(f"Cannot reach Moodle ({getattr(e, 'reason', e)}).",
                              "check the internet connection, then try again.") from None
        try:
            return json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise MoodleError("Moodle sent a page that is not data (maybe maintenance).",
                              "try again in a few minutes.") from None

    def upload_draft_pdf(self, file: BinaryIO, filename: str, size: int) -> tuple[int, str]:
        """Upload one PDF to a new Moodle draft area. Return its id and stored filename."""
        boundary = uuid4().hex
        fields = {"token": self.token, "filearea": "draft", "filepath": "/", "itemid": "0"}
        prefix = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                         for key, value in fields.items())
        # Escape characters that can break the multipart header. Moodle cleans the stored name.
        name = filename.replace("\r", "_").replace("\n", "_").replace('"', "_").replace("\\", "_")
        prefix = (prefix + f'--{boundary}\r\nContent-Disposition: form-data; name="file_1"; filename="{name}"\r\n'
                  "Content-Type: application/pdf\r\n\r\n").encode("utf-8")
        suffix = f"\r\n--{boundary}--\r\n".encode("ascii")
        body = chain((prefix,), iter(lambda: file.read(65536), b""), (suffix,))
        request = urllib.request.Request(f"{self.base_url}/webservice/upload.php", data=body, headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(prefix) + size + len(suffix)),
        })
        error = MoodleError("Moodle did not confirm the PDF draft upload.",
                            "check the file and run workshop_submission_status before retrying.")
        try:
            result = self._post_json(request)
        except MoodleError:
            raise error from None
        if not isinstance(result, list) or len(result) != 1 or not isinstance(result[0], dict):
            raise error
        entry = result[0]
        itemid, stored_name = entry.get("itemid"), entry.get("filename")
        if ("error" in entry or "exception" in entry or entry.get("component") != "user"
                or entry.get("filearea") != "draft" or entry.get("filepath") != "/"
                or type(itemid) is not int or itemid <= 0
                or not isinstance(stored_name, str) or not stored_name.lower().endswith(".pdf")):
            raise error
        return itemid, stored_name

    # --- helpers ---------------------------------------------------------
    def site_info(self) -> dict:
        if self._site is None:
            self._site = self.call("core_webservice_get_site_info")
        return self._site

    def courses(self) -> list[dict]:
        uid = self.site_info()["userid"]
        return self.call("core_enrol_get_users_courses", userid=uid)

    def contents(self, course_id: int) -> list[dict]:
        return self.call("core_course_get_contents", courseid=course_id)

    def assignments(self, course_ids: list[int]) -> list[dict]:
        res = self.call("mod_assign_get_assignments", courseids=course_ids)
        return res.get("courses", [])

    def grade_items(self, course_id: int, user_id: int | None = None) -> dict:
        uid = self.site_info()["userid"] if user_id is None else user_id
        return self.call("gradereport_user_get_grade_items", courseid=course_id, userid=uid)

    def grades_table(self, course_id: int, user_id: int | None = None) -> dict:
        uid = self.site_info()["userid"] if user_id is None else user_id
        return self.call("gradereport_user_get_grades_table", courseid=course_id, userid=uid)

    def course_grades_overview(self, user_id: int | None = None) -> list[dict]:
        uid = self.site_info()["userid"] if user_id is None else user_id
        res = self.call("gradereport_overview_get_course_grades", userid=uid)
        return res.get("grades", [])

    def forums(self, course_ids: list[int]) -> list[dict]:
        res = self.call("mod_forum_get_forums_by_courses", courseids=course_ids)
        return res if isinstance(res, list) else []

    def forum_discussions(self, forum_id: int, page: int = 0, per_page: int = 20) -> dict:
        return self.call("mod_forum_get_forum_discussions", forumid=forum_id, page=page, perpage=per_page)

    def discussion_posts(self, discussion_id: int) -> dict:
        return self.call("mod_forum_get_discussion_posts", discussionid=discussion_id)

    def file_url(self, fileurl: str) -> str:
        """Add the token to a pluginfile URL so it downloads without a browser session."""
        if "/pluginfile.php" in fileurl and "/webservice/pluginfile.php" not in fileurl:
            fileurl = fileurl.replace("/pluginfile.php", "/webservice/pluginfile.php", 1)
        sep = "&" if "?" in fileurl else "?"
        return f"{fileurl}{sep}token={urllib.parse.quote(self.token)}"

    def download(self, fileurl: str, dest_tmp: str) -> int:
        """Stream a file to dest_tmp. Returns bytes written."""
        url = self.file_url(fileurl)
        try:
            with urllib.request.urlopen(url, timeout=self.timeout) as r, open(dest_tmp, "wb") as f:
                ctype = r.headers.get("Content-Type", "")
                first = r.read(65536)
                if ctype.startswith("application/json") and first.lstrip().startswith(b"{"):
                    try:
                        err = json.loads(first)
                        if "errorcode" in err or "error" in err:
                            raise plain_error(err.get("errorcode", ""), err.get("error") or err.get("message", ""))
                    except json.JSONDecodeError:
                        pass
                n = 0
                while first:
                    f.write(first)
                    n += len(first)
                    first = r.read(1 << 20)
                return n
        except urllib.error.HTTPError as e:
            raise MoodleError(f"Download failed with HTTP {e.code}.", "run download again later.") from None
        except (urllib.error.URLError, TimeoutError) as e:
            raise MoodleError(f"Download failed ({getattr(e, 'reason', e)}).",
                              "check the internet connection, then run download again.") from None
