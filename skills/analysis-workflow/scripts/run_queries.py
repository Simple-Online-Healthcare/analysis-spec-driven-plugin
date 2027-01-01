"""Shared query runner for analysis evidence packs.

runner_version: 1.0.0

Copy this file into the analysis folder root, beside the pack's SQL, and add a small
run_config.py there (see RUN_CONFIG_TEMPLATE below). Then, from the repository root with
the environment active:

    python analyses/<folder>/run_queries.py              # base, then every topic
    python analyses/<folder>/run_queries.py first_renewal card_checks   # base, then these

What it does, so each pack does not have to:
- splits each .sql file on "-- statement: <id>" headers and hashes each statement with
  file-statement-v1 (skills/analysis-workflow/references/evidence-pack.md);
- runs study_base.sql first (if present) in the same session as the topics, so session
  temporary tables are visible to them;
- refuses to run while any pack SQL, results, run record or script has uncommitted
  changes, so every earlier result stays in Git history and results name the commit of
  the SQL that produced them;
- refuses SQL that reads the current date or time, and warns when a result has no final
  ORDER BY (method rules section 12, "Before running");
- writes one current file per statement, <statement>_results.json, replacing the earlier
  one, and only once every statement has run (a failed run writes nothing); a run of only some topics names its base record after them
  (study_base_run_<topic>.json) so the full run's record stays, and is refused once
  study_base.sql has changed (every topic must then run, so the pack has one base);
- records source freshness before and after the run.

Results hold aggregates only. Record each earlier version in the version history in
final_verification.md.
"""

import datetime
import decimal
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

RUNNER_VERSION = "1.0.0"
HASH_METHOD = "file-statement-v1"

RUN_CONFIG_TEMPLATE = '''"""Settings for run_queries.py in this pack."""

# The person's own Snowflake connection name; the environment variable wins if set.
CONNECTION = "<connection name>"
# The Profile's read-only role and warehouse. Secondary roles are always switched off.
ROLE = "<read-only role>"
WAREHOUSE = "<warehouse>"
# Recorded in every results file. List fields bounded at the cutoff, and every value read
# as it stands at run time (method rules section 12).
CUTOFF = {
    "end": "<yyyy-mm-ddThh:mm:ss> exclusive",
    "timezone": "<timezone>",
    "fields": ["<table.column bounded at the cutoff>"],
    "values_at_run_time": ["<table: columns read as they stand at run time>"],
}
CODE_REVISION = "<definition or dbt revision used, or none>"
# One line per statement id, saved as the results file's purpose.
PURPOSE = {"<statement id>": "<what it establishes>"}
# Latest timestamp in each source, read before and after the run.
FRESHNESS_SQL = {"<source>": "select max(<timestamp>) from <source>"}
# Scratch tables study_base.sql creates; their row counts are recorded so a replay can
# check it rebuilt the same base.
SCRATCH_TABLES = ["<scratch schema>.<table>"]
'''

# Files whose earlier version must be in Git before a run replaces or depends on them.
GUARDED = ["*.sql", "*_results.json", "study_base_run*.json", "source_freshness_after_run*.json", "*.py"]
# Reading "now" makes a result depend on when it ran, not on the cutoff.
NOW_PATTERN = re.compile(
    r"\b(current_date|current_timestamp|sysdate|getdate|localtimestamp|sysdatetime)\b|\bnow\s*\(",
    re.IGNORECASE,
)
# Statements that build or set up rather than return a saved result.
SETUP_PATTERN = re.compile(r"^\s*(create|use|set|alter|drop|insert|merge)\b", re.IGNORECASE)


class RunError(Exception):
    """A check that stops the run before anything is executed."""


