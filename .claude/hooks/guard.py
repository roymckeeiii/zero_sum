#!/usr/bin/env python3
"""AutoDev guard: Claude Code hooks that turn the rules every repo's CLAUDE.md states into checks.

Copied into each repo as .claude/hooks/guard.py by autodev_common/claude_guard/install.py; the live copy is
autodev_common/claude_guard/guard.py (change it there, then re-run install.py). Standard library only.

    guard.py pre       PreToolUse   (Bash, Edit, Write, MultiEdit, NotebookEdit)
    guard.py post      PostToolUse  (Edit, Write, MultiEdit): quick lint of the file just changed
    guard.py session   SessionStart: runs the repo's start-of-session commands

Built-in rules (every repo):
  1. No GitHub Actions: no creating or editing files under .github/workflows/.
  2. Never merge without Roy: `gh pr merge` is refused, so are squash/rebase merges through the API and force-pushes.
     The dev sprint's batch merge (`gh api -X PUT .../pulls/N/merge -f merge_method=merge`, authorized by Roy
     2026-11-06) is allowed only in repos whose rules set "merge_api": "batch-merge-only".
  3. No secrets in git: `git commit` runs the repo's secret scanner over the files the commit will contain.
Per-repo rules come from .claude/hooks/guard_rules.json (see README.md).

Answers are Claude Code hook JSON on stdout. Any internal error lets the tool call through with a warning on stderr
(a broken guard must not lock Roy out of his own repo); the scanner itself failing blocks the commit.
"""
import fnmatch
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys

EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
SEP = re.compile(r"&&|\|\||;|\||\n")
WRITE_WORDS = re.compile(r"(^|\s)(>|>>|tee|cp|mv|install|touch|mkdir|ln|rsync)(\s|$)|\bsed\s+-i|>\s*\S*\.github/workflows")
FORCE_PUSH = re.compile(r"\bgit\b[^\n]*\bpush\b[^\n]*(\s--force(-with-lease|-if-includes)?\b|\s-[a-zA-Z]*f[a-zA-Z]*\b|\s\+\S)")
PR_MERGE = re.compile(r"\bgh\s+pr\s+merge\b")
API_MERGE = re.compile(r"\bgh\s+api\b[^\n]*pulls/[^\s/]+/merge\b")
MERGE_METHOD = re.compile(r"merge_method[=\s:\"']+(\w+)")
GIT_COMMIT = re.compile(r"\bgit\b(\s+-[cC]\s+\S+)*\s+commit\b")


def project_dir(event):
    return os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()


def repo_root(path):
    """The nearest folder at or above `path` that holds .git (a clone or a worktree), or None. Routines clone several
    repos side by side, so the repo an edit or commit touches is often not the one the session started in."""
    d = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(d):
        d = os.path.dirname(d)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


CD = re.compile(r"^\s*cd\s+(\"[^\"]*\"|'[^']*'|\S+)\s*$")
GIT_C = re.compile(r"\bgit\b(?:\s+-c\s+\S+)*\s+-C\s+(\"[^\"]*\"|'[^']*'|\S+)")


def _resolve(base, arg):
    arg = os.path.expandvars(os.path.expanduser(arg.strip("\"'")))
    return os.path.normpath(arg if os.path.isabs(arg) else os.path.join(base, arg))


def commit_dir(base, cmd):
    """The folder the first `git commit` in `cmd` runs in: follows `cd X` before it and `git -C X` on it."""
    wd = base
    for seg in re.split(r"&&|;|\|\||\n", cmd):
        m = CD.match(seg)
        if m:
            wd = _resolve(wd, m.group(1))
            continue
        if GIT_COMMIT.search(seg):
            c = GIT_C.search(seg)
            return _resolve(wd, c.group(1)) if c else wd
    return wd


def load_rules(root):
    path = os.path.join(root, ".claude", "hooks", "guard_rules.json")
    try:
        with open(path) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def rel_path(root, path):
    if not path:
        return ""
    full = os.path.normpath(path if os.path.isabs(path) else os.path.join(root, path))
    r = os.path.relpath(full, os.path.normpath(root))
    return r.replace(os.sep, "/")


def matches(rel, patterns):
    return next((p for p in patterns or () if fnmatch.fnmatch(rel, p)), None)


