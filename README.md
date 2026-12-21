# moodle-mcp

MCP server for UPM Moodle (`https://moodle.upm.es/titulaciones/oficiales`), compatible with **Claude Code**, **Claude Desktop**, **OpenAI Codex**, **T3 Code**, and any local MCP client.

100 % local on Windows, macOS, and Linux: your credentials never leave your computer and are stored only in your OS keychain (`keyring`).

> **Landing page & 30-second installer:** https://mochoplayer.github.io/moodle-mcp/

## Install in 30 seconds

### Option 1 — Copy & paste this prompt into Claude Code or Codex (easiest)

> Instala el servidor MCP de Moodle desde `https://github.com/MochoPlayer/moodle-mcp` usando `uvx` (instala `uv` primero si no lo tengo), regístralo como servidor MCP `"moodle"` y ejecuta `moodle_login` para conectar mi cuenta de Moodle UPM.

### Option 2 — One-line install with `uvx` (no `git clone` needed)

Requires [`uv`](https://docs.astral.sh/uv/) and Google Chrome, Chromium, or Edge.

**Claude Code:**
```bash
claude mcp add moodle --scope user -- uvx --from git+https://github.com/MochoPlayer/moodle-mcp moodle-mcp
```

**OpenAI Codex:**
```bash
codex mcp add moodle -- uvx --from git+https://github.com/MochoPlayer/moodle-mcp moodle-mcp
```

For slow cold starts or long downloads in Codex, you can increase timeouts under `[mcp_servers.moodle]` in `~/.codex/config.toml`:
```toml
[mcp_servers.moodle]
command = "uvx"
args = ["--from", "git+https://github.com/MochoPlayer/moodle-mcp", "moodle-mcp"]
startup_timeout_sec = 60
tool_timeout_sec = 300
```

**Claude Desktop** (`claude_desktop_config.json`):
```json
{
  "mcpServers": {
    "moodle": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/MochoPlayer/moodle-mcp", "moodle-mcp"]
    }
  }
}
```

> **Other Moodle universities:** set `MOODLE_MCP_BASE_URL` to your university's Moodle base URL if it enables the standard Moodle Mobile web service.

## Tools

| Tool | What it does |
|---|---|
| `moodle_status` | Logged in? Token valid? Setup done? Gives the next step in plain words. |
| `moodle_login` | Opens the UPM login in an isolated Chrome/Edge window and catches the token automatically. |
| `moodle_logout` | Removes the token from the system keychain. |
| `moodle_setup_questions` / `moodle_setup_apply` | Questions with options to pick courses and download folder, then saves the answers. |
| `moodle_open_setup_page` | Opens a local setup page in your browser (login button, course checkboxes, folder). |
| `list_courses` | Enrolled courses and target download folders. |
| `get_course_contents(course)` | Sections, activities, files and links of one course. |
| `download(course="all", only_new=True)` | Incremental download of course files (skips unchanged files on later runs). |
| `list_assignments(course="all", due_after="today")` | Assignments with due dates. |
| `get_grades(course="all", only_graded=False)` | Read-only gradebook items (grade, range, percentage, weight, feedback) and course total. |
| `list_forums(course="all", only_announcements=False)` | Read-only list of course forums and announcement boards. |
| `list_forum_discussions(course="all", forum_id=None, only_announcements=False, limit=15, include_message=True)` | Read-only recent discussions and announcements (cleaned text, author, timestamps, reply counts). |
| `get_forum_discussion(discussion_id)` | Read-only full post thread (original message and replies) for one discussion. |
| `workshop_submission_status(course_id, cmid)` | Read-only check of Workshop access, submission settings, and your existing submission. |
| `submit_workshop_pdf(course_id, cmid, pdf_path, title, confirm, content="")` | Create one new Workshop submission with a PDF (`confirm=true` required after owner approval). |
| `workshop_peer_reviews(course_id, cmid)` | Read assigned peer review allocations, saved-grade status, instructions and rubric. Excludes self-assessment. |
| `download_workshop_peer_pdfs(course_id, cmid, assessment_id)` | Copy PDFs from one assigned peer review into a private local cache with neutral filenames. |

`course` is a course id or part of the course name (accents and case do not matter).

### Workshop safety rules

- For Workshop tools, `course_id` and `cmid` are integers (use the activity ID from `get_course_contents` or `view.php?id=...`).
- Always check `workshop_submission_status` first. Workshops requiring example reviews before submission stay blocked.
- Use an absolute local path for `pdf_path`, and set `confirm=true` only after explicit owner approval.
- Peer review tools are strictly read-only (they never save or submit grades for peers) and store attachments in a private cache with neutral names (`attachment-1.pdf`).

## How login & privacy work

No browser registry changes, no third-party servers, and no copy-pasting tokens:

1. Chrome/Edge starts with an isolated profile and a local DevTools port on `127.0.0.1` only.
2. It opens Moodle's official mobile-app launch page (`admin/tool/mobile/launch.php?service=moodle_mobile_app`).
3. After you log in through UPM SSO, Moodle redirects to `moodlemobile://token=...`. DevTools `Fetch` pauses that redirect locally, verifies its MD5 signature (`md5(site_url + passport)`), and closes the window.
4. The token is saved directly in your OS keychain (Windows Credential Manager, macOS Keychain, or Linux Secret Service via `keyring`, service `moodle-mcp`). It is never written to a file or log.

## Download folders

- By default, files download to `~/Documents/Moodle/<Course Name>/` (override via `MOODLE_MCP_MASTER_DIR` or setup).
- Optional advanced mapping: if a `moodle-watch.yaml` file exists in the download folder, courses map to `<subject folder>/Moodle/` (and unmatched courses go to `Random/Moodle/<Course>` or are skipped).
- Settings and download index (no secrets): `%LOCALAPPDATA%\moodle-mcp\` on Windows, `~/Library/Application Support/moodle-mcp/` on macOS, or `~/.local/share/moodle-mcp/` on Linux.

## Local development & tests

```bash
git clone https://github.com/MochoPlayer/moodle-mcp.git
cd moodle-mcp
uv sync
uv run pytest
```
