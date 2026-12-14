# Shared by meta_manager and stock_manager; each repo keeps an identical copy (meta_manager is private, so CI cannot
# fetch it). Keep them byte-identical: stock_manager's tests/test_shared_modules.py pins the hash.
"""Secret / API-key leak scanner (meta TODO #6). Scans files tracked by git (or the staged diff) in one or
more repos for credential shapes. Never prints a secret: findings show file, line and a masked preview.

Usage: python secret_scan.py [--staged] [repo_dir ...]
Exit 0 = clean, 1 = credential found, 2 = operational error (a file could not be read/listed: the scan is
incomplete, so a clean result cannot be trusted). On-demand CLI; wiring it into a pre-commit hook or CI is a
separate step.

--staged scans the WHOLE staged content of added/copied/modified/renamed files (not only the added lines).
Intentional exclusions, all counted in the summary line: files with a binary extension and files with a NUL
byte in the first 4 KB. Everything else is read in full.
Assigned-credential values must mix letters and digits (plain and SCREAMING_SNAKE identifiers are not reported).
Unquoted assignments (`.env` KEY=value, YAML `token: value`, `export X_TOKEN=...`) count only when the value is the
whole rest of the line and looks random: 20+ characters, letters and digits, >= 3.5 bits of entropy per character,
not a dotted identifier path. That also catches tokens with no provider prefix.
Suppress a reviewed false positive with `# secretscan:ok` on the same line.
"""
import bisect, math, os, re, subprocess, sys

