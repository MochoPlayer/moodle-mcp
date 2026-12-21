"""A fake Moodle: the web-service functions and files the server uses, plus the mobile launch page."""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import urllib.parse
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "fake-token-123"
WORKSHOP_FUNCTIONS = ("mod_workshop_get_workshops_by_courses", "mod_workshop_get_workshop_access_information",
                      "mod_workshop_get_submissions", "mod_workshop_add_submission")
GRADE_FUNCTIONS = ("gradereport_user_get_grade_items", "gradereport_user_get_grades_table",
                   "gradereport_overview_get_course_grades")
FORUM_FUNCTIONS = ("mod_forum_get_forums_by_courses", "mod_forum_get_forum_discussions",
                   "mod_forum_get_discussion_posts")

COURSES = [
    {"id": 2702, "fullname": "05AZ. MII - Sistemas Integrados de Fabricación", "shortname": "SIF"},
    {"id": 736, "fullname": "Dirección financiera", "shortname": "DF"},
    {"id": 3692, "fullname": "DSE", "shortname": "DSE"},
]

FILES = {
    "/1/mod_resource/content/1/Tema1.pdf": b"%PDF tema 1",
    "/2/mod_folder/content/0/sub/Datos.xlsx": b"xlsx data",
    "/2/mod_folder/content/0/Guia.pdf": b"%PDF guia",
    "/3/mod_assign/introattachment/0/Enunciado.pdf": b"%PDF enunciado",
    "/4/mod_resource/content/1/DF1-Contabilidad.pdf": b"%PDF df1",
}