def new_text(tool, inp):
    if tool == "Write":
        return inp.get("content", "")
    if tool == "Edit":
        return inp.get("new_string", "")
    if tool == "MultiEdit":
        return "\n".join(e.get("new_string", "") for e in inp.get("edits", []) if isinstance(e, dict))
    if tool == "NotebookEdit":
        return inp.get("new_source", "")
    return ""


def decide(kind, reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind,
                                   "permissionDecisionReason": reason}}


def check_edit(root, rules, tool, inp):
    rel = rel_path(root, inp.get("file_path") or inp.get("notebook_path") or "")
    if rel.startswith(".github/workflows/") or "/.github/workflows/" in "/" + rel:
        return decide("deny", "No GitHub Actions workflows: Roy's Actions quota is used up (CLAUDE.md). Run checks "
                              "locally and say what you ran.")
    p = matches(rel, rules.get("deny_paths"))
    if p and not matches(rel, rules.get("allow_paths")):
        return decide("deny", f"{rel} is off limits for agents in this repo ({rules.get('reasons', {}).get(p, p)}).")
    text = new_text(tool, inp)
    for rule in rules.get("deny_content", []):
        if (fnmatch.fnmatch(rel, rule.get("path", "*")) and not matches(rel, rule.get("skip"))
                and re.search(rule["pattern"], text)):
            return decide("deny", rule.get("reason", f"this change to {rel} is not allowed"))
    p = matches(rel, rules.get("ask_paths"))
    if p:
        return decide("ask", f"{rel} is protected in this repo ({rules.get('reasons', {}).get(p, p)}). "
                             "Only change it with Roy's own OK in this session.")
    return None


def check_bash(root, rules, cmd, base=None):
    for seg in SEP.split(cmd):
        if ".github/workflows" in seg and WRITE_WORDS.search(seg) and not re.search(r"\bgit\s+rm\b", seg):
            return decide("deny", "No GitHub Actions workflows (CLAUDE.md): don't write files under "
                                  ".github/workflows/.")
        if FORCE_PUSH.search(seg):
            return decide("deny", "No force-pushes (CLAUDE.md). Push a new commit or a new branch instead.")
    if PR_MERGE.search(cmd):
        return decide("deny", "Never merge a pull request without Roy's explicit OK (CLAUDE.md). Leave it open and "
                              "tell Roy it is ready.")
    if API_MERGE.search(cmd) and re.search(r"(-X|--method)\s*PUT", cmd):
        method = (MERGE_METHOD.search(cmd) or [None, "merge"])[1]
        if method != "merge":
            return decide("deny", f"merge_method={method} is not allowed: each merge commit must reach main unchanged.")
        if rules.get("merge_api") != "batch-merge-only":
            return decide("deny", "Never merge a pull request without Roy's explicit OK (CLAUDE.md). This repo has no "
                                  "authorized batch merge; leave the PR open for Roy.")
    for rule in rules.get("deny_bash", []):
        if re.search(rule["pattern"], cmd):
            return decide("deny", rule.get("reason", "this command is not allowed in this repo"))
    if GIT_COMMIT.search(cmd):
        try:
            target = repo_root(commit_dir(base or root, cmd)) or root
            return secret_gate(target, cmd)
        except Exception as e:                         # fail closed: an unscanned commit could carry a key
            return decide("deny", f"The secret scan could not run ({type(e).__name__}: {e}), so the commit was "
                                  "stopped. Fix the scan, or ask Roy.")
    return None


def _git(root, *args):
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed")
    return [f.decode("utf-8", "surrogateescape") for f in r.stdout.split(b"\0") if f]


def scanner(root):
    for p in (os.path.join(root, "secret_scan.py"), os.path.join(root, ".claude", "hooks", "secret_scan.py")):
        if os.path.isfile(p):
            spec = importlib.util.spec_from_file_location("autodev_secret_scan", p)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    return None