PATTERNS = [
    ("private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Alpaca key id", re.compile(r"\b(?:PK|AK)[A-Z0-9]{18}\b")),
    ("OpenAI/OpenRouter style key", re.compile(r"\bsk-(?:or-v1-|proj-|ant-)?[A-Za-z0-9_\-]{32,}")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}")),
    ("Databricks token", re.compile(r"\bdapi[0-9a-f]{32}\b")),
    ("Doppler token", re.compile(r"\bdp\.(?:st|pt|sa|ct)\.[A-Za-z0-9_.\-]{20,}")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{20,}")),
    # RFC-000614: LLM provider formats, added before those keys reach the agents' environment. No leading \b: a key
    # glued to a word character ("token_gsk_...", logged without a separator) must still be caught.
    ("Groq key", re.compile(r"gsk_[A-Za-z0-9]{40,}")),
    ("NVIDIA key", re.compile(r"nvapi-[A-Za-z0-9_\-]{40,}")),
    ("Google/Gemini API key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("Hugging Face token", re.compile(r"hf_[A-Za-z0-9]{30,}")),
    ("Cerebras key", re.compile(r"csk-[a-z0-9]{40,}")),
    ("assigned credential", re.compile(
        # name = "value" with the name taken whole from an identifier boundary (any length), and its KEY/SECRET/...
        # part checked in _value(). The old form, KEY|SECRET... between two unbounded [A-Z0-9_]* runs, made
        # redact() of a long single-line forum text near-cubic (a 20k-char line took minutes; 10-27).
        # Only the name is consumed (the value is read through a lookahead), so an overlapping assignment that
        # starts inside this one's value (context="X_API_KEY"="...") is still found.
        r"""(?ix)(?<![A-Z0-9_])(?P<name>[A-Z0-9_]+)(?=["']?\s*[:=]\s*["'](?P<val>[A-Za-z0-9_\-/+=.]{20,})["'])""")),
    # KEY=value / key: value with no quotes, the value running to the end of the line (or a # comment). One name
    # run from the line start, checked in _value() like the quoted form, so there is no nested unbounded repeat.
    ("unquoted credential", re.compile(
        r"""(?m)^[ \t]*(?:export[ \t]+)?(?P<name>[A-Za-z][A-Za-z0-9_.\-]*)[ \t]*[:=][ \t]*"""
        r"""(?P<val>[A-Za-z0-9_\-/+=.]{20,})[ \t]*(?:\#.*)?$""")),
]
CRED_NAME = re.compile(r"(?i)KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL")
# Speed only (the results are the same): scan_text first finds the lines a pattern could match on with a cheaper
# probe run over the whole text, then runs the pattern itself on those lines alone. A probe matches wherever its
# pattern does (it drops a leading \b, or keeps only the part from the '=' / ':' on) and never consumes a newline, so
# no line with a match is skipped. Without the leading \b a probe can use its literal prefix to skip ahead.
PROBES = {
    "Alpaca key id": re.compile(r"(?:PK|AK)[A-Z0-9]{18}"),
    "OpenAI/OpenRouter style key": re.compile(r"sk-(?:or-v1-|proj-|ant-)?[A-Za-z0-9_\-]{32,}"),
    "GitHub token": re.compile(r"(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"),
    "Databricks token": re.compile(r"dapi[0-9a-f]{32}"),
    "Doppler token": re.compile(r"dp\.(?:st|pt|sa|ct)\.[A-Za-z0-9_.\-]{20,}"),
    "Slack token": re.compile(r"xox[abprs]-[A-Za-z0-9\-]{20,}"),
    # the assignment's lookahead from its '=' or ':' on, with \s limited to the line (\s also matches a newline)
    "assigned credential": re.compile(r"""[:=][^\S\n]*["'][A-Za-z0-9_\-/+=.]{20,}["']"""),
}


def _value(label, m):
    """The matched secret value, or None when the match is not a candidate (an assignment to a non-credential name)."""
    if "val" in m.re.groupindex:
        return m.group("val") if CRED_NAME.search(m.group("name")) else None
    return m.group(1) if m.groups() else m.group(0)


# Whole-value placeholders only: a real token that merely contains "test", "fake" or "example" is still reported.
# Placeholder words count only at the start of the value ("example_key_123", not "ghp_A1exampleB2...", RFC-000153).
CONSTANT = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")      # SCREAMING_SNAKE names are identifiers, not keys
PLACEHOLDER = re.compile(r"(?i)(.)\1{7,}|\*+|<.*>|(?:your|example|placeholder|changeme|dummy)(?:[_-].*)?")
# URL slugs like "sk-hynix-is-said-to-plan-12b-special-dividend" (a news URL, 10-26) match the sk- key shape. Real
# keys never are only short words joined by hyphens: OpenRouter ends in 64 hex, the others are long random runs.
# Case-insensitive: investing.com slugs keep capitals ("sk-hynix-...-Live", 10-26 news commit that failed CI).
# Double hyphens too: "...-license-delays--report-4321234" (investing.com, 11-03 news commit that failed CI).
SLUG = re.compile(r"sk-[a-z0-9]{1,15}(?:--?[a-z0-9]{1,15}){3,}", re.I)
DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:[./-][A-Za-z_][A-Za-z0-9_]*)+/?")  # module.attr, a/b/c, kebab-words
MIN_ENTROPY = 3.5
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".db", ".pdf", ".zip", ".woff", ".woff2", ".wasm", ".sqlite"}


def _mask(s):
    return s[:4] + "***" + f"({len(s)} chars)"


def _hit_lines(lines):
    """For each pattern, the 1-based numbers of the lines it could match on: one pass of its probe (PROBES, else the
    pattern) over the whole text instead of one pass per line. No probe consumes a newline, so wherever the pattern
    matches on a line, a probe match starts on that line in the lines joined with '\\n'; the per-line scan in
    scan_text then decides exactly as before."""
    joined, starts, pos = "\n".join(lines), [], 0
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    return [{bisect.bisect_right(starts, m.start()) for m in PROBES.get(label, rx).finditer(joined)}
            for label, rx in PATTERNS]


def scan_text(text):
    """Yield (line_no, label, masked) for each finding in text (every match on a line is examined)."""
    lines = text.splitlines()
    hits = _hit_lines(lines)
    for n, line in enumerate(lines, 1):
        if "secretscan:ok" in line:
            continue
        for (label, rx), where in zip(PATTERNS, hits):
            if n not in where:
                continue
            for m in rx.finditer(line):
                val = _value(label, m)
                if val is not None and _is_secret(label, val):   # placeholders, news slugs and identifiers like REGIME_4_CRISIS are not
                    yield n, label, _mask(val)


