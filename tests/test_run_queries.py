"""Behaviour of the shared query runner, with a fake cursor and a temporary Git repository."""

import importlib.util
import json
import os
from unittest import mock
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HAVE_GIT = shutil.which("git") is not None


def load_runner():
    spec = importlib.util.spec_from_file_location(
        "run_queries", ROOT / "skills/analysis-workflow/scripts/run_queries.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CONFIG = '''
CONNECTION = "test"
ROLE = "reader"
WAREHOUSE = "wh"
CUTOFF = {"end": "2026-01-01T00:00:00 exclusive", "timezone": "UTC", "fields": [], "values_at_run_time": []}
CODE_REVISION = "none"
PURPOSE = {"counts": "Counts by group"}
FRESHNESS_SQL = {"orders": "select max(ordered_at) from orders"}
SCRATCH_TABLES = ["scratch.base_people"]
'''
BASE = "-- statement: base_people\ncreate temporary table scratch.base_people as select 1 as id;\n"
TOPIC = ("-- statement: counts\n-- People by group, before the cutoff.\n"
         "select grp, count(*) as n from scratch.base_people\n"
         "where created_at < '2026-01-01'\ngroup by grp\norder by grp;\n")


class FakeCursor:
    """Answers each statement with canned rows and records what ran."""

    def __init__(self):
        self.executed = []
        self.description = None
        self._rows = []
        self.sfqid = None

    def execute(self, sql):
        self.executed.append(sql)
        self.sfqid = f"q{len(self.executed)}"
        if "select grp" in sql:
            self.description = [("GRP", 2), ("N", 0)]
            self._rows = [("a", 3), ("b", 5)]
        elif sql.startswith("select count(*)"):
            self._rows = [(1,)]
        elif sql.startswith("select max"):
            self._rows = [("2026-01-02",)]
        else:
            self._rows = []

    def fetchone(self):
        return self._rows[0]

    def fetchall(self):
        return list(self._rows)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.runner = load_runner()
        self.tmp = tempfile.TemporaryDirectory()
        self.pack = Path(self.tmp.name) / "analyses" / "01-01-26-test"
        self.pack.mkdir(parents=True)
        (self.pack / "run_config.py").write_text(CONFIG)
        (self.pack / "study_base.sql").write_text(BASE)
        (self.pack / "counts.sql").write_text(TOPIC)

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                   GIT_COMMITTER_EMAIL="t@t")
        return subprocess.run(["git", *args], cwd=self.tmp.name, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit_all(self):
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "pack")

    def test_hash_is_file_statement_v1(self):
        [(sid, text)] = list(self.runner.statements(self.pack / "counts.sql"))
        self.assertEqual(sid, "counts")
        self.assertTrue(text.startswith("-- People by group"))
        self.assertFalse(text.endswith(";"))
        self.assertEqual(self.runner.sha256(text), self.runner.hashlib.sha256(text.encode()).hexdigest())

    def test_static_checks(self):
        errors, _ = self.runner.static_problems("x", "select count(*) from t where d < current_date order by 1")
        self.assertTrue(errors)
        errors, _ = self.runner.static_problems("x", "-- not current_date()\nselect 'now()' as a from t order by a")
        self.assertEqual(errors, [])
        _, warnings = self.runner.static_problems("x", "select a, count(*) from t group by a")
        self.assertTrue(warnings)
        _, warnings = self.runner.static_problems("x", "select a, count(*) from t group by a order by count(*) desc, a")
        self.assertEqual(warnings, [])
        _, warnings = self.runner.static_problems("x", "create temporary table s as select 1")
        self.assertEqual(warnings, [])
        # One apostrophe in an intent comment must not pair with a later string literal and
        # hide the SQL between them (the earlier two-pass stripping did).
        errors, warnings = self.runner.static_problems(
            "x", "-- Customers' first order\nselect a from t\nwhere d < current_date and s = 'x'\norder by a")
        self.assertTrue(errors)
        self.assertEqual(warnings, [])

    def test_preflight_refuses_a_query_that_reads_now(self):
        (self.pack / "bad.sql").write_text("-- statement: bad\nselect 1 as a from t where d < current_timestamp() order by a;\n")
        with self.assertRaises(self.runner.RunError):
            self.runner.preflight(self.pack, [])
        self.assertEqual(self.runner.preflight(self.pack, ["counts"]), [])

    def test_unknown_topic_is_refused(self):
        with self.assertRaises(self.runner.RunError):
            self.runner.topic_files(self.pack, ["nope"])

    @unittest.skipUnless(HAVE_GIT, "git not installed")
    def test_guard_refuses_uncommitted_results_and_scripts(self):
        self.commit_all()
        self.assertEqual(len(self.runner.committed_revision(self.pack)), 40)
        for name in ("counts_results.json", "derived_figures.py", "source_freshness_after_run.json"):
            with self.subTest(file=name):
                (self.pack / name).write_text("{}")
                with self.assertRaises(self.runner.RunError):
                    self.runner.committed_revision(self.pack)
                (self.pack / name).unlink()
        self.assertEqual(len(self.runner.committed_revision(self.pack)), 40)

    @unittest.skipUnless(HAVE_GIT, "git not installed")
    def test_guard_ignores_inherited_git_location_variables(self):
        self.commit_all()
        bad = {name: "/nonexistent" for name in self.runner.GIT_LOCATION_VARS}
        with mock.patch.dict(os.environ, bad):
            self.assertEqual(len(self.runner.committed_revision(self.pack)), 40)

    @unittest.skipUnless(HAVE_GIT, "git not installed")
    def test_git_failure_is_a_readable_error(self):
        # Not a Git repository: a RunError with Git's message, not a traceback. Start from the
        # runner's cleaned environment, so inherited repository locations stay removed.
        env = dict(self.runner.git_env(), GIT_CEILING_DIRECTORIES=str(Path(self.tmp.name).resolve().parent))
        with mock.patch.object(self.runner, "git_env", return_value=env), \
                self.assertRaises(self.runner.RunError) as caught:
            self.runner.committed_revision(self.pack)
        self.assertIn("failed", str(caught.exception))

    def test_missing_git_is_a_readable_error(self):
        with mock.patch.object(self.runner.subprocess, "run", side_effect=FileNotFoundError), \
                self.assertRaises(self.runner.RunError) as caught:
            self.runner.git(self.pack, "status")
        self.assertIn("git not found", str(caught.exception))

    def run_pack(self, wanted=()):
        config = self.runner.load_config(self.pack)
        cur = FakeCursor()
        self.runner.Runner(self.pack, config, cur, "abc123", wanted, run_id="run-1").run()
        return cur

    def test_full_run_writes_stable_names(self):
        cur = self.run_pack()
        self.assertEqual(cur.executed[:3], ["use secondary roles none", "use role reader", "use warehouse wh"])
        out = json.loads((self.pack / "counts_results.json").read_text())
        self.assertEqual(out["rows"], [{"grp": "a", "n": 3}, {"grp": "b", "n": 5}])
        self.assertEqual(out["sql_revision"], "abc123")
        self.assertEqual(out["purpose"], "Counts by group")
        self.assertEqual(out["sql_hash_method"], "file-statement-v1")
        base = json.loads((self.pack / "study_base_run.json").read_text())
        self.assertEqual(base["scratch_table_rows"], {"base_people": 1})
        self.assertEqual(out["base_sha256"], base["base_sha256"])
        self.assertTrue((self.pack / "source_freshness_after_run.json").exists())
        self.assertEqual(sorted(p.name for p in self.pack.glob("*_results*.json")), ["counts_results.json"])

    def test_rerun_replaces_in_place(self):
        self.run_pack()
        self.run_pack()
        self.assertEqual(sorted(p.name for p in self.pack.glob("counts_results*.json")), ["counts_results.json"])

    def test_failed_run_writes_nothing(self):
        config = self.runner.load_config(self.pack)
        cur = FakeCursor()
        original = cur.execute

        def fail_on_freshness_after(sql):
            original(sql)
            if sql.startswith("select max") and any("select grp" in q for q in cur.executed):
                raise RuntimeError("warehouse went away")

        cur.execute = fail_on_freshness_after
        with self.assertRaises(RuntimeError):
            self.runner.Runner(self.pack, config, cur, "abc123").run()
        self.assertEqual(list(self.pack.glob("*.json")), [])

    def test_partial_run_refused_when_the_base_changed(self):
        self.run_pack()
        (self.pack / "study_base.sql").write_text(BASE.replace("1 as id", "2 as id"))
        with self.assertRaises(self.runner.RunError) as caught:
            self.runner.preflight(self.pack, ["counts"])
        self.assertIn("counts_results.json", str(caught.exception))
        self.assertEqual(self.runner.preflight(self.pack, []), [])

    def test_partial_run_names_its_base_record(self):
        self.run_pack(["counts"])
        self.assertTrue((self.pack / "study_base_run_counts.json").exists())
        self.assertTrue((self.pack / "source_freshness_after_run_counts.json").exists())
        self.assertFalse((self.pack / "study_base_run.json").exists())

    def test_config_template_has_every_setting(self):
        for name in ("CONNECTION", "ROLE", "WAREHOUSE", "CUTOFF", "values_at_run_time",
                     "PURPOSE", "FRESHNESS_SQL", "SCRATCH_TABLES"):
            self.assertIn(name, self.runner.RUN_CONFIG_TEMPLATE)


if __name__ == "__main__":
    unittest.main()