def jsonable(value):
    if isinstance(value, decimal.Decimal):
        return float(value) if value % 1 else int(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return value


def statements(path):
    """Split a file on '-- statement: <id>' headers (file-statement-v1)."""
    parts = re.split(r"^-- statement: (\S+)\s*$", Path(path).read_text(encoding="utf-8"), flags=re.M)
    if len(parts) < 3:
        raise RunError(f"{Path(path).name}: no '-- statement: <id>' header")
    for sid, body in zip(parts[1::2], parts[2::2], strict=True):
        text = body.strip()
        if text.endswith(";"):
            text = text[:-1].rstrip()
        yield sid, text


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# One pass, so an apostrophe inside a comment ("don't") cannot open a string literal.
TOKENS = re.compile(r"--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'", re.S)


def strip_comments(text):
    """SQL without -- comments, block comments or string literals, for the static checks."""
    return TOKENS.sub(lambda m: "''" if m.group(0).startswith("'") else " ", text)


def has_final_order_by(code):
    """True when the statement's last clause is an ORDER BY (a warning heuristic, not a parser)."""
    def last(pattern):
        found = [m.start() for m in re.finditer(pattern, code, re.IGNORECASE)]
        return found[-1] if found else -1

    order = last(r"\border\s+by\b")
    return order > max(last(r"\bselect\b"), last(r"\bfrom\b"), last(r"\bwhere\b"), last(r"\bgroup\s+by\b"))


def static_problems(sid, text):
    """Errors stop the run; warnings are printed. Method rules section 12."""
    code = strip_comments(text)
    errors, warnings = [], []
    if NOW_PATTERN.search(code):
        errors.append(f"{sid}: reads the current date or time; bound it at the cutoff instead")
    if not SETUP_PATTERN.match(code) and not has_final_order_by(code):
        warnings.append(f"{sid}: no final ORDER BY; tied rows may come back in a different order")
    return errors, warnings


# Variables that point Git at another repository, index or object store. A hook or
# wrapper shell can set them; the guard must answer for the pack's own repository.
GIT_LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                     "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
                     "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES")


def git_env():
    """Git must find the pack's repository from its folder, not from inherited variables."""
    return {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_VARS}


def git(here, *args):
    try:
        return subprocess.run(
            ["git", *args], cwd=here, env=git_env(), capture_output=True, text=True, check=True
        ).stdout.strip()
    except FileNotFoundError as error:
        raise RunError("git not found: install Git, then run again") from error
    except subprocess.CalledProcessError as error:
        message = (error.stderr or error.stdout or "").strip()
        raise RunError(f"git {' '.join(args)} failed in {here}: {message}") from error


def committed_revision(here):
    """The commit holding the pack as it is about to run. Refuses if anything is uncommitted."""

    dirty = git(here, "status", "--porcelain", "--untracked-files=all", "--", *GUARDED)
    if dirty:
        raise RunError(
            "Commit the pack's SQL, results and scripts before running, so results name the "
            f"commit of their SQL and earlier results stay in Git history:\n{dirty}"
        )
    return git(here, "rev-parse", "HEAD")


def record_suffix(wanted):
    return "".join(f"_{t}" for t in sorted(wanted))


def load_config(here):
    path = Path(here) / "run_config.py"
    if not path.exists():
        raise RunError(f"No run_config.py in {here}. Start from RUN_CONFIG_TEMPLATE in run_queries.py.")
    spec = importlib.util.spec_from_file_location("run_config", path)
    config = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config)
    for name in ("ROLE", "WAREHOUSE", "CUTOFF"):
        if not getattr(config, name, None):
            raise RunError(f"run_config.py must set {name}")
    return config


def topic_files(here, wanted):
    files = [p for p in sorted(Path(here).glob("*.sql")) if p.name != "study_base.sql"]
    unknown = set(wanted) - {p.stem for p in files}
    if unknown:
        raise RunError(f"No such topic file: {', '.join(sorted(unknown))}")
    return [p for p in files if not wanted or p.stem in wanted]


def stale_base_results(here, wanted):
    """Results of topics not in this partial run that were built on a different base."""
    base = Path(here) / "study_base.sql"
    if not wanted or not base.exists():
        return []
    current = hashlib.sha256(base.read_bytes()).hexdigest()
    stale = []
    for path in sorted(Path(here).glob("*_results.json")):
        try:
            recorded = json.loads(path.read_text(encoding="utf-8")).get("base_sha256")
        except (ValueError, OSError):
            continue
        if recorded and recorded != current:
            stale.append(path.name)
    return stale


def preflight(here, wanted):
    """Every check that can run without the warehouse. Returns the warnings."""
    base = Path(here) / "study_base.sql"
    errors, warnings = [], []
    stale = stale_base_results(here, wanted)
    if stale:
        # A partial run would leave these on the old base, and the pack would mix two bases.
        raise RunError("study_base.sql has changed since these results were made, so run every "
                       "topic (no arguments), not only some:\n" + "\n".join(stale))
    for path in ([base] if base.exists() else []) + topic_files(here, wanted):
        for sid, text in statements(path):
            e, w = static_problems(sid, text)
            errors += e
            warnings += w
    if errors:
        raise RunError("Fix before running:\n" + "\n".join(errors))
    return warnings