def files_to_scan(root, cmd):
    """(rel, source) for every file the commit can contain: the staged ones, plus changed and new files when the
    same command stages them first (`git add ... && git commit`, `git commit -a`)."""
    out = {f: "index" for f in _git(root, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR")}
    if re.search(r"\bgit\b[^\n]*\badd\b", cmd) or re.search(r"\bcommit\b[^\n]*\s(-a\b|--all\b|-[a-zA-Z]*a[a-zA-Z]*\b)", cmd):
        for f in _git(root, "diff", "--name-only", "-z", "--diff-filter=ACMR"):
            out[f] = "worktree"
        for f in _git(root, "ls-files", "--others", "--exclude-standard", "-z"):
            out.setdefault(f, "worktree")
    return sorted(out.items())


def secret_gate(root, cmd):
    skip = load_rules(root).get("secret_scan_skip", [])
    mod = scanner(root)
    if mod is None:
        sys.stderr.write("guard: no secret_scan.py in this repo; commit not scanned\n")
        return None
    found = []
    for rel, src in files_to_scan(root, cmd):
        if os.path.splitext(rel)[1].lower() in getattr(mod, "SKIP_EXT", ()) or matches(rel, skip):
            continue
        try:
            if src == "index":
                raw = subprocess.run(["git", "-C", root, "show", ":" + rel], capture_output=True, check=True,
                                     timeout=60).stdout
            else:
                with open(os.path.join(root, rel), "rb") as fh:
                    raw = fh.read()
        except (OSError, subprocess.SubprocessError):
            continue                                   # deleted or unreadable: nothing of it is committed
        if b"\0" in raw[:4096]:
            continue
        for n, label, masked in mod.scan_text(raw.decode("utf-8", "replace")):
            found.append(f"{rel}:{n}: {label}: {masked}")
    if found:
        shown = "; ".join(found[:5]) + (f" (+{len(found) - 5} more)" if len(found) > 5 else "")
        return decide("deny", "Secret scan found credential-shaped text in this commit: " + shown + ". Remove it "
                              "(keys come from Doppler), or mark a reviewed false positive with `# secretscan:ok`.")
    return None


def pre(event):
    proj = project_dir(event)
    tool, inp = event.get("tool_name", ""), event.get("tool_input") or {}
    if tool in EDIT_TOOLS:
        path = inp.get("file_path") or inp.get("notebook_path") or ""
        full = path if os.path.isabs(path) else os.path.join(proj, path)
        root = repo_root(full) or proj                 # the rules of the repo the file is in
        return check_edit(root, load_rules(root), tool, {**inp, "file_path": full})
    if tool == "Bash":
        base = event.get("cwd") or proj
        root = repo_root(base) or proj
        return check_bash(root, load_rules(root), inp.get("command", ""), base)
    return None


def post(event):
    """Runs the repo's quick checks on the file just written; a failure is fed back to Claude (exit 2)."""
    proj = project_dir(event)
    inp = event.get("tool_input") or {}
    path = inp.get("file_path", "")
    full = path if os.path.isabs(path) else os.path.join(proj, path)
    root = repo_root(full) or proj
    rules = load_rules(root)
    rel = rel_path(root, full)
    if not rel or rel.startswith(".."):
        return 0
    problems = []
    for chk in rules.get("post_checks", []):
        if not fnmatch.fnmatch(rel, chk["glob"]) or matches(rel, chk.get("skip")):
            continue
        cmd = [a.replace("{file}", rel) for a in chk["cmd"]]
        if not shutil.which(cmd[0]):
            continue                                   # tool not installed in this session: skip quietly
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=chk.get("timeout", 60))
        if r.returncode:
            problems.append(f"$ {' '.join(cmd)}\n{(r.stdout + r.stderr).strip()[-1500:]}")
    if problems:
        sys.stderr.write("Quick check failed on the file you just changed; fix it before moving on:\n"
                         + "\n\n".join(problems) + "\n")
        return 2
    return 0


def session(event):
    root = project_dir(event)
    for cmd in load_rules(root).get("session_start", []):
        try:
            r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=60)
            print(f"$ {' '.join(cmd)}\n{(r.stdout + r.stderr).strip()[-3000:]}")
        except (OSError, subprocess.SubprocessError) as e:
            print(f"$ {' '.join(cmd)}\n(could not run: {type(e).__name__})")
    return 0


def main(argv):
    mode = argv[1] if len(argv) > 1 else "pre"
    try:
        event = json.load(sys.stdin)
    except ValueError:
        event = {}
    try:
        if mode == "post":
            return post(event)
        if mode == "session":
            return session(event)
        answer = pre(event)
    except Exception as e:                             # fail open, loudly
        sys.stderr.write(f"guard: internal error ({type(e).__name__}: {e}); call let through\n")
        return 0
    if answer:
        print(json.dumps(answer))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