def _is_secret(label, val):
    if PLACEHOLDER.fullmatch(val):
        return False
    if label == "OpenAI/OpenRouter style key" and SLUG.fullmatch(val):
        return False
    if label in ("assigned credential", "unquoted credential") and (
            not (re.search(r"\d", val) and re.search(r"[A-Za-z]", val)) or CONSTANT.fullmatch(val)):
        return False
    if label == "unquoted credential" and (DOTTED.fullmatch(val) or _entropy(val) < MIN_ENTROPY):
        return False                     # code (X_KEY = module.attr_2), paths and words, not random tokens
    return True


def _entropy(val):
    """Shannon entropy in bits per character."""
    n = len(val)
    return -sum(c / n * math.log2(c / n) for c in (val.count(ch) for ch in set(val)))


def _span(m):
    if "val" in m.re.groupindex:
        return m.span("val")
    return m.span(1) if m.groups() else m.span(0)


def redact(text):
    """text with every value scan_text would report replaced by [REDACTED <label>] (same rules, so the result
    scans clean). For exports of free text (forum diffs and comments) that are committed to git."""
    if not isinstance(text, str) or not text:
        return text
    hits = []
    for label, rx in PATTERNS:
        for m in rx.finditer(text):
            val = _value(label, m)
            if val is not None and _is_secret(label, val):
                hits.append((*_span(m), label))
    merged: list[list] = []      # overlapping spans become one redacted block covering all of them
    for start, end, label in sorted(hits):
        if merged and start < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end, label])
    out, pos = [], 0
    for start, end, label in merged:
        out += [text[pos:start], f"[REDACTED {label}]"]
        pos = end
    return "".join(out) + text[pos:]


def redact_obj(obj):
    """redact() applied to every string in nested lists/dicts, keys included. Keys that redact to the same text are
    numbered (" #2", " #3") so no entry is dropped."""
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, list):
        return [redact_obj(x) for x in obj]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            key = redact(k) if isinstance(k, str) else k
            n = 2
            while key in out:                       # two keys redacted to the same text: keep both, numbered
                key = f"{redact(k)} #{n}"
                n += 1
            out[key] = redact_obj(v)
        return out
    return obj


def _git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True).stdout


def tracked_files(repo, staged=False):
    """NUL-delimited so tabs, newlines and non-ASCII names survive; staged mode includes renames."""
    out = (_git(repo, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR") if staged
           else _git(repo, "ls-files", "-z"))
    return [f.decode("utf-8", "surrogateescape") for f in out.split(b"\0") if f]


def scan_repo(repo, staged=False):
    """Returns (findings, errors, skipped_binary); errors are files that could not be examined."""
    findings, errors, skipped = [], [], 0
    for rel in tracked_files(repo, staged):
        if os.path.splitext(rel)[1].lower() in SKIP_EXT:
            skipped += 1
            continue
        try:
            raw = (_git(repo, "show", ":" + rel) if staged else open(os.path.join(repo, rel), "rb").read())
        except Exception as e:
            errors.append((rel, type(e).__name__))
            continue
        if b"\0" in raw[:4096]:
            skipped += 1
            continue
        for n, label, masked in scan_text(raw.decode("utf-8", "replace")):
            findings.append((rel, n, label, masked))
    return findings, errors, skipped


def main(argv):
    staged = "--staged" in argv
    repos = [a for a in argv if not a.startswith("--")] or ["."]
    bad = err = skipped = 0
    for repo in repos:
        try:
            findings, errors, sk = scan_repo(repo, staged)
        except Exception as e:
            print(f"{repo}: cannot list files ({type(e).__name__})")
            err += 1
            continue
        skipped += sk
        for rel, n, label, masked in findings:
            print(f"{repo}:{rel}:{n}: {label}: {masked}")
            bad += 1
        for rel, why in errors:
            print(f"{repo}:{rel}: NOT SCANNED ({why})")
            err += 1
    print(f"secret_scan: {bad} finding(s), {err} error(s), {skipped} binary file(s) skipped")
    return 1 if bad else (2 if err else 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
