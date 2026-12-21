# moodle-mcp

MCP server for UPM Moodle (`https://moodle.upm.es/titulaciones/oficiales`), compatible with OpenAI Codex,
Claude Code, T3 Code, and other MCP clients. An agent uses it to log in, list courses and their contents,
download files (only new ones on the next run), list assignments with due dates, read grades and forums,
and work with Workshops. The owner never types a command: the agent starts the login and asks the setup questions.

## Tools

| Tool | What it does |
|---|---|
| `moodle_status` | Logged in? Token valid? Setup done? Gives the next step in plain words. |
| `moodle_login` | Opens the UPM login in a Chrome window and catches the token by itself. |
| `moodle_logout` | Removes the token from Windows Credential Manager. |
| `moodle_setup_questions` / `moodle_setup_apply` | Questions with options for the agent to ask, then saves the answers. |
| `moodle_open_setup_page` | Opens a local page: login button, course checkboxes, Master folder. |
| `list_courses` | Enrolled courses, their subject and target folder. |
| `get_course_contents(course)` | Sections, activities, files and links of one course. |
| `download(course="all", only_new=True)` | Files to `Master\<subject folder>\Moodle\`. |
| `list_assignments(course="all", due_after="today")` | Assignments with due dates. |
| `get_grades(course="all", only_graded=False)` | Read-only gradebook items (grade, range, percentage, weight, feedback) and course total. |
| `list_forums(course="all", only_announcements=False)` | Read-only list of course forums and announcement boards. |
| `list_forum_discussions(course="all", forum_id=None, only_announcements=False, limit=15, include_message=True)` | Read-only recent discussions and announcements (cleaned text, author, timestamps, reply counts). |
| `get_forum_discussion(discussion_id)` | Read-only full post thread (original message and replies) for one discussion. |
| `workshop_submission_status(course_id, cmid)` | Read-only check of Workshop access, submission settings, and your existing submission. |
| `submit_workshop_pdf(course_id, cmid, pdf_path, title, confirm, content="")` | Create one new Workshop submission with a PDF. Returns the submission ID and whether Moodle lists the attachment. |
| `workshop_peer_reviews(course_id, cmid)` | Read the signed-in user's peer allocations, saved-grade status, reviewing instructions and assessment rubric. Excludes self-assessment. |
| `download_workshop_peer_pdfs(course_id, cmid, assessment_id)` | Copy PDFs from one assigned peer review into the private local MCP cache. Returns neutral local filenames. |

`course` is a course id or part of the course or subject name (accents and case do not matter).

For Workshop tools, `course_id` and `cmid` are integers. Use the activity ID from `get_course_contents`
or the `id` in the Workshop's `view.php?id=...` URL for `cmid`. Check status first. `ready` describes
the Workshop and the signed-in user. `text_required` tells you if you must supply plain text in `content`.
Workshops that require example reviews before submission stay blocked. Moodle's access check can create
review allocations for them.

Use an absolute local path for `pdf_path`. Set `confirm=true` only after the owner approves the exact
Workshop, PDF, title, and any text. If the add result is uncertain, check the submission status before
retrying. A failed add can leave the uploaded PDF in Moodle's draft area.

For peer review, use an assessment ID returned by `workshop_peer_reviews` and read the reviewing
instructions before working on the papers. These tools do not save assessments. Attachments are stored
under `%LOCALAPPDATA%\moodle-mcp\peer-reviews\` with neutral names, outside the course download folder.

## How the login works

No registry change and no copy and paste:

1. Chrome starts with its own profile (`%LOCALAPPDATA%\moodle-mcp\login-browser`) and a DevTools port on 127.0.0.1.
2. It opens Moodle's mobile-app launch page (`admin/tool/mobile/launch.php?service=moodle_mobile_app`).
3. After the UPM login, Moodle answers with a redirect to `moodlemobile://token=...`. The DevTools Fetch
   domain pauses that response, the server reads the token, checks its signature (md5 of site URL + passport)
   and shows a "Login done" page. The window closes by itself.
4. The token goes to Windows Credential Manager (`keyring`, service `moodle-mcp`). It is never written to a file or log.

## Files

- Course map: `Master\moodle-watch.yaml` (`course_id` -> subject `folder`). A related course shell
  (INGENIA) goes to `<folder>\Moodle\<course name>\`. Courses not in the yaml go to
  `Master\Random\Moodle\<course>` or are skipped (setup choice).
- Settings and the download index (no secrets): `%LOCALAPPDATA%\moodle-mcp\settings.json`, `downloads.json`.
- A file is downloaded again only when Moodle reports a new `timemodified` or size, or the local copy is gone.

## Run, test, register

```
uv sync
uv run pytest            # fake Moodle; one test drives real Chrome against a fake launch page
```

### Claude Code

```
claude mcp add moodle --scope user -- uv run --quiet --directory C:\Users\mcast\moodle-mcp moodle-mcp
```

### OpenAI Codex

Register globally in `~/.codex/config.toml`:

```
codex mcp add moodle -- uv run --quiet --directory C:\Users\mcast\moodle-mcp moodle-mcp
```

If cold-starting `uv` or waiting for `moodle_login` / `download` needs longer timeouts, set
`startup_timeout_sec = 60` and `tool_timeout_sec = 300` under `[mcp_servers.moodle]` in `~/.codex/config.toml`:

```toml
[mcp_servers.moodle]
command = "uv"
args = ["run", "--quiet", "--directory", "C:\\Users\\mcast\\moodle-mcp", "moodle-mcp"]
startup_timeout_sec = 60
tool_timeout_sec = 300
```

Verify registration with `codex mcp list` or `codex mcp get moodle`. If you use workspace profiles
(`codex -p <profile>`), include the same `[mcp_servers.moodle]` block in that profile's TOML file.