class FakeMoodle:
    def __init__(self):
        self.calls: list[str] = []
        self.downloads: list[str] = []
        self.timemodified = 1_700_000_000
        self.extra_file = False
        self.lose_return = False  # SSO that lands on /my/ the first time
        self.launch_visits = 0
        self.workshop = {"id": 42, "course": 2702, "coursemodule": 61, "name": "Test Workshop", "phase": 20,
                         "useexamples": False, "examplesmode": 0, "submissiontypefile": 2, "submissiontypetext": 1,
                         "nattachments": 1, "maxbytes": 1_000_000, "submissionfiletypes": ".pdf", "submissionend": 0}
        self.workshop_submission = None
        self.uploadfiles = True
        self.drafts = {}
        self.upload_response = None
        self.grade_errors: dict[int, dict] = {}
        self.grades_table_error: dict | None = None
        self.grade_items: dict[int, dict] = self._default_grade_items()
        self.grades_tables: dict[int, dict] = self._default_grades_tables()
        self.forum_errors: dict[int, dict] = {}
        self.forums_data: list[dict] = self._default_forums()
        self.discussions_data: dict[int, list[dict]] = self._default_discussions()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.posts_data: dict[int, dict] = self._default_posts()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def _file(self, path: str, name: str, filepath: str = "/") -> dict:
        return {"type": "file", "filename": name, "filepath": filepath, "filesize": len(FILES[path]),
                "fileurl": f"{self.url}/webservice/pluginfile.php{path}?forcedownload=1",
                "timemodified": self.timemodified}

    def contents(self, cid: int) -> list:
        if cid == 2702:
            mods = [
                {"id": 1, "name": "Tema 1 slides", "modname": "resource",
                 "contents": [self._file("/1/mod_resource/content/1/Tema1.pdf", "Tema1.pdf")]},
                {"id": 2, "name": "Material: extra", "modname": "folder",
                 "contents": [self._file("/2/mod_folder/content/0/Guia.pdf", "Guia.pdf"),
                              self._file("/2/mod_folder/content/0/sub/Datos.xlsx", "Datos.xlsx", "/sub/")]},
                {"id": 9, "name": "Web", "modname": "url",
                 "contents": [{"type": "url", "fileurl": "https://example.org"}]},
            ]
            if self.extra_file:
                FILES["/5/mod_resource/content/1/Tema2.pdf"] = b"%PDF tema 2"
                mods.append({"id": 5, "name": "Tema 2", "modname": "resource",
                             "contents": [self._file("/5/mod_resource/content/1/Tema2.pdf", "Tema2.pdf")]})
            return [{"id": 10, "name": "Tema 1: Sistemas", "modules": mods}]
        if cid == 736:
            return [{"id": 20, "name": "General", "modules": [
                {"id": 4, "name": "DF1", "modname": "resource",
                 "contents": [self._file("/4/mod_resource/content/1/DF1-Contabilidad.pdf", "DF1-Contabilidad.pdf")]}]}]
        return [{"id": 30, "name": "General", "modules": []}]

    def _default_grade_items(self) -> dict[int, dict]:
        return {
            736: {
                "usergrades": [{
                    "courseid": 736, "userid": 7, "userfullname": "Test Student", "maxdepth": 2,
                    "gradeitems": [
                        {"id": 46009, "itemname": "Entrega GMC", "itemtype": "mod", "itemmodule": "assign",
                         "cmid": 200547, "categoryid": 7183, "graderaw": None, "gradeformatted": "-",
                         "grademin": 0, "grademax": 10, "rangeformatted": "0&ndash;10",
                         "weightraw": 0, "weightformatted": "0,00 %", "feedback": ""},
                        {"id": 46010, "itemname": "NOTAS PE1", "itemtype": "mod", "itemmodule": "assign",
                         "cmid": 200548, "categoryid": 7183, "graderaw": 6.5, "gradeformatted": "6,50",
                         "grademin": 0, "grademax": 10, "rangeformatted": "0&ndash;10",
                         "weightraw": 1, "weightformatted": "100,00 %",
                         "gradedategraded": 1_795_516_863, "feedback": "<p>Buen examen &amp; claro</p>"},
                    ],
                }],
                "warnings": [],
            },
            2702: {
                "usergrades": [{
                    "courseid": 2702, "userid": 7, "userfullname": "Test Student", "maxdepth": 3,
                    "gradeitems": [
                        {"id": 101, "itemname": "Diagramas P&amp;ID", "itemtype": "mod", "itemmodule": "assign",
                         "cmid": 55, "categoryid": 920, "graderaw": 8.5,
                         "gradeformatted": '<i class="icon fa fa-check" title="Aprobado"></i>8,5',
                         "grademin": 0, "grademax": 10, "rangeformatted": "0&ndash;10",
                         "gradedatesubmitted": 1_795_500_000, "gradedategraded": 1_795_510_000, "feedback": ""},
                        {"id": 102, "itemname": "Revisor EC1", "itemtype": "manual", "categoryid": 920,
                         "scaleid": 12, "graderaw": 4, "gradeformatted": "PB", "feedback": ""},
                        {"id": 103, "itemname": "", "itemtype": "category", "iteminstance": 920, "idnumber": "EC",
                         "graderaw": 8.5, "gradeformatted": "8,50", "grademin": 0, "grademax": 10, "feedback": ""},
                        {"id": 104, "itemname": "Top level task", "itemtype": "manual", "categoryid": 900,
                         "graderaw": None, "gradeformatted": "-", "grademin": 0, "grademax": 10, "feedback": ""},
                        {"id": 105, "itemname": None, "itemtype": "course", "iteminstance": 900,
                         "graderaw": 8.75, "gradeformatted": "8,75", "grademin": 0, "grademax": 10,
                         "rangeformatted": "0&ndash;10", "gradedategraded": 1_795_520_000, "feedback": ""},
                    ],
                }],
                "warnings": [],
            },
            3692: {
                "usergrades": [{
                    "courseid": 3692, "userid": 7, "userfullname": "Test Student", "maxdepth": 2,
                    "gradeitems": [
                        {"id": 201, "itemname": "Final exam", "itemtype": "manual", "categoryid": 300,
                         "graderaw": None, "gradeformatted": "-", "grademin": 0, "grademax": 10, "feedback": ""},
                    ],
                }],
                "warnings": [],
            },
        }

    def _default_grades_tables(self) -> dict[int, dict]:
        return {
            2702: {
                "tables": [{
                    "courseid": 2702, "userid": 7,
                    "tabledata": [
                        {"itemname": {"id": "cat_900_7", "class": "level1 category",
                                      "content": "<div><span>Sistemas Integrados</span></div>"},
                         "parentcategories": []},
                        {"itemname": {"id": "cat_920_7", "class": "level2 category",
                                      "content": '<div><a href="#"><i title="Colapsar"></i></a><span>Evaluación Continua</span></div>'},
                         "parentcategories": [900]},
                    ],
                }],
                "warnings": [],
            },
        }

    def _default_forums(self) -> list[dict]:
        return [
            {"id": 4444, "course": 736, "cmid": 200456, "type": "news", "name": "Novedades",
             "intro": "<p>Avisos oficiales</p>", "numdiscussions": 2},
            {"id": 4445, "course": 736, "cmid": 200457, "type": "general", "name": "Foro de dudas",
             "intro": "", "numdiscussions": 1},
            {"id": 2701, "course": 2702, "cmid": 10010, "type": "news", "name": "Avisos SIF",
             "intro": "", "numdiscussions": 0},
        ]

    def _default_discussions(self) -> dict[int, list[dict]]:
        return {
            4444: [
                {"id": 501, "discussion": 901, "name": "Cambio de aula &amp; hora", "subject": "Cambio de aula &amp; hora",
                 "message": "<p>Hola a todos</p><p>Pasamos al aula <b>B2</b>.</p>", "userfullname": "Prof. García",
                 "created": 1_796_000_000, "timemodified": 1_796_100_000, "numreplies": 1, "pinned": True,
                 "locked": False, "attachments": [{"filename": "plano.pdf", "filesize": 1234}]},
                {"id": 500, "discussion": 900, "name": "Bienvenida", "subject": "Bienvenida",
                 "message": "<p>Bienvenidos al curso.</p>", "userfullname": "Prof. García",
                 "created": 1_790_000_000, "timemodified": 1_790_000_000, "numreplies": 0, "pinned": False,
                 "locked": True, "attachments": []},
            ],
            4445: [
                {"id": 510, "discussion": 910, "name": "Duda Tema 3", "subject": "Duda Tema 3",
                 "message": "<p>¿Entra el ejercicio 4?</p>", "userfullname": "Alumno Test",
                 "created": 1_796_200_000, "timemodified": 1_796_200_000, "numreplies": 0, "pinned": False,
                 "locked": False, "attachments": []},
            ],
        }

    def _default_posts(self) -> dict[int, dict]:
        return {
            901: {
                "forumid": 4444, "courseid": 736, "warnings": [],
                "posts": [
                    {"id": 502, "parentid": 501, "subject": "Re: Cambio de aula",
                     "message": "<p>Gracias profesor.</p>", "author": {"fullname": "Test Student"},
                     "timecreated": 1_796_100_000, "timemodified": 1_796_100_000, "attachments": [],
                     "urls": {"view": f"{self.url}/mod/forum/discuss.php?d=901#p502"}},
                    {"id": 501, "parentid": None, "subject": "Cambio de aula &amp; hora",
                     "message": "<p>Pasamos al aula <b>B2</b>.</p>", "author": {"fullname": "Prof. García"},
                     "timecreated": 1_796_000_000, "timemodified": 1_796_000_000,
                     "attachments": [{"filename": "plano.pdf", "filesize": 1234}],
                     "urls": {"view": f"{self.url}/mod/forum/discuss.php?d=901#p501"}},
                ],
            }
        }

    def ws(self, fn: str, params: dict) -> object:
        self.calls.append(fn)
        if params.get("wstoken") != TOKEN:
            return {"exception": "moodle_exception", "errorcode": "invalidtoken", "message": "Invalid token"}
        if fn == "core_webservice_get_site_info":
            return {"userid": 7, "fullname": "Test Student", "sitename": "Fake Moodle", "downloadfiles": 1,
                    "uploadfiles": self.uploadfiles,
                    "functions": [{"name": n} for n in ("core_enrol_get_users_courses", "core_course_get_contents",
                                                         "mod_assign_get_assignments", *GRADE_FUNCTIONS,
                                                         *FORUM_FUNCTIONS, *WORKSHOP_FUNCTIONS)]}
        if fn == "core_enrol_get_users_courses":
            return COURSES
        if fn == "core_course_get_contents":
            return self.contents(int(params["courseid"]))
        if fn == "mod_assign_get_assignments":
            ids = {int(v) for k, v in params.items() if k.startswith("courseids[")}
            out = []
            if 2702 in ids:
                out.append({"id": 2702, "fullname": COURSES[0]["fullname"], "assignments": [
                    {"id": 1, "cmid": 3, "name": "Práctica 1", "duedate": 4_102_444_800, "cutoffdate": 0,
                     "allowsubmissionsfromdate": 0,
                     "introattachments": [self._file("/3/mod_assign/introattachment/0/Enunciado.pdf", "Enunciado.pdf")]},
                    {"id": 2, "cmid": 4, "name": "Old task", "duedate": 1_000_000_000, "cutoffdate": 0,
                     "allowsubmissionsfromdate": 0, "introattachments": []},
                ]})
            return {"courses": out, "warnings": []}
        if fn == "gradereport_user_get_grade_items":
            cid = int(params["courseid"])
            if cid in self.grade_errors:
                return self.grade_errors[cid]
            return self.grade_items.get(cid, {"usergrades": [], "warnings": []})
        if fn == "gradereport_user_get_grades_table":
            if self.grades_table_error is not None:
                return self.grades_table_error
            cid = int(params["courseid"])
            return self.grades_tables.get(cid, {"tables": [], "warnings": []})
        if fn == "gradereport_overview_get_course_grades":
            grades = []
            for co in COURSES:
                cid = co["id"]
                ug = (self.grade_items.get(cid, {}).get("usergrades") or [{}])[0]
                total = next((it for it in ug.get("gradeitems", []) if it.get("itemtype") == "course"), None)
                grades.append({
                    "courseid": cid,
                    "grade": total["gradeformatted"] if total else "-",
                    "rawgrade": str(total["graderaw"]) if total and total.get("graderaw") is not None else None,
                })
            return {"grades": grades, "warnings": []}
        if fn == "mod_forum_get_forums_by_courses":
            ids = {int(v) for k, v in params.items() if k.startswith("courseids[")}
            return [f for f in self.forums_data if f["course"] in ids]
        if fn == "mod_forum_get_forum_discussions":
            fid = int(params["forumid"])
            if fid in self.forum_errors:
                return self.forum_errors[fid]
            per_page = int(params.get("perpage") or 20)
            return {"discussions": self.discussions_data.get(fid, [])[:per_page], "warnings": []}
        if fn == "mod_forum_get_discussion_posts":
            did = int(params["discussionid"])
            return self.posts_data.get(did, {"posts": [], "forumid": 0, "courseid": 0, "warnings": []})
        if fn == "mod_workshop_get_workshops_by_courses":
            workshops = [self.workshop] if int(params["courseids[0]"]) == self.workshop["course"] else []
            return {"workshops": workshops, "warnings": []}
        if fn in WORKSHOP_FUNCTIONS:
            assert params["workshopid"] == str(self.workshop["id"])
            if fn == "mod_workshop_get_workshop_access_information":
                return {"cansubmit": True, "creatingsubmissionallowed": self.workshop["phase"] == 20,
                        "examplesassessedbeforesubmission": True, "warnings": []}
            if fn == "mod_workshop_get_submissions":
                assert params["userid"] == "7"
                rows = [self.workshop_submission] if self.workshop_submission else []
                return {"submissions": rows, "totalcount": len(rows), "totalfilesize": 0, "warnings": []}
            draft = self.drafts.get(int(params["attachmentsid"]))
            if self.workshop["phase"] != 20 or self.workshop_submission or draft is None:
                return {"status": False, "warnings": [{"warningcode": "fielderror"}]}
            assert params["inlineattachmentsid"] == "0" and params["contentformat"] == "2"
            filename, content = draft
            self.workshop_submission = {"id": 91, "authorid": 7, "title": params["title"],
                                        "content": params.get("content", ""),
                                        "attachmentfiles": [{"filename": filename, "filesize": len(content)}]}
            return {"status": True, "submissionid": 91, "warnings": []}
        return {"exception": "webservice_access_exception", "errorcode": "accessexception", "message": "no"}

    def upload(self, content_type: str, body: bytes) -> object:
        self.calls.append("/webservice/upload.php")
        header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii")
        message = BytesParser(policy=policy.default).parsebytes(header + body)
        parts = {p.get_param("name", header="Content-Disposition"): p for p in message.iter_parts()}
        fields = {name: part.get_payload(decode=True) for name, part in parts.items() if not part.get_filename()}
        assert fields == {"token": TOKEN.encode(), "itemid": b"0", "filearea": b"draft", "filepath": b"/"}
        part = parts["file_1"]
        assert part.get_content_type() == "application/pdf"
        if self.upload_response is not None:
            return self.upload_response
        draft_id = 100 + len(self.drafts)
        filename = part.get_filename()
        self.drafts[draft_id] = (filename, part.get_payload(decode=True))
        return [{"component": "user", "filearea": "draft", "filepath": "/", "itemid": draft_id, "filename": filename}]

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body: bytes, ctype="application/json", headers=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n)
                if self.path == "/webservice/upload.php":
                    return self._send(200, json.dumps(fake.upload(self.headers["Content-Type"], body)).encode())
                if self.path.startswith("/webservice/rest/server.php"):
                    params = dict(urllib.parse.parse_qsl(body.decode()))
                    return self._send(200, json.dumps(fake.ws(params.get("wsfunction", ""), params)).encode())
                self._send(404, b"{}")

            def do_GET(self):
                u = urllib.parse.urlparse(self.path)
                q = dict(urllib.parse.parse_qsl(u.query))
                if u.path.startswith("/webservice/pluginfile.php"):
                    if q.get("token") != TOKEN:
                        return self._send(403, json.dumps({"error": "bad token", "errorcode": "invalidtoken"}).encode())
                    path = u.path[len("/webservice/pluginfile.php"):]
                    fake.downloads.append(path)
                    return self._send(200, FILES[path], "application/octet-stream")
                if u.path == "/my/":
                    return self._send(200, b"<html><title>Dashboard</title></html>", "text/html")
                if u.path == "/admin/tool/mobile/launch.php":
                    fake.launch_visits += 1
                    if fake.lose_return and fake.launch_visits == 1:
                        return self._send(303, b"", "text/html", {"Location": f"{fake.url}/my/"})
                    sig = hashlib.md5((fake.url + q["passport"]).encode()).hexdigest()
                    raw = base64.b64encode(f"{sig}:::{TOKEN}:::private".encode()).decode()
                    return self._send(303, b"", "text/html", {"Location": f"moodlemobile://token={raw}"})
                self._send(404, b"not found", "text/plain")

        return H