class Runner:
    def __init__(self, here, config, cursor, revision, wanted=(), run_id=None):
        self.here = Path(here)
        self.config = config
        self.cur = cursor
        self.revision = revision
        self.wanted = set(wanted)
        self.run_id = run_id or str(uuid.uuid4())
        self.suffix = record_suffix(self.wanted)
        self.pending = {}

    @staticmethod
    def now():
        return datetime.datetime.now(datetime.UTC).isoformat()

    def save(self, stem, out):
        # Held until every statement has run, so a failed run writes nothing and the next
        # run is not blocked by a half-written result set.
        path = self.here / f"{stem}.json"
        self.pending[path] = json.dumps(out, indent=1) + "\n"
        return path

    def flush(self):
        for path, content in self.pending.items():
            path.write_text(content, encoding="utf-8")
        self.pending = {}

    def freshness(self):
        out = {"checked_at_utc": self.now(), "latest": {}}
        for name, sql in getattr(self.config, "FRESHNESS_SQL", {}).items():
            self.cur.execute(sql)
            out["latest"][name] = jsonable(self.cur.fetchone()[0])
        return out

    def common(self, freshness):
        return {
            "cutoff": self.config.CUTOFF,
            "run_id": self.run_id,
            "sql_hash_method": HASH_METHOD,
            "sql_revision": self.revision,
            "code_revision": getattr(self.config, "CODE_REVISION", ""),
            "runner_version": RUNNER_VERSION,
            "source_freshness": freshness,
        }

    def run_base(self, freshness):
        base = self.here / "study_base.sql"
        if not base.exists():
            return None
        base_sha = hashlib.sha256(base.read_bytes()).hexdigest()
        executed = []
        for sid, text in statements(base):
            self.cur.execute(text)
            executed.append({"statement": sid, "query_id": self.cur.sfqid,
                             "executed_at_utc": self.now(), "sql_sha256": sha256(text)})
            print(f"base {sid}: {self.cur.sfqid}")
        rows = {}
        for table in getattr(self.config, "SCRATCH_TABLES", []):
            self.cur.execute(f"select count(*) from {table}")
            rows[table.rsplit(".", 1)[-1]] = self.cur.fetchone()[0]
        path = self.save(f"study_base_run{self.suffix}", {
            "purpose": "Session temporary tables shared by the topic queries",
            **self.common(freshness), "base_sha256": base_sha,
            "statements": executed, "scratch_table_rows": rows,
        })
        print(f"base -> {path.name}")
        return base_sha

    def run_topic(self, path, freshness, base_sha):
        purpose = getattr(self.config, "PURPOSE", {})
        for sid, text in statements(path):
            self.cur.execute(text)
            cols = [(d[0].lower(), str(d[1])) for d in self.cur.description]
            rows = [dict(zip([c for c, _ in cols], map(jsonable, r), strict=True))
                    for r in self.cur.fetchall()]
            out = {"purpose": purpose.get(sid, ""), **self.common(freshness), "statement": sid,
                   "query_id": self.cur.sfqid, "executed_at_utc": self.now(),
                   "sql_sha256": sha256(text), "base_sha256": base_sha,
                   "schema": [{"name": c, "type_code": t} for c, t in cols],
                   "row_count": len(rows), "rows": rows}
            saved = self.save(f"{sid}_results", out)
            print(f"{sid}: {len(rows)} rows ({self.cur.sfqid}) -> {saved.name}")

    def run(self):
        cur = self.cur
        # Read-only role only (AGENTS.md section 3): switch off every other role first.
        cur.execute("use secondary roles none")
        cur.execute(f"use role {self.config.ROLE}")
        cur.execute(f"use warehouse {self.config.WAREHOUSE}")
        before = self.freshness()
        base_sha = self.run_base(before)
        for path in topic_files(self.here, self.wanted):
            self.run_topic(path, before, base_sha)
        # Sources are read over a few minutes; a second reading shows anything rebuilt meanwhile.
        self.save(f"source_freshness_after_run{self.suffix}",
                  {"run_id": self.run_id, "sql_revision": self.revision,
                   "source_freshness": self.freshness()})
        written = len(self.pending)
        self.flush()
        print(f"wrote {written} files; commit them")


def main(argv=None):
    here = Path(__file__).resolve().parent
    wanted = list(sys.argv[1:] if argv is None else argv)
    try:
        config = load_config(here)
        for warning in preflight(here, wanted):
            print(f"warning: {warning}")
        revision = committed_revision(here)
    except RunError as error:
        sys.exit(str(error))
    import snowflake.connector  # imported here so the checks above run without it

    name = os.environ.get("SNOWFLAKE_CONNECTION_NAME", getattr(config, "CONNECTION", None))
    conn = snowflake.connector.connect(connection_name=name)
    try:
        Runner(here, config, conn.cursor(), revision, wanted).run()
    finally:
        conn.close()


if __name__ == "__main__":
    main()
