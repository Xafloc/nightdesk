import sqlite3
"""Sunday chores (docs/UPKEEP.md section 5): the worktree survey, removing only on the owner's YES."""
import json
import os
import subprocess
import time
from datetime import datetime, timedelta

from nightdesk import board, cleanup, ledger, standing, weekly, worktrees
from nightdesk.control import Refused
from tests.util import TempCase

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def sunday(hour=13, weeks=0):
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    return (now + timedelta(days=6 - now.weekday(), weeks=weeks)).replace(hour=hour).timestamp()


def press_yes(db, item):
    with db as conn:
        conn.execute("UPDATE items SET state='answered', answer='yes' WHERE id=?", (item,))
        conn.execute("INSERT INTO presses(item_id, action, ts) VALUES (?, 'yes', ?)", (item, ledger.now_iso()))


class WeeklyTest(TempCase):
    def test_due_once_a_week_on_sunday_from_noon(self):
        self.assertFalse(weekly.due(self.db, "x", sunday(9)))
        self.assertFalse(weekly.due(self.db, "x", sunday(13) - 86400))          # Saturday
        self.assertTrue(weekly.due(self.db, "x", sunday(13)))
        self.assertFalse(weekly.due(self.db, "x", sunday(22)))
        self.assertTrue(weekly.due(self.db, "x", sunday(13, weeks=1)))
        self.assertTrue(weekly.due(self.db, "y", sunday(13)))                  # each chore its own week

    def test_yes_once_needs_a_pressed_yes_from_chief_or_owner_and_is_used_once(self):
        item = board.add(self.db, "decision", "Do it?", by="board")
        with self.assertRaisesRegex(Refused, "Only the chief"):
            weekly.yes_once(self.db, item, "someone", "k", "does it")
        with self.assertRaisesRegex(Refused, "needs the owner's YES"):
            weekly.yes_once(self.db, item, "owner", "k", "does it")
        with self.db as conn:                                                  # answered, but no press recorded
            conn.execute("UPDATE items SET state='answered', answer='yes' WHERE id=?", (item,))
        with self.assertRaisesRegex(Refused, "needs the owner's YES"):
            weekly.yes_once(self.db, item, "owner", "k", "does it")
        press_yes(self.db, item)
        weekly.yes_once(self.db, item, "owner", "k", "does it")
        with self.assertRaisesRegex(Refused, "already been used"):
            weekly.yes_once(self.db, item, "owner", "k", "does it")


class _Every:
    def __contains__(self, _):
        return True


class CleanupTest(TempCase):
    def setUp(self):
        super().setUp()
        from unittest import mock
        # this machine's own hidden processes (a user's server, say) must not decide these tests
        p = mock.patch.object(cleanup, "HIDDEN_DAEMONS", _Every())
        p.start()
        self.addCleanup(p.stop)
        self.repo = self.tmp / "orchard"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "dev")
        open(self.repo / "govkit.json", "w").write(json.dumps({"branches": {"working": "dev"}}))
        git(self.repo, "add", "govkit.json")
        git(self.repo, "commit", "-q", "-m", "one")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?,?)", (str(self.repo.resolve()), ledger.now_iso()))
        self.old = time.time() + 8 * 86400                                      # a week from now: all idle

    def wt(self, name, **kw):
        w = worktrees.create(self.db, str(self.repo), "grok", name, **kw)
        return w

    def test_e_a_detached_worktree_with_its_own_commit_is_kept(self):
        w = self.wt("det")
        git(w["path"], "checkout", "-q", "--detach")
        git(w["path"], "commit", "-q", "--allow-empty", "-m", "only here")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("commit(s) not in dev", kept[w["path"]])

    def test_e_ignored_files_and_a_desks_worktree_are_kept(self):
        open(self.repo / ".gitignore", "w").write(".env\n")
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-q", "-m", "ignore")
        w = self.wt("secrets")
        open(os.path.join(w["path"], ".env"), "w").write("LOCAL=1\n")
        d = self.wt("desk")
        standing.add(self.db, "claude", "desk-1", "Orchard desk", d["path"])
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("ignored files", kept[w["path"]])
        self.assertEqual(kept[d["path"]], "a desk works in it")

    def test_e_a_review_worktree_at_an_open_prs_head_stays_until_it_is_merged(self):
        feat = self.wt("feature")
        git(feat["path"], "commit", "-q", "--allow-empty", "-m", "unmerged PR work")
        r = worktrees.create(self.db, feat["path"], "claude", "pr-4", prefix="review")       # at the PR head
        s = cleanup.survey(self.db, time.time() + 3 * 86400)
        self.assertEqual(s["remove"], [])
        kept = {k["path"]: k["why"] for k in s["kept"]}
        self.assertIn("pull request's head is not merged into dev", kept[r["path"]])
        git(self.repo, "merge", "-q", "--ff-only", feat["branch"])
        self.assertIn(r["path"], [w["path"] for w in cleanup.survey(self.db, time.time() + 3 * 86400)["remove"]])

    def test_e_a_failed_removal_does_not_use_up_the_yes(self):
        merged = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        real = cleanup.subprocess.run
        def stuck(argv, *a, **kw):
            if "move" in argv:
                raise cleanup.subprocess.TimeoutExpired(argv, 600)
            return real(argv, *a, **kw)
        from unittest import mock
        with mock.patch.object(cleanup.subprocess, "run", stuck):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertIn("moving it took over", said[0])
        self.assertEqual(len(cleanup.archived(self.db)), 1)     # kept: the move may have happened before the timeout
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)           # the YES still works
        self.assertTrue(said[0].startswith("Archived"), said)
        self.assertEqual(len(cleanup.archived(self.db)), 1)

    def test_e2_only_nightdesks_own_worktrees_are_surveyed(self):
        mine = self.tmp / "owner-side"
        git(self.repo, "worktree", "add", "-q", "-b", "owner-branch", str(mine))       # the owner's, by hand
        s = cleanup.survey(self.db, self.old)
        self.assertNotIn(str(mine.resolve()), [w["path"] for w in s["remove"] + s["kept"]])

    def test_e2_untracked_files_count_even_when_git_hides_them(self):
        w = self.wt("hidden")
        git(w["path"], "config", "status.showUntrackedFiles", "no")
        open(os.path.join(w["path"], "draft.txt"), "w").write("not committed")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "has uncommitted or untracked work")

    def test_e2_no_new_survey_line_while_last_weeks_is_open(self):
        self.wt("merged")
        self.assertIsNotNone(cleanup.post(self.db, sunday(13, weeks=2)))
        self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=3)))

    def test_e3_a_parked_or_unacted_survey_line_holds_the_next(self):
        self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        with self.db as conn:
            conn.execute("UPDATE items SET state='parked' WHERE id=?", (item,))
        self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=3)))
        press_yes(self.db, item)                                               # YES, not yet pruned
        self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=4)))

    def test_e3_a_worktree_used_again_after_the_listing_is_kept(self):
        merged = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        r = self.db.query("SELECT value FROM kv WHERE key=?", (f"worktree_survey_{item}",))[0]["value"]
        listed = json.loads(r)
        listed[0]["last"] -= 100                                              # as if listed before the latest use
        with self.db as conn:
            conn.execute("UPDATE kv SET value=? WHERE key=?", (json.dumps(listed), f"worktree_survey_{item}"))
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(said, [f"Kept {merged['path']}: it was used again after it was listed."])
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"worktree_pruned_{item}",)))   # YES kept

    def test_only_clean_merged_unused_worktrees_are_offered(self):
        merged = self.wt("merged")
        ahead = self.wt("ahead")
        git(ahead["path"], "commit", "-q", "--allow-empty", "-m", "work")
        dirty = self.wt("dirty")
        open(os.path.join(dirty["path"], "notes.txt"), "w").write("unsaved")
        busy = self.wt("busy")
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s1", status_if_new="live", cwd=busy["path"])
        s = cleanup.survey(self.db, self.old)
        self.assertEqual([w["path"] for w in s["remove"]], [merged["path"]])
        why = {os.path.basename(k["path"]): k["why"] for k in s["kept"]}
        self.assertIn("commit(s) not in dev", why[os.path.basename(ahead["path"])])
        self.assertEqual(why[os.path.basename(dirty["path"])], "has uncommitted or untracked work")
        self.assertEqual(why[os.path.basename(busy["path"])], "a session is running in it")
        now = {k["path"]: k["why"] for k in cleanup.survey(self.db)["kept"]}
        self.assertEqual(now[merged["path"]], "used in the last 7 days")                       # not idle yet

    def test_a_review_worktree_goes_after_two_days(self):
        r = self.wt("pr-3", prefix="review")
        self.assertEqual([w["path"] for w in cleanup.survey(self.db, time.time() + 3 * 86400)["remove"]], [r["path"]])

    def test_posted_on_sunday_and_removed_only_on_yes(self):
        merged = self.wt("merged")
        self.assertIsNone(cleanup.post(self.db, self.old if datetime.fromtimestamp(self.old).weekday() != 6 else self.old - 86400))
        item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(item)
        self.assertIn("Archive 1 old worktree Nightdesk made, to be deleted after 30 days", board.get(self.db, item)["summary"])
        with self.assertRaisesRegex(Refused, "needs the owner's YES"):
            cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertTrue(os.path.isdir(merged["path"]))
        press_yes(self.db, item)
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        dest = self.dest_of(merged["path"])
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith(f"Archived {merged['path']} to {dest}; it is deleted no sooner than Sunday"), said)
        self.assertFalse(os.path.exists(merged["path"]))
        self.assertTrue(os.path.isdir(dest))                                   # files and history kept for 30 days
        self.assertEqual(os.path.basename(os.path.dirname(dest)), cleanup.ARCHIVE_DIR)
        self.assertIn(merged["branch"], git(self.repo, "branch", "--format=%(refname:short)").split())
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM worktrees")[0]["n"], 0)
        with self.assertRaisesRegex(Refused, "already been used"):
            cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(self.sweep(weeks=3), [])                              # not 30 days yet
        self.assertTrue(os.path.isdir(dest))
        self.assertEqual(self.sweep(), [f"Deleted {dest} and branch {merged['branch']}."])
        self.assertFalse(os.path.exists(dest))
        self.assertNotIn(merged["branch"], git(self.repo, "branch", "--format=%(refname:short)").split())
        self.assertEqual(cleanup.archived(self.db), [])
        line = self.db.query("SELECT summary FROM items WHERE kind='task' ORDER BY id DESC LIMIT 1")[0]["summary"]
        self.assertIn("1 deleted after 30 days, 0 kept", line)

    def test_work_added_after_the_listing_is_kept(self):
        merged = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        open(os.path.join(merged["path"], "new.txt"), "w").write("started after the survey")
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(said, [f"Kept {merged['path']}: has uncommitted or untracked work."])
        self.assertTrue(os.path.isdir(merged["path"]))

    def test_f_hidden_files_keep_a_worktree(self):
        open(self.repo / "conf.txt", "w").write("a\n")
        git(self.repo, "add", "conf.txt")
        git(self.repo, "commit", "-q", "-m", "conf")
        skip, assume = self.wt("skip"), self.wt("assume")
        git(skip["path"], "update-index", "--skip-worktree", "conf.txt")
        git(assume["path"], "update-index", "--assume-unchanged", "conf.txt")
        for w in (skip, assume):
            open(os.path.join(w["path"], "conf.txt"), "w").write("local change git will not show\n")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        for w in (skip, assume):
            self.assertIn("skip-worktree or assume-unchanged", kept[w["path"]])

    def test_f_files_in_an_uninitialised_submodule_folder_keep_a_worktree(self):
        lib = self.tmp / "lib"
        lib.mkdir()
        git(lib, "init", "-q", "-b", "main")
        git(lib, "commit", "-q", "--allow-empty", "-m", "lib")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor/lib")
        git(self.repo, "commit", "-q", "-m", "sub")
        w = self.wt("sub")                                         # a new worktree: the submodule is not initialised
        os.makedirs(os.path.join(w["path"], "vendor", "lib"), exist_ok=True)
        open(os.path.join(w["path"], "vendor", "lib", "notes.txt"), "w").write("kept here by hand")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("vendor/lib, a submodule that is not initialised", kept[w["path"]])

    def test_f_no_working_branch_means_nothing_goes(self):
        git(self.repo, "rm", "-q", "govkit.json")
        git(self.repo, "commit", "-q", "-m", "no govkit")
        w = self.wt("merged")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("working branch is unknown", kept[w["path"]])             # never HEAD

    def test_f_only_the_agent_branch_nightdesk_made_is_deleted(self):
        a = self.wt("merged")
        r = self.wt("pr-5", prefix="review")
        other = self.wt("moved")
        git(other["path"], "checkout", "-q", "-b", "owner-named")                # no longer on Nightdesk's branch
        item = cleanup.post(self.db, sunday(13, weeks=2))
        detail = board.get(self.db, item)["detail"]
        self.assertIn("`git branch -d` on the 1 agent/... branch Nightdesk created", detail)
        press_yes(self.db, item)
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(sum(x.startswith("Archived") for x in said), 3, said)
        da, dr, do = self.dest_of(a["path"]), self.dest_of(r["path"]), self.dest_of(other["path"])
        said = self.sweep()
        self.assertIn(f"Deleted {da} and branch {a['branch']}.", said)
        self.assertIn(f"Deleted {dr}.", said)
        self.assertIn(f"Deleted {do}.", said)
        branches = git(self.repo, "branch", "--format=%(refname:short)").split()
        self.assertNotIn(a["branch"], branches)
        self.assertIn(r["branch"], branches)
        self.assertIn("owner-named", branches)

    def test_f_ended_sessions_that_cannot_resume_are_named(self):
        w = self.wt("merged")
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-old", status_if_new="ended", cwd=w["path"])
        item = cleanup.post(self.db, sunday(13, weeks=2))
        it = board.get(self.db, item)
        self.assertIn("1 ended session worked in these folders", it["detail"])
        self.assertIn("cannot be resumed", it["detail"])
        self.assertIn(", 1 ended session", it["detail"])

    def test_f_a_survey_that_fails_does_not_claim_the_week(self):
        self.wt("merged")
        from unittest import mock
        with mock.patch.object(cleanup, "survey", side_effect=RuntimeError("git broke")):
            with self.assertRaises(RuntimeError):
                cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(cleanup.post(self.db, sunday(13, weeks=2)))        # the same Sunday, tried again

    def test_f_a_yes_that_removed_nothing_does_not_stall_the_next_survey(self):
        w = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        open(os.path.join(w["path"], "new.txt"), "w").write("busy again")
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertTrue(said[0].startswith("Kept"))
        os.remove(os.path.join(w["path"], "new.txt"))
        self.assertIsNotNone(cleanup.post(self.db, sunday(13, weeks=3)))

    def test_g_a_line_closed_with_board_done_does_not_hold_the_survey(self):
        self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        with self.db as conn:                                                  # nd board done N keeps the YES
            conn.execute("UPDATE items SET state='done' WHERE id=?", (item,))
        self.assertIsNotNone(cleanup.post(self.db, sunday(13, weeks=3)))

    def test_g_a_name_git_cannot_decode_keeps_that_worktree_and_the_survey_goes_on(self):
        bad = self.wt("bad")
        good = self.wt("good")
        from unittest import mock
        real = cleanup._hidden
        def boom(path):
            if path == bad["path"]:
                raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")
            return real(path)
        with mock.patch.object(cleanup, "_hidden", boom):
            s = cleanup.survey(self.db, self.old)
        self.assertEqual([w["path"] for w in s["remove"]], [good["path"]])
        self.assertIn("could not be checked", {k["path"]: k["why"] for k in s["kept"]}[bad["path"]])
        name = os.path.join(good["path"], "caf\udce9.txt")                   # a real non-UTF-8 name, tracked
        try:
            open(os.fsencode(name), "w").close()
        except (OSError, UnicodeEncodeError):
            self.skipTest("this file system refuses non-UTF-8 names")
        git(good["path"], "add", "-A")
        git(good["path"], "commit", "-q", "-m", "odd name")
        git(self.repo, "merge", "-q", "--ff-only", good["branch"])
        self.assertIn(good["path"], [w["path"] for w in cleanup.survey(self.db, self.old)["remove"]])

    def test_g_an_initialised_submodule_keeps_a_worktree(self):
        lib = self.tmp / "lib"
        lib.mkdir()
        git(lib, "init", "-q", "-b", "main")
        git(lib, "commit", "-q", "--allow-empty", "-m", "lib")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor/lib")
        git(self.repo, "commit", "-q", "-m", "sub")
        w = self.wt("sub")
        git(w["path"], "-c", "protocol.file.allow=always", "submodule", "update", "-q", "--init")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("removes only by force", kept[w["path"]])

    def test_g_a_session_seen_there_recently_counts_as_use(self):
        w = self.wt("talked")
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-talk", status_if_new="ended", cwd=w["path"])
            conn.execute("UPDATE sessions SET last_seen=?, ended_at=? WHERE cwd=?",
                         (datetime.fromtimestamp(self.old - 86400).astimezone().isoformat(), None, w["path"]))
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "used in the last 7 days")

    def test_g_routines_and_up_next_cards_keep_a_worktree(self):
        j, p = self.wt("job"), self.wt("plan")
        with self.db as conn:
            conn.execute("INSERT INTO jobs(name, kind, target, sched, created_by, created_at) VALUES"
                         " ('n', 'night', ?, 'night', 'owner', ?)", (j["path"], ledger.now_iso()))
            conn.execute("INSERT INTO plans(name, cwd, created_at) VALUES ('p', ?, ?)", (p["path"], ledger.now_iso()))
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[j["path"]], "a launch or night routine starts there")
        self.assertEqual(kept[p["path"]], "an Up next card would start there")

    def test_h_git_failing_to_list_worktrees_does_not_use_up_the_week(self):
        self.wt("merged")
        real = cleanup._git
        def broken(cwd, *args, **kw):
            return None if args[:2] == ("worktree", "list") else real(cwd, *args, **kw)
        from unittest import mock
        with mock.patch.object(cleanup, "_git", broken):
            self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=2)))
        self.assertIsNotNone(cleanup.post(self.db, sunday(13, weeks=2)))

    def test_h_a_repository_git_never_lists_does_not_hold_the_others(self):
        self.wt("merged")
        other = self.tmp / "pear"
        other.mkdir()
        git(other, "init", "-q", "-b", "dev")
        git(other, "commit", "-q", "--allow-empty", "-m", "one")
        worktrees.create(self.db, str(other), "grok", "p")
        real = cleanup._git
        def broken(cwd, *args, **kw):
            if args[:2] == ("worktree", "list") and os.path.realpath(cwd) == str(other.resolve()):
                return None
            return real(cwd, *args, **kw)
        from unittest import mock
        with mock.patch.object(cleanup, "_git", broken):
            for _ in range(cleanup.FAIL_TRIES - 1):
                self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=2)))
            item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(item)
        self.assertIn(f"Not surveyed (git could not list its worktrees): {other.resolve()}",
                      board.get(self.db, item)["detail"])

    def test_h_a_board_line_refused_gives_the_week_back(self):
        self.wt("merged")
        from unittest import mock
        with mock.patch.object(cleanup.board, "add", side_effect=Refused("too long")):
            with self.assertRaises(Refused):
                cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(cleanup.post(self.db, sunday(13, weeks=2)))

    def test_h_python_caches_do_not_keep_a_worktree_and_go_with_it(self):
        open(self.repo / ".gitignore", "w").write("__pycache__/\n.env\n")
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-q", "-m", "ignore")
        w = self.wt("tested")
        os.makedirs(os.path.join(w["path"], "pkg", "__pycache__"))
        open(os.path.join(w["path"], "pkg", "__pycache__", "m.cpython-313.pyc"), "w").write("x")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(item, cleanup.survey(self.db, sunday(13, weeks=2)))
        press_yes(self.db, item)
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertTrue(said[0].startswith("Archived"), said)
        dest = self.dest_of(w["path"])
        self.assertEqual(self.sweep(), [f"Deleted {dest} and branch {w['branch']}."])
        self.assertFalse(os.path.exists(dest))
        e = self.wt("env")
        os.makedirs(os.path.join(e["path"], "__pycache__"))
        open(os.path.join(e["path"], ".env"), "w").write("LOCAL=1\n")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("ignored files", kept[e["path"]])

    def test_i_an_uninitialised_submodule_path_with_a_space_is_read_whole(self):
        lib = self.tmp / "lib"
        lib.mkdir()
        git(lib, "init", "-q", "-b", "main")
        git(lib, "commit", "-q", "--allow-empty", "-m", "lib")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor/my lib")
        git(self.repo, "commit", "-q", "-m", "sub")
        w = self.wt("space")
        os.makedirs(os.path.join(w["path"], "vendor", "my lib"), exist_ok=True)
        open(os.path.join(w["path"], "vendor", "my lib", "notes.txt"), "w").write("by hand")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("files in vendor/my lib", kept[w["path"]])

    def test_i_a_live_process_now_inside_a_worktree_keeps_it(self):
        from nightdesk import procs
        w = self.wt("moved-in")
        p = subprocess.Popen(["sleep", "30"], cwd=w["path"])
        self.addCleanup(p.kill)
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-elsewhere", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE cwd=?", (str(self.repo),)).fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, p.pid, procs.proc_start(p.pid), procs.boot_id()))
        if not os.path.isdir(f"/proc/{p.pid}"):
            self.skipTest("no /proc here")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "a session is running in it")

    def test_i_a_branch_git_will_not_delete_is_reported(self):
        w = self.wt("merged-elsewhere")
        git(w["path"], "commit", "-q", "--allow-empty", "-m", "work")
        git(self.repo, "merge", "-q", "--ff-only", w["branch"])
        git(self.repo, "checkout", "-q", "-b", "older", "HEAD~1")        # the main checkout lacks the commit
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        cleanup.prune(self.db, self.data, item, "owner", self.old)
        dest = self.dest_of(w["path"])
        said = self.sweep()
        self.assertTrue(said[0].startswith(f"Deleted {dest}; branch {w['branch']} was kept: "), said)

    def test_i_weekly_upkeep_and_a_waiting_night_job_keep_a_worktree(self):
        u, n = self.wt("upkept"), self.wt("night")
        with self.db as conn:
            conn.execute("INSERT INTO upkeep(cwd, routine, day, chosen_at) VALUES (?, 'deps', 'mon', ?)",
                         (u["path"], ledger.now_iso()))
            conn.execute("INSERT INTO jobs(name, kind, target, sched, enabled, created_by, created_at) VALUES"
                         " ('n', 'night', ?, 'night', 0, 'owner', ?)", (n["path"], ledger.now_iso()))
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[u["path"]], "weekly upkeep is ticked for it")
        self.assertEqual(kept[n["path"]], "a launch or night routine starts there")

    def test_j_an_unreadable_live_folder_keeps_every_worktree(self):
        w = self.wt("merged")
        from unittest import mock
        with mock.patch.object(cleanup, "_proc_cwds", return_value=[cleanup.UNREAD]):
            kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "a live session's current folder could not be read")

    def test_j_macos_reads_the_folder_with_lsof(self):
        from unittest import mock
        from nightdesk import procs
        done = subprocess.CompletedProcess([], 0, stdout="p123\nfcwd\nn/srv/work/orchard.grok-a\n", stderr="")
        with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", return_value=done):
            self.assertEqual(cleanup._cwd_of(123), "/srv/work/orchard.grok-a")
        with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", side_effect=OSError), \
                mock.patch.object(procs, "proc_start", return_value=1):
            self.assertIs(cleanup._cwd_of(123), cleanup.LSOF_FAILED)       # lsof failing is not a hidden folder
        for out, code, want in (("p123\nfcwd\n", 1, cleanup.UNREAD),          # listed without a folder: hidden
                                ("p123\nfcwd\nncwd|rtd info error: Operation not permitted\n", 0, cleanup.UNREAD),
                                ("", 1, cleanup.LSOF_FAILED), ("p123\n", 2, cleanup.LSOF_FAILED)):
            r = subprocess.CompletedProcess([], code, stdout=out, stderr="")
            with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", return_value=r), \
                    mock.patch.object(procs, "proc_start", return_value=1):
                self.assertIs(cleanup._cwd_of(123), want, (out, code))
        with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", side_effect=OSError), \
                mock.patch.object(procs, "proc_start", return_value=None):
            self.assertIsNone(cleanup._cwd_of(123))                         # gone

    def test_j_an_undecodable_name_in_a_kept_reason_does_not_block_the_line(self):
        self.wt("merged")
        k = self.wt("odd")
        from unittest import mock
        real = cleanup.why_kept
        def why(db, repo, w, live, now):
            return "has files in vendor/caf\udce9, a submodule that is not initialised" if w["path"] == k["path"] \
                else real(db, repo, w, live, now)
        with mock.patch.object(cleanup, "why_kept", why):
            item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIn("vendor/caf\ufffd", board.get(self.db, item)["detail"])

    def test_k_a_tag_named_like_the_working_branch_is_not_taken_for_it(self):
        w = self.wt("tagged")
        git(w["path"], "commit", "-q", "--allow-empty", "-m", "unmerged")
        git(self.repo, "tag", "dev", w["branch"])                       # a tag shadowing the branch name
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("commit(s) not in dev", kept[w["path"]])

    def test_k_a_session_starting_during_the_checks_keeps_the_worktree(self):
        w = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        real = cleanup.why_kept
        def slow(db, repo, wt, live, now):
            out = real(db, repo, wt, live, now)
            with db as conn:                                            # a launch lands meanwhile, last_seen unset
                ledger.ensure_session(conn, "claude", "s-new", status_if_new="starting", cwd=w["path"])
            return out
        from unittest import mock
        with mock.patch.object(cleanup, "why_kept", slow):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(said, [f"Kept {w['path']}: a session started in it while it was being checked."])
        self.assertTrue(os.path.isdir(w["path"]))

    def _repo_in(self, name, ws=None, project_at=None):
        r = self.tmp / name
        r.mkdir()
        open(r / "govkit.json", "w").write(json.dumps({"branches": {"working": "dev"}}))
        git(r, "init", "-q", "-b", "dev")
        git(r, "add", "govkit.json")
        git(r, "commit", "-q", "-m", "one")
        folder = str((r / project_at).resolve()) if project_at else str(r.resolve())
        os.makedirs(folder, exist_ok=True)
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, workspace_id, created_at) VALUES (?,?,?)", (folder, ws, ledger.now_iso()))
        return r

    def _ws(self, name):
        with self.db as conn:
            return conn.execute("INSERT INTO workspaces(name, created_at) VALUES (?, ?)", (name, ledger.now_iso())).lastrowid

    def test_l_one_line_per_workspace_never_mixed(self):
        a, b = self._ws("Alpha"), self._ws("Beta")
        ra, rb = self._repo_in("apple", a), self._repo_in("berry", b, project_at="app")   # b: a subfolder project
        wa = worktrees.create(self.db, str(ra), "grok", "x")
        wb = worktrees.create(self.db, str(rb), "grok", "y")
        cleanup.post(self.db, sunday(13, weeks=2))
        lines = {r["workspace_id"]: r["detail"] for r in self.db.query(
            "SELECT workspace_id, detail FROM items WHERE kind='decision' AND summary LIKE 'Archive %'")}
        self.assertEqual(set(lines) - {None}, {a, b})
        self.assertIn(wa["path"], lines[a])
        self.assertNotIn(wb["path"], lines[a])
        self.assertIn(wb["path"], lines[b])
        self.assertNotIn(wa["path"], lines[b])

    def test_l_folders_filed_in_two_workspaces_get_no_line(self):
        a, b = self._ws("Alpha"), self._ws("Beta")
        r = self._repo_in("split", a)
        with self.db as conn:
            os.makedirs(r / "sub", exist_ok=True)
            conn.execute("INSERT INTO projects(cwd, workspace_id, created_at) VALUES (?,?,?)",
                         (str((r / "sub").resolve()), b, ledger.now_iso()))
        worktrees.create(self.db, str(r), "grok", "z")
        self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=2)))
        self.assertFalse([x for x in self.db.query("SELECT detail FROM items WHERE kind='decision'")
                          if "split" in (x["detail"] or "")])

    def test_m_a_live_process_that_cannot_be_read_keeps_everything(self):
        w = self.wt("merged")
        from nightdesk import procs
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-busy", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-busy'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        U, N = cleanup.UNREAD, cleanup.UNNAMED
        with mock.patch.object(cleanup, "_children", return_value=None):          # ps or /proc failed
            self.assertEqual(cleanup._proc_cwds(self.db), [U, N + "a session's child processes could not be listed"])
        with mock.patch.object(procs, "proc_start", return_value=None):           # start time unreadable, still there
            self.assertEqual(cleanup._proc_cwds(self.db), [U, N + "a session's process could not be proven"])
        with mock.patch.object(cleanup, "_proc_cwds", return_value=[cleanup.UNREAD]):
            for _ in range(cleanup.FAIL_TRIES - 1):
                self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=2)))
            self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key='weekly_worktrees'"))   # not claimed yet

    def test_m_submodule_data_left_after_deinit_keeps_a_worktree(self):
        w = self.wt("deinit")
        gd = git(w["path"], "rev-parse", "--absolute-git-dir")
        os.makedirs(os.path.join(gd, "modules", "vendor"))
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("modules/", kept[w["path"]])

    def test_m_an_interrupted_prune_does_not_hold_next_sunday(self):
        self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertFalse(cleanup._pending(self.db))

    def test_n_a_paused_rebase_keeps_a_worktree(self):
        for n in ("rebase-merge", "MERGE_HEAD"):
            w = self.wt(f"busy-{n.lower()}")
            gd = git(w["path"], "rev-parse", "--absolute-git-dir")
            target = os.path.join(gd, n)
            os.makedirs(target) if n == "rebase-merge" else open(target, "w").close()
            kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
            self.assertEqual(kept[w["path"]], f"a git operation is in progress in it ({n})")

    def test_n_an_unreadable_folder_at_the_last_look_keeps_it_without_crashing(self):
        w = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        from unittest import mock
        calls = []
        def live(db):
            calls.append(1)
            return [] if len(calls) == 1 else [cleanup.UNREAD]
        with mock.patch.object(cleanup, "_live", live):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(said, [f"Kept {w['path']}: a live session's current folder could not be read just before removing."])

    def test_n_a_project_stored_through_a_link_keeps_its_workspace(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
            link = self.tmp / "linked"
            os.symlink(self.repo, link)
            conn.execute("UPDATE projects SET cwd=?, workspace_id=? WHERE cwd=?", (str(link), a, str(self.repo.resolve())))
        self.assertEqual(cleanup._workspace_of(self.db, str(self.repo.resolve())), a)

    def test_o_commits_left_on_a_detached_head_keep_a_worktree(self):
        w = self.wt("left")
        git(w["path"], "checkout", "-q", "--detach")
        git(w["path"], "commit", "-q", "--allow-empty", "-m", "only in the reflog")
        git(w["path"], "checkout", "-q", w["branch"])                 # back on the merged agent branch
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "its HEAD history holds commits no branch or tag reaches")

    def test_o_a_process_outliving_its_end_still_counts(self):
        w = self.wt("ending")
        from nightdesk import procs
        p = subprocess.Popen(["sleep", "30"], cwd=w["path"])
        self.addCleanup(p.kill)
        if not os.path.isdir(f"/proc/{p.pid}"):
            self.skipTest("no /proc here")
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-ending", status_if_new="killed", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-ending'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, p.pid, procs.proc_start(p.pid), procs.boot_id()))
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "a session is running in it")

    def test_o_an_open_run_of_an_ended_session_still_counts(self):
        w = self.wt("ending")
        from nightdesk import procs
        p = subprocess.Popen(["sleep", "30"], cwd=w["path"])
        self.addCleanup(p.kill)
        if not os.path.isdir(f"/proc/{p.pid}"):
            self.skipTest("no /proc here")
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-gone", status_if_new="ended", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-gone'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, p.pid, procs.proc_start(p.pid), procs.boot_id()))
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "a session is running in it")

    def test_p_a_reflog_too_long_to_check_keeps_the_worktree(self):
        w = self.wt("long")
        from unittest import mock
        with mock.patch.object(cleanup, "REFLOG_MAX", 1):
            kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("too long to check", kept[w["path"]])

    def test_p_refs_of_its_own_keep_the_worktree(self):
        w = self.wt("own")
        git(w["path"], "commit", "-q", "--allow-empty", "-m", "held by a worktree ref")
        git(w["path"], "update-ref", "refs/worktree/keep", "HEAD")
        git(w["path"], "reset", "-q", "--hard", "HEAD~1")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("refs of its own", kept[w["path"]])

    def test_p_a_missing_children_file_on_a_live_thread_is_unread(self):
        from unittest import mock
        real_open = open
        def no_children(f, *a, **kw):
            if str(f).endswith("/children"):
                raise FileNotFoundError(f)
            return real_open(f, *a, **kw)
        if not os.path.isdir(f"/proc/{os.getpid()}/task"):
            self.skipTest("no /proc here")
        with mock.patch("builtins.open", no_children):
            self.assertIsNone(cleanup._children(os.getpid()))

    def test_p_a_worktree_filed_in_its_own_workspace_is_not_listed_elsewhere(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
            b = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Beta', ?)", (ledger.now_iso(),)).lastrowid
            conn.execute("UPDATE projects SET workspace_id=?", (a,))
        w = self.wt("private")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, workspace_id, created_at) VALUES (?,?,?)", (w["path"], b, ledger.now_iso()))
        cleanup.post(self.db, sunday(13, weeks=2))
        self.assertFalse([x for x in self.db.query("SELECT detail FROM items WHERE kind='decision'")
                          if w["path"] in (x["detail"] or "")])

    def test_r_a_deeply_nested_process_inside_a_worktree_keeps_it(self):
        from nightdesk import procs
        w = self.wt("deep")
        p = subprocess.Popen(["sh", "-c", f"sh -c 'sh -c \"cd {w['path']} && sleep 30\"'"])
        self.addCleanup(lambda: subprocess.run(["pkill", "-P", str(p.pid)]) and None)
        self.addCleanup(p.kill)
        if not os.path.isdir(f"/proc/{p.pid}"):
            self.skipTest("no /proc here")
        time.sleep(0.3)
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-deep", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-deep'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, p.pid, procs.proc_start(p.pid), procs.boot_id()))
        self.assertIn(os.path.realpath(w["path"]), cleanup._proc_cwds(self.db))

    def test_s_an_owners_worktree_at_a_reused_path_is_never_offered(self):
        w = self.wt("reused")
        git(self.repo, "worktree", "remove", w["path"])                       # removed outside Nightdesk
        git(self.repo, "worktree", "add", "-q", "-b", "owner-own", w["path"])  # the owner's, same path
        gd = git(w["path"], "rev-parse", "--absolute-git-dir")
        later = time.time() + 2 * 3600
        os.utime(os.path.join(gd, "commondir"), (later, later))                # made well after Nightdesk's row
        s = cleanup.survey(self.db, self.old)
        self.assertNotIn(os.path.realpath(w["path"]), [x["path"] for x in s["remove"] + s["kept"]])

    def test_s_rows_git_no_longer_lists_are_dropped(self):
        w = self.wt("gone")
        git(self.repo, "worktree", "remove", w["path"])
        cleanup.survey(self.db, self.old)
        self.assertFalse(self.db.query("SELECT 1 FROM worktrees WHERE path=?", (w["path"],)))

    def sweep(self, weeks=7):
        """The archive sweep on a Sunday well past ARCHIVE_DAYS after `self.old`, when prune archived."""
        return cleanup.sweep(self.db, self.data, sunday(13, weeks=weeks))

    def dest_of(self, was):
        return next(d for d, v in cleanup.archived(self.db) if v.get("was") == was)

    def cli(self, *argv):
        import contextlib, io
        from unittest import mock
        from nightdesk import cli
        out = io.StringIO()
        with mock.patch.object(cli, "_me", lambda: "owner"), mock.patch.object(cli, "_db", lambda: self.db), \
                contextlib.redirect_stdout(out):
            cli.main(["worktrees", *argv])
        return out.getvalue()

    def test_t_nd_worktrees_lists_and_prunes_through_the_cli(self):
        w = self.wt("merged")
        from unittest import mock
        real = cleanup.survey
        with mock.patch.object(cleanup, "survey", lambda db, now=None: real(db, self.old)):
            out = self.cli()
        self.assertIn(f"could go: {w['path']}", out)
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        with mock.patch.object(cleanup.time, "time", lambda: self.old):
            out = self.cli("prune", "--item", str(item))
        self.assertIn(f"Archived {w['path']}", out)
        with mock.patch.object(cleanup, "survey", lambda db, now=None: real(db, self.old)):
            out = self.cli()
        self.assertIn(f"archived: {self.dest_of(w['path'])} (was {w['path']}): deleted no sooner than Sunday", out)

    def test_t_nd_worktrees_names_a_repository_git_could_not_list(self):
        self.wt("merged")
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", return_value=None):
            out = self.cli()
        self.assertIn("git could not list its worktrees", out)
        self.assertNotIn("No worktrees Nightdesk made.", out)

    def test_t_refs_of_its_own_count_even_with_an_empty_reflog(self):
        w = self.wt("noreflog")
        git(w["path"], "commit", "-q", "--allow-empty", "-m", "held by a worktree ref")
        git(w["path"], "update-ref", "refs/worktree/keep", "HEAD")
        git(w["path"], "reset", "-q", "--hard", "HEAD~1")
        from unittest import mock
        real = cleanup._git
        def empty_reflog(cwd, *args, **kw):                         # as with reflogs off or expired
            return "" if args[:2] == ("reflog", "show") else real(cwd, *args, **kw)
        with mock.patch.object(cleanup, "_git", empty_reflog):
            self.assertIn("refs of its own", cleanup._unreachable_reflog(w["path"]))

    def test_t_a_session_filed_in_its_own_workspace_keeps_the_line_apart(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
            b = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Beta', ?)", (ledger.now_iso(),)).lastrowid
            conn.execute("UPDATE projects SET workspace_id=?", (a,))
        w = self.wt("moved-session")
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-private", status_if_new="ended", cwd=w["path"])
            conn.execute("UPDATE sessions SET workspace_id=? WHERE cwd=?", (b, w["path"]))
        self.assertIs(cleanup._workspace_of(self.db, str(self.repo.resolve()), w["path"]), cleanup.AMBIGUOUS)

    def test_u_two_rows_for_one_folder_in_two_workspaces_are_ambiguous(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
            b = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Beta', ?)", (ledger.now_iso(),)).lastrowid
            conn.execute("UPDATE projects SET workspace_id=?", (a,))
            link = self.tmp / "same"
            os.symlink(self.repo, link)
            conn.execute("INSERT INTO projects(cwd, workspace_id, created_at) VALUES (?,?,?)", (str(link), b, ledger.now_iso()))
        self.assertIs(cleanup._workspace_of(self.db, str(self.repo.resolve())), cleanup.AMBIGUOUS)

    def test_u_a_worktree_added_again_minutes_later_is_not_ours(self):
        w = self.wt("soon")
        gd = git(w["path"], "rev-parse", "--absolute-git-dir")
        st = os.stat(os.path.join(gd, "commondir")).st_mtime
        os.utime(os.path.join(gd, "commondir"), (st + 60, st + 60))           # made a minute after the row
        self.assertFalse(cleanup._ours(self.db, w["path"]))
        os.utime(os.path.join(gd, "commondir"), (st, st))
        self.assertTrue(cleanup._ours(self.db, w["path"]))

    def test_v_only_generated_files_in_a_cache_folder_are_disposable(self):
        for rel, ok in [("pkg/__pycache__/m.cpython-313.pyc", True), ("pkg/__pycache__/secrets.env", False),
                        (".pytest_cache/README.md", True), (".pytest_cache/v/cache/lastfailed", True),
                        (".pytest_cache/notes.txt", False), (".mypy_cache/3.13/os.meta.json", True),
                        (".mypy_cache/note.txt", False), (".ruff_cache/0.6.9/12345", True),
                        (".ruff_cache/data.env", False), ("m.pyc", False), (".env", False),
                        (".pytest_cache/v/cache/nodeids", True), (".pytest_cache/v/cache/.env", False),
                        (".pytest_cache/v/cache/notes.txt", False), (".mypy_cache/3.11/secrets.json", False),
                        (".mypy_cache/3.11/pkg/mod.data.json", True), (".mypy_cache/3.11/x.ff", False),
                        (".mypy_cache/3.11/@plugins_snapshot.json", True)] + [
                        (f"{d}/{n}", False) for d in ("pkg/__pycache__", ".pytest_cache", ".pytest_cache/v/cache",
                                                      ".mypy_cache", ".mypy_cache/3.11", ".ruff_cache",
                                                      ".ruff_cache/0.6.9") for n in (".env", "secrets.json")]:
            self.assertEqual(cleanup._cache_file(rel), ok, rel)

    def test_v_an_env_inside_pycache_keeps_the_worktree(self):
        open(self.repo / ".gitignore", "w").write("__pycache__/\n")
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-q", "-m", "ignore")
        w = self.wt("hidden-env")
        os.makedirs(os.path.join(w["path"], "pkg", "__pycache__"))
        open(os.path.join(w["path"], "pkg", "__pycache__", "m.cpython-313.pyc"), "w").write("x")
        open(os.path.join(w["path"], "pkg", "__pycache__", "secrets.env"), "w").write("LOCAL=1\n")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertIn("ignored files", kept[w["path"]])

    def test_w_a_background_process_outside_any_session_keeps_the_worktree(self):
        w = self.wt("nohup")
        p = subprocess.Popen(["sleep", "30"], cwd=w["path"], start_new_session=True)   # no run row, no session
        self.addCleanup(p.kill)
        if not os.path.isdir(f"/proc/{p.pid}"):
            self.skipTest("no /proc here")
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        self.assertEqual(kept[w["path"]], "a session is running in it")

    def test_x_a_folder_git_cannot_open_keeps_the_worktree(self):
        if os.getuid() == 0:
            self.skipTest("root reads everything")
        w = self.wt("locked-out")
        d = os.path.join(w["path"], "private")
        os.makedirs(d)
        open(os.path.join(d, "notes.txt"), "w").write("mine")
        os.chmod(d, 0)
        try:
            kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}
        finally:
            os.chmod(d, 0o755)
        self.assertTrue(kept[w["path"]].startswith("git could not read all of it"), kept[w["path"]])

    def test_y_an_ignored_file_made_during_the_checks_keeps_the_worktree(self):
        open(self.repo / ".gitignore", "w").write(".env\n")
        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-q", "-m", "ignore")
        w = self.wt("late-env")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        real = cleanup._unreachable_reflog
        def slow(path):
            out = real(path)
            open(os.path.join(path, ".env"), "w").write("LOCAL=1\n")        # made after the status check
            return out
        from unittest import mock
        with mock.patch.object(cleanup, "_unreachable_reflog", slow):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(said, [f"Kept {w['path']}: has ignored files (an .env or local data, say), which removing would "
                                "delete (seen just before removing)."])
        self.assertTrue(os.path.exists(os.path.join(w["path"], ".env")))

    def test_y_a_hidden_process_of_ours_is_unknown_unless_a_known_daemon(self):
        from unittest import mock
        import builtins
        real_readlink, real_open = os.readlink, builtins.open
        me = str(os.getpid())
        def readlink(p, *a, **kw):
            if p == f"/proc/{me}/cwd":
                raise PermissionError(p)
            return real_readlink(p, *a, **kw)
        for comm, want in (("myjob", [cleanup.UNREAD, f"{cleanup.UNREAD}:myjob (pid {me})"]), ("ssh-agent", None)):
            def fake_open(f, *a, _c=comm, **kw):
                if str(f) == f"/proc/{me}/comm":
                    import io
                    return io.StringIO(_c + "\n")
                return real_open(f, *a, **kw)
            if not os.path.isdir(f"/proc/{me}"):
                self.skipTest("no /proc here")
            real_listdir = os.listdir
            def listdir(d, *a, **kw):
                return [me] if d == "/proc" else real_listdir(d, *a, **kw)
            with mock.patch.object(cleanup.os, "readlink", readlink), mock.patch("builtins.open", fake_open), \
                    mock.patch.object(cleanup, "HIDDEN_DAEMONS", {"ssh-agent", "gpg-agent", "systemd", "(sd-pam)"}), \
                    mock.patch.object(cleanup.os, "listdir", listdir):
                out = cleanup._own_cwds()
            if want:
                self.assertEqual(out, want, comm)
            else:
                self.assertNotIn(cleanup.UNREAD, out, comm)

    def test_y_the_skip_setting_and_a_reason_that_names_the_process(self):
        from unittest import mock
        with mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()):
            open(self.config / "config.toml", "w").write('[worktrees]\nskip_processes = ["myserver"]\n')
            self.assertEqual(cleanup._skip_setting(), ("myserver",))
        w = self.wt("blocked")
        with mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD, f"{cleanup.UNREAD}:myjob (pid 42)"]):
            why = {k["path"]: k["why"] for k in cleanup.survey(self.db, self.old)["kept"]}[w["path"]]
        self.assertIn("process myjob (pid 42) hides its current folder", why)
        self.assertIn("[worktrees] skip_processes in config.toml", why)

    def test_z_macos_a_process_lsof_does_not_show_is_unknown(self):
        from unittest import mock
        from nightdesk import procs
        lsof = subprocess.CompletedProcess([], 0, stdout="p10\nn/srv/a\np11\nn/srv/b\n", stderr="")
        def run(argv, *a, **kw):
            if argv[0] == "lsof":
                return lsof
            return subprocess.CompletedProcess([], 0, stdout=ps_out, stderr="")
        for ps_out, want in (("10 /bin/zsh\n11 /usr/bin/python3\n", ["/srv/a", "/srv/b"]),
                             ("10 /bin/zsh\n11 x\n12 /usr/local/bin/job\n", "job (pid 12)"),
                             ("10 /bin/zsh\n12 /usr/bin/ssh-agent\n", ["/srv/a", "/srv/b"])):
            with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", run), \
                    mock.patch.object(procs, "proc_start", return_value=1), \
                    mock.patch.object(cleanup, "_cwd_of", return_value=cleanup.UNREAD), \
                    mock.patch.object(cleanup, "HIDDEN_DAEMONS", {"ssh-agent"}), \
                    mock.patch.object(cleanup.os.path, "realpath", lambda p: p):
                out = cleanup._own_cwds()
            if isinstance(want, list):
                self.assertEqual(sorted(out), want, ps_out)
            else:
                self.assertEqual(out[0], cleanup.UNREAD)
                self.assertIn(want, out[1])

    def test_aa_the_skip_list_applies_under_a_session_too(self):
        from nightdesk import procs
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-skip", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-skip'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        if not os.path.isdir(f"/proc/{os.getpid()}"):
            self.skipTest("no /proc here")
        root, child = os.getpid(), 999999
        with mock.patch.object(cleanup, "_children", lambda p: [child] if p == root else []), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: "/srv/agent" if p == root else cleanup.UNREAD), \
                mock.patch.object(cleanup, "_comm_of", return_value="myserver"), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()):
            out = cleanup._proc_cwds(self.db)
            self.assertEqual(out, [cleanup.UNREAD, f"{cleanup.UNREAD}:myserver (pid {child})"])
            with mock.patch.object(cleanup, "_skip_setting", return_value=("myserver",)):
                self.assertEqual(cleanup._proc_cwds(self.db), [os.path.realpath("/srv/agent")])

    def test_aa_a_blocked_survey_says_so_on_the_board_and_claims_the_week(self):
        self.wt("merged")
        from unittest import mock
        with mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD, f"{cleanup.UNREAD}:myjob (pid 7)"]):
            for _ in range(cleanup.FAIL_TRIES - 1):
                self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=2)))
            cleanup.post(self.db, sunday(13, weeks=2))
        notes = self.db.query("SELECT summary, detail FROM items WHERE kind='note'")
        self.assertEqual(len(notes), 1)
        self.assertIn("a running process hides its current folder", notes[0]["summary"])
        self.assertIn("The process: myjob (pid 7).", notes[0]["detail"])
        self.assertIn("[worktrees] skip_processes", notes[0]["detail"])
        self.assertFalse(self.db.query("SELECT 1 FROM items WHERE kind='decision'"))
        self.assertTrue(self.db.query("SELECT 1 FROM kv WHERE key='weekly_worktrees'"))

    def test_aa_a_repository_git_cannot_list_is_named_in_its_own_workspace(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
            conn.execute("UPDATE projects SET workspace_id=?", (a,))
        self.wt("merged")
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", return_value=None):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))
        r = self.db.query("SELECT summary, detail, workspace_id FROM items WHERE kind='note'")
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["workspace_id"], a)
        self.assertIn("1 repository", r[0]["summary"])
        self.assertIn(str(self.repo.resolve()), r[0]["detail"])

    def test_ab_no_unread_note_without_worktrees_and_never_twice(self):
        from unittest import mock
        with mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD]):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))          # no Nightdesk worktrees at all
        self.assertFalse(self.db.query("SELECT 1 FROM items WHERE kind='note'"))
        self.wt("merged")
        with mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD]):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=3))
            cleanup._blocked_notes(self.db, cleanup.survey(self.db, sunday(13, weeks=3)), {}, sunday(13, weeks=3))
        self.assertEqual(len(self.db.query("SELECT 1 FROM items WHERE kind='note'")), 1)

    def test_ab_a_refused_note_stops_nothing_and_is_tried_only_note_tries_times(self):
        self.wt("merged")
        from unittest import mock
        real = cleanup.board.add
        tried = []
        def add(db, kind, *a, **kw):
            if kind == "note":
                tried.append(1)
                raise Refused("too long")
            return real(db, kind, *a, **kw)
        with mock.patch.object(cleanup.board, "add", add), \
                mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD]):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))               # no exception
            for _ in range(cleanup.NOTE_TRIES + 2):
                cleanup.post(self.db, sunday(13, weeks=2))
        self.assertTrue(self.db.query("SELECT 1 FROM kv WHERE key='weekly_worktrees'"))
        self.assertEqual(len(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'worktree_note_%'")), 1)
        self.assertEqual(len(tried), cleanup.NOTE_TRIES)                 # then given up, never forever
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'worktree_retry_note_%'"))

    def test_ak_a_note_refused_once_is_written_on_the_next_tick(self):
        self.wt("merged")
        from unittest import mock
        real = cleanup.board.add
        refuse = [True]
        def add(db, kind, *a, **kw):
            if kind == "note" and refuse[0]:
                refuse[0] = False
                raise Refused("database is locked")
            return real(db, kind, *a, **kw)
        with mock.patch.object(cleanup.board, "add", add), \
                mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD]):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))
            self.assertFalse(self.db.query("SELECT 1 FROM items WHERE kind='note'"))
            cleanup.post(self.db, sunday(13, weeks=2))
        self.assertEqual(len(self.db.query("SELECT 1 FROM items WHERE kind='note'")), 1)
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'worktree_retry_note_%'"))

    def test_ak_a_worktree_the_owner_said_no_to_is_not_offered_again_until_used(self):
        w = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(item)
        with self.db as conn:
            conn.execute("UPDATE items SET state='answered', answer='no' WHERE id=?", (item,))
        self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=3)))
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, sunday(13, weeks=3))["kept"]}
        self.assertIn(f"you said no to removing it (item {item})", kept[w["path"]])
        from unittest import mock
        last = json.loads(self.db.query("SELECT value FROM kv WHERE key=?", (f"worktree_survey_{item}",))[0]["value"])[0]["last"]
        with mock.patch.object(cleanup, "last_use", return_value=(last or 0) + 60):   # used since: asked again
            self.assertIn(w["path"], [x["path"] for x in cleanup.survey(self.db, sunday(13, weeks=5))["remove"]])

    def test_al_a_no_stays_a_no_when_its_line_is_closed(self):
        w = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        with self.db as conn:
            conn.execute("UPDATE items SET state='done', answer='no' WHERE id=?", (item,))   # as nd board done N leaves it
        kept = {k["path"]: k["why"] for k in cleanup.survey(self.db, sunday(13, weeks=3))["kept"]}
        self.assertIn("you said no", kept[w["path"]])

    def test_al_a_retried_note_already_on_the_board_is_not_written_twice(self):
        from nightdesk import ledger as L
        kept_at = L.now_iso()
        cleanup.board.add(self.db, "note", "The Sunday worktree survey offered nothing this week.", by="board", detail="d")
        with self.db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", ("worktree_retry_note_2027-W01_unread", json.dumps(
                {"ws": None, "summary": "The Sunday worktree survey offered nothing this week.", "detail": "d",
                 "tries": 1, "kept_at": kept_at})))
        cleanup._retry_notes(self.db)
        self.assertEqual(len(self.db.query("SELECT 1 FROM items WHERE kind='note'")), 1)
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'worktree_retry_note_%'"))

    def test_al_two_workspaces_with_the_same_note_each_get_theirs(self):
        from nightdesk import ledger as L
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (L.now_iso(),)).lastrowid
            b = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Beta', ?)", (L.now_iso(),)).lastrowid
        kept_at = L.now_iso()
        summary = "The Sunday worktree survey could not list the worktrees of 1 repository."
        cleanup.board.add(self.db, "note", summary, by="board", workspace_id=a, detail="/srv/alpha/repo")
        with self.db as conn:
            for ws, d in ((a, "/srv/alpha/repo"), (b, "/srv/beta/repo")):
                conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (f"worktree_retry_note_2027-W01_failed-{ws}",
                             json.dumps({"ws": ws, "summary": summary, "detail": d, "tries": 1, "kept_at": kept_at})))
        cleanup._retry_notes(self.db)
        notes = self.db.query("SELECT workspace_id FROM items WHERE kind='note' ORDER BY workspace_id")
        self.assertEqual([n["workspace_id"] for n in notes], [a, b])        # Alpha's was already there; Beta's written
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'worktree_retry_note_%'"))

    def test_al_a_note_refused_as_key_shaped_is_never_kept(self):
        self.wt("merged")
        from unittest import mock
        real = cleanup.board.add
        def add(db, kind, *a, **kw):
            if kind == "note":
                raise Refused("looks like a key")
            return real(db, kind, *a, **kw)
        with mock.patch.object(cleanup.board, "add", add), mock.patch.object(cleanup.leaks, "find", return_value=["a key"]), \
                mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD]):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'worktree_retry_note_%'"))

    def test_ak_a_pending_line_claims_the_week_so_a_no_on_sunday_is_not_asked_again(self):
        self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNone(cleanup.post(self.db, sunday(13, weeks=3)))      # last week's line still open
        self.assertEqual(self.db.query("SELECT value FROM kv WHERE key='weekly_worktrees'")[0]["value"],
                         datetime.fromtimestamp(sunday(13, weeks=3)).strftime("%G-W%V"))
        with self.db as conn:
            conn.execute("UPDATE items SET state='answered', answer='no' WHERE id=?", (item,))
        self.assertIsNone(cleanup.post(self.db, sunday(15, weeks=3)))      # the same Sunday afternoon: not asked again
        self.assertEqual(len(self.db.query("SELECT 1 FROM items WHERE kind='decision'")), 1)

    def test_ab_the_advice_fits_the_process(self):
        self.assertIn("end or restart that session", cleanup._unread_fix("claude (pid 5, a session's own agent)"))
        self.assertIn("skip_processes", cleanup._unread_fix("myjob (pid 6)"))
        self.assertNotIn("skip_processes", cleanup._unread_fix(None))
        self.assertNotIn("nd worktrees", cleanup._unread_fix(None))

    def test_ab_the_agent_itself_is_never_skipped(self):
        from nightdesk import procs
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-root", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-root'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        if not os.path.isdir(f"/proc/{os.getpid()}"):
            self.skipTest("no /proc here")
        with mock.patch.object(cleanup, "_children", return_value=[]), \
                mock.patch.object(cleanup, "_cwd_of", return_value=cleanup.UNREAD), \
                mock.patch.object(cleanup, "_comm_of", return_value="node"), \
                mock.patch.object(cleanup, "_skip_setting", return_value=("node",)):
            self.assertEqual(cleanup._proc_cwds(self.db)[0], cleanup.UNREAD)

    def test_ac_every_hidden_process_of_ours_is_named_not_only_the_first(self):
        from unittest import mock
        if not os.path.isdir("/proc"):
            self.skipTest("no /proc here")
        import builtins, io
        real_open, real_listdir = builtins.open, os.listdir
        comms = {"1001": "jobone", "1002": "jobtwo", "1003": "ssh-agent"}
        def listdir(d, *a, **kw):
            return list(comms) if d == "/proc" else real_listdir(d, *a, **kw)
        def fake_open(f, *a, **kw):
            for n, c in comms.items():
                if str(f) == f"/proc/{n}/comm":
                    return io.StringIO(c + "\n")
            return real_open(f, *a, **kw)
        def readlink(p, *a, **kw):
            raise PermissionError(p)
        st = os.stat(f"/proc/{os.getpid()}")
        with mock.patch.object(cleanup.os, "listdir", listdir), mock.patch("builtins.open", fake_open), \
                mock.patch.object(cleanup.os, "readlink", readlink), mock.patch.object(cleanup.os, "stat", return_value=st), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", {"ssh-agent"}):
            out = cleanup._own_cwds()
        self.assertEqual(out, [cleanup.UNREAD, f"{cleanup.UNREAD}:jobone (pid 1001)", f"{cleanup.UNREAD}:jobtwo (pid 1002)"])

    def test_ac_under_a_session_the_agent_and_its_children_are_all_named(self):
        from nightdesk import procs
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-many", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-many'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        if not os.path.isdir(f"/proc/{os.getpid()}"):
            self.skipTest("no /proc here")
        root = os.getpid()
        with mock.patch.object(cleanup, "_children", lambda p: [999998, 999999] if p == root else []), \
                mock.patch.object(cleanup, "_cwd_of", return_value=cleanup.UNREAD), \
                mock.patch.object(cleanup, "_comm_of", lambda p: {999998: "alpha", 999999: "beta"}.get(p, "claude")), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()):
            out = cleanup._proc_cwds(self.db)
        self.assertEqual(out[0], cleanup.UNREAD)
        self.assertEqual(sorted(out[1:]), sorted([f"{cleanup.UNREAD}:claude (pid {root}, a session's own agent)",
                                                  f"{cleanup.UNREAD}:alpha (pid 999998)",
                                                  f"{cleanup.UNREAD}:beta (pid 999999)"]))

    def test_ac_a_process_named_twice_is_listed_once_as_a_sessions_agent(self):
        U = cleanup.UNREAD
        live = [U, f"{U}:claude (pid 5)", f"{U}:myjob (pid 6)", U, f"{U}:claude (pid 5, a session's own agent)"]
        self.assertEqual(cleanup._blockers(live), ["claude (pid 5, a session's own agent)", "myjob (pid 6)"])
        self.assertEqual(cleanup._blockers(["/srv/a"]), [])

    def test_ac_the_advice_names_every_process_to_add(self):
        fix = cleanup._unread_fix(["zjob (pid 1)", "ajob (pid 2)", "zjob (pid 3)", "claude (pid 4, a session's own agent)"])
        self.assertIn("end or restart that session", fix)
        self.assertIn('add their names ("ajob", "zjob") to [worktrees] skip_processes', fix)
        self.assertIn('add its name ("myjob")', cleanup._unread_fix(["myjob (pid 6)"]))
        self.assertIn("those sessions", cleanup._unread_fix(["a (pid 1, a session's own agent)",
                                                              "b (pid 2, a session's own agent)"]))
        self.assertNotIn("skip_processes", cleanup._unread_fix([]))
        self.assertIn(", ".join(["x (pid 0)"] * 10) + " and 2 more", cleanup._listed(["x (pid 0)"] * 12))

    def test_ac_a_blocked_survey_names_every_process_on_the_board(self):
        self.wt("merged")
        from unittest import mock
        U = cleanup.UNREAD
        with mock.patch.object(cleanup, "_own_cwds", return_value=[U, f"{U}:jobone (pid 7)", f"{U}:jobtwo (pid 8)"]):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))
            kept = cleanup.survey(self.db, self.old)["kept"]
        notes = self.db.query("SELECT summary, detail FROM items WHERE kind='note'")
        self.assertEqual(len(notes), 1)
        self.assertIn("2 running processes hide their current folders", notes[0]["summary"])
        self.assertIn("The processes: jobone (pid 7), jobtwo (pid 8).", notes[0]["detail"])
        self.assertIn('("jobone", "jobtwo")', notes[0]["detail"])
        self.assertIn("processes jobone (pid 7), jobtwo (pid 8) hide their current folders", kept[0]["why"])

    def test_ad_many_of_one_program_never_hide_another(self):
        self.wt("merged")
        from unittest import mock
        U = cleanup.UNREAD
        live = [U] + [f"{U}:busy (pid {n})" for n in range(100, 125)] + [f"{U}:other (pid 999)"]
        with mock.patch.object(cleanup, "_own_cwds", return_value=live):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))
        n = self.db.query("SELECT summary, detail FROM items WHERE kind='note'")[0]
        self.assertIn("26 running processes", n["summary"])
        self.assertIn('("busy", "other")', n["detail"])
        self.assertIn("and 6 more", n["detail"])

    def test_ad_reading_session_folders_stops_when_out_of_time(self):
        from nightdesk import procs
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-slow", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-slow'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        calls, root = [], os.getpid()
        with mock.patch.object(cleanup, "SCAN_BUDGET", -1), mock.patch.object(cleanup, "_children", return_value=[]), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: calls.append(p) or "/srv/x"):
            self.assertEqual(cleanup._proc_cwds(self.db), [os.path.realpath("/srv/x")])   # healthy: never cut short
        self.assertEqual(calls, [root])
        calls.clear()
        with mock.patch.object(cleanup, "SCAN_BUDGET", -1), \
                mock.patch.object(cleanup, "_children", lambda p: [999990, 999991] if p == root else []), \
                mock.patch.object(cleanup, "_comm_of", return_value="myjob"), \
                mock.patch.object(cleanup, "_skip_setting", return_value=()), mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: calls.append(p) or cleanup.UNREAD):
            out = cleanup._proc_cwds(self.db)
        self.assertEqual(len(calls), 1)            # the first unknown starts the limit; nothing more is read
        self.assertEqual(out[-1], cleanup.UNNAMED + "time ran out reading sessions' folders")

    def test_ad_a_name_cut_mid_character_is_still_named(self):
        from unittest import mock
        if not os.path.isdir("/proc"):
            self.skipTest("no /proc here")
        import builtins
        real_open, me = builtins.open, str(os.getpid())
        bad = str(self.tmp / "comm-bad")
        with real_open(bad, "wb") as f:
            f.write(b"caf\xc3\n")
        def fake_open(f, *a, **kw):
            return real_open(bad, *a, **kw) if str(f) == f"/proc/{me}/comm" else real_open(f, *a, **kw)
        def readlink(p, *a, **kw):
            raise PermissionError(p)
        with mock.patch.object(cleanup.os, "listdir", lambda d: [me] if d == "/proc" else os.listdir(d)), \
                mock.patch("builtins.open", fake_open), mock.patch.object(cleanup.os, "readlink", readlink), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), mock.patch.object(cleanup, "_skip_setting", return_value=()):
            out = cleanup._own_cwds()
        self.assertEqual(out, [cleanup.UNREAD, f"{cleanup.UNREAD}:caf\ufffd (pid {me})"])

    def test_ae_named_processes_never_read_as_the_whole_cause(self):
        self.wt("merged")
        from unittest import mock
        U, N = cleanup.UNREAD, cleanup.UNNAMED
        live = [U, f"{U}:myjob (pid 7)", N + "a session's child processes could not be listed"]
        with mock.patch.object(cleanup, "_own_cwds", return_value=live):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))
            why = cleanup.survey(self.db, self.old)["kept"][0]["why"]
        n = self.db.query("SELECT summary, detail FROM items WHERE kind='note'")[0]
        self.assertIn("and others could not be read", n["summary"])
        self.assertIn("Also: a session's child processes could not be listed", n["detail"])
        self.assertIn("process myjob (pid 7) hides its current folder", why)
        self.assertIn("also a session's child processes could not be listed", why)
        only = cleanup._unknown_text([U, N + "lsof could not read most processes' folders"])
        self.assertEqual(only, "lsof could not read most processes' folders")

    def test_ae_a_nameless_process_is_never_advised_and_a_real_name_wins(self):
        self.assertNotIn('"?"', cleanup._unread_fix(["? (pid 3)", "myjob (pid 4)"]))
        self.assertNotIn("skip_processes", cleanup._unread_fix(["? (pid 3)"]))
        U = cleanup.UNREAD
        self.assertEqual(cleanup._blockers([U, f"{U}:? (pid 5, a session's own agent)", f"{U}:claude (pid 5)"]),
                         ["claude (pid 5, a session's own agent)"])
        self.assertEqual(cleanup._blockers([U, f"{U}:claude (pid 5)", f"{U}:? (pid 5)"]), ["claude (pid 5)"])
        from nightdesk import procs
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-nameless", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-nameless'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        if not os.path.isdir(f"/proc/{os.getpid()}"):
            self.skipTest("no /proc here")
        root = os.getpid()
        with mock.patch.object(cleanup, "_children", lambda p: [999997] if p == root else []), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: "/srv/a" if p == root else U), \
                mock.patch.object(cleanup, "_comm_of", return_value=None), mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()):
            self.assertEqual(cleanup._proc_cwds(self.db), [U, cleanup.UNNAMED + "a process whose name could not be read"])

    def test_ae_macos_lsof_giving_up_names_nobody(self):
        from unittest import mock
        from nightdesk import procs
        U, N = cleanup.UNREAD, cleanup.UNNAMED
        ps_out = "10 /bin/zsh\n11 /usr/bin/node\n12 /usr/bin/python3\n"
        for lsof_out, code, want in (("", 1, [U, N + "lsof could not read most processes' folders"]),
                                     ("p10\nn/srv/a\n", 1, [U, N + "lsof could not read most processes' folders"]),
                                     ("p10\nn/srv/a\np11\nn/srv/b\n", 1, [U, f"{U}:python3 (pid 12)"])):
            def run(argv, *a, **kw):
                if argv[0] == "lsof":
                    return subprocess.CompletedProcess([], code, stdout=lsof_out, stderr="")
                return subprocess.CompletedProcess([], 0, stdout=ps_out, stderr="")
            with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", run), \
                    mock.patch.object(procs, "proc_start", return_value=1), \
                    mock.patch.object(cleanup, "_cwd_of", return_value=cleanup.UNREAD), \
                    mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), mock.patch.object(cleanup, "_skip_setting", return_value=()), \
                    mock.patch.object(cleanup.os.path, "realpath", lambda p: p):
                self.assertEqual(cleanup._own_cwds(), want, lsof_out)

    def test_ae_prune_stops_rescanning_once_blocked(self):
        from unittest import mock
        a, b, c = self.wt("merged"), self.wt("merged-too"), self.wt("merged-three")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(item)
        press_yes(self.db, item)
        scans = []
        U = cleanup.UNREAD
        def own():
            scans.append(1)
            return [U, f"{U}:myjob (pid 7)"]
        with mock.patch.object(cleanup, "_own_cwds", own):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(len(scans), 2)                  # one rescan, then the block is taken as lasting
        self.assertEqual(len(said), 3)
        self.assertTrue(all("process myjob (pid 7) hides its current folder" in x for x in said), said)
        self.assertTrue(os.path.isdir(a["path"]) and os.path.isdir(b["path"]) and os.path.isdir(c["path"]))

    def test_af_macos_each_process_lsof_missed_is_read_again_before_it_is_named(self):
        from unittest import mock
        from nightdesk import procs
        U = cleanup.UNREAD
        ps_out = "10 /bin/zsh\n11 /usr/bin/node\n12 /usr/bin/python3\n13 /usr/bin/gone\n"
        lsof = subprocess.CompletedProcess([], 1, stdout="p10\nn/srv/a\np20\nn/srv/c\np21\nn/srv/c\np22\nn/srv/c\n", stderr="")
        again = {11: "/srv/b", 12: U, 13: None}
        def run(argv, *a, **kw):
            return lsof if argv[0] == "lsof" else subprocess.CompletedProcess([], 0, stdout=ps_out, stderr="")
        with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", run), \
                mock.patch.object(procs, "proc_start", return_value=1), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: again[p]), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), mock.patch.object(cleanup, "_skip_setting", return_value=()), \
                mock.patch.object(cleanup.os.path, "realpath", lambda p: p):
            self.assertEqual(cleanup._own_cwds(), [U, f"{U}:python3 (pid 12)"])
            again[12] = "/srv/d"
            self.assertEqual(sorted(set(cleanup._own_cwds())), ["/srv/a", "/srv/b", "/srv/c", "/srv/d"])

    def test_af_an_open_runs_process_is_always_named_as_a_sessions_agent(self):
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-unproven", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-unproven'").fetchone()[0]
            from nightdesk import procs
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, 4242, 1, procs.boot_id()))        # pid 4242's start unreadable: still marked
        U = cleanup.UNREAD
        with mock.patch.object(cleanup, "_proc_cwds", return_value=[]), mock.patch.object(procs, "proc_start", return_value=None), \
                mock.patch.object(cleanup, "_own_cwds", return_value=[U, f"{U}:claude (pid 4242)", f"{U}:myjob (pid 7)"]):
            live = cleanup._live(self.db)
        who = cleanup._blockers(live)
        self.assertIn("claude (pid 4242, a session's own agent)", who)
        self.assertIn("myjob (pid 7)", who)
        fix = cleanup._unread_fix(who)
        self.assertNotIn('"claude"', fix)
        self.assertIn('"myjob"', fix)
        self.assertIn("end or restart that session", fix)

    def test_ag_a_child_lsof_could_not_read_is_never_named(self):
        from nightdesk import procs
        from unittest import mock
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-lsof", status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='s-lsof'").fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        if not os.path.isdir(f"/proc/{os.getpid()}"):
            self.skipTest("no /proc here")
        root = os.getpid()
        with mock.patch.object(cleanup, "_children", lambda p: [999996] if p == root else []), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: "/srv/a" if p == root else cleanup.LSOF_FAILED), \
                mock.patch.object(cleanup, "_comm_of", return_value="node"), mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()):
            out = cleanup._proc_cwds(self.db)
        self.assertEqual(out, [cleanup.UNREAD, cleanup.UNNAMED + "lsof could not read the folder of node (pid 999996)"])
        self.assertEqual(cleanup._blockers(out), [])          # information only: never advised as a setting
        self.assertNotIn("skip_processes", cleanup._unknown_text(out))

    def test_ag_macos_an_lsof_error_in_the_name_field_is_never_a_folder(self):
        from unittest import mock
        from nightdesk import procs
        U = cleanup.UNREAD
        lsof = subprocess.CompletedProcess([], 0, stdout="p10\nn/srv/a\np11\nncwd|rtd info error: Operation not permitted\n"
                                                         "p20\nn/srv/c\n", stderr="")
        ps_out = "10 /bin/zsh\n11 /usr/local/bin/myjob\n20 /bin/zsh\n"
        def run(argv, *a, **kw):
            return lsof if argv[0] == "lsof" else subprocess.CompletedProcess([], 0, stdout=ps_out, stderr="")
        reread = []
        with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", run), \
                mock.patch.object(procs, "proc_start", return_value=1), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: reread.append(p) or U), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), mock.patch.object(cleanup, "_skip_setting", return_value=()), \
                mock.patch.object(cleanup.os.path, "realpath", lambda p: p):
            out = cleanup._own_cwds()
        self.assertEqual(reread, [11])
        self.assertEqual(out, [U, f"{U}:myjob (pid 11)"])

    def _one_session_run(self, name):
        from nightdesk import procs
        with self.db as conn:
            ledger.ensure_session(conn, "claude", name, status_if_new="live", cwd=str(self.repo))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id=?", (name,)).fetchone()[0]
            conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                         (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        if not os.path.isdir(f"/proc/{os.getpid()}"):
            self.skipTest("no /proc here")
        return os.getpid()

    def test_ah_a_skipped_child_that_lsof_fails_on_blocks_nothing(self):
        from unittest import mock
        root = self._one_session_run("s-skipfail")
        for comm, skip in (("ssh-agent", ("ssh-agent",)), ("mydaemon", ("mydaemon",))):
            with mock.patch.object(cleanup, "_children", lambda p: [999995] if p == root else []), \
                    mock.patch.object(cleanup, "_cwd_of", lambda p: "/srv/a" if p == root else cleanup.LSOF_FAILED), \
                    mock.patch.object(cleanup, "_comm_of", return_value=comm), \
                    mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), \
                    mock.patch.object(cleanup, "_skip_setting", return_value=skip):
                self.assertEqual(cleanup._proc_cwds(self.db), [os.path.realpath("/srv/a")], comm)
        with mock.patch.object(cleanup, "_children", return_value=[]), \
                mock.patch.object(cleanup, "_cwd_of", return_value=cleanup.LSOF_FAILED), \
                mock.patch.object(cleanup, "_comm_of", return_value="claude"), \
                mock.patch.object(cleanup, "_skip_setting", return_value=("claude",)):
            self.assertEqual(cleanup._proc_cwds(self.db)[0], cleanup.UNREAD)       # never the agent itself

    def test_ai_skipped_children_lsof_hangs_on_start_the_time_limit(self):
        from unittest import mock
        root = self._one_session_run("s-hung")
        read = []
        with mock.patch.object(cleanup, "_children", lambda p: list(range(999900, 999940)) if p == root else []), \
                mock.patch.object(cleanup, "_cwd_of", lambda p: read.append(p) or ("/srv/a" if p == root else cleanup.LSOF_FAILED)), \
                mock.patch.object(cleanup, "_comm_of", return_value="ssh-agent"), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", {"ssh-agent"}), mock.patch.object(cleanup, "SCAN_BUDGET", -1):
            out = cleanup._proc_cwds(self.db)
        self.assertEqual(len(read), 2)                   # past the limit after the first failure's time
        self.assertEqual(out[-1], cleanup.UNNAMED + "time ran out: lsof kept failing on skipped processes")

    def test_ah_the_descendant_walk_stops_when_out_of_time(self):
        from unittest import mock
        from nightdesk import procs
        if not os.path.isdir(f"/proc/{os.getpid()}"):
            self.skipTest("no /proc here")
        with self.db as conn:                # first, a run that cannot be proven: the scan is unknown from then on
            for name in ("s-unproven", "s-walk"):
                ledger.ensure_session(conn, "claude", name, status_if_new="live", cwd=str(self.repo))
                sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id=?", (name,)).fetchone()[0]
                conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)",
                             (sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id()))
        walked = []
        def children(p):
            walked.append(p)
            return [p + 1] if p < os.getpid() + 50 else []
        with mock.patch.object(cleanup, "_children", children), mock.patch.object(cleanup, "_cwd_of", return_value="/srv/a"), \
                mock.patch.object(procs, "alive", side_effect=[None, True, None, True]):
            with mock.patch.object(cleanup, "SCAN_BUDGET", 60):
                self.assertEqual(cleanup._proc_cwds(self.db)[-1], cleanup.UNNAMED + "a session's process could not be proven")
            self.assertEqual(len(walked), 51)            # in time: walked in full
            walked.clear()
            with mock.patch.object(cleanup, "SCAN_BUDGET", -1):
                out = cleanup._proc_cwds(self.db)
        self.assertEqual(walked, [])                     # out of time before the walk began
        self.assertEqual(out[-1], cleanup.UNNAMED + "time ran out reading sessions' folders")

    def test_ah_macos_the_reread_stops_when_out_of_time_and_names_lsof_failures(self):
        from unittest import mock
        from nightdesk import procs
        U, N = cleanup.UNREAD, cleanup.UNNAMED
        lsof = subprocess.CompletedProcess([], 0, stdout="".join(f"p{n}\nn/srv/x\n" for n in range(100, 110)), stderr="")
        ps_out = "".join(f"{n} /bin/zsh\n" for n in range(100, 110)) + "11 /usr/local/bin/alpha\n12 /usr/local/bin/beta\n"
        def run(argv, *a, **kw):
            return lsof if argv[0] == "lsof" else subprocess.CompletedProcess([], 0, stdout=ps_out, stderr="")
        reread = []
        common = dict()
        with mock.patch.object(procs, "MACOS", True), mock.patch.object(cleanup.subprocess, "run", run), \
                mock.patch.object(procs, "proc_start", return_value=1), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), mock.patch.object(cleanup, "_skip_setting", return_value=()), \
                mock.patch.object(cleanup.os.path, "realpath", lambda p: p):
            with mock.patch.object(cleanup, "_cwd_of", lambda p: reread.append(p) or cleanup.LSOF_FAILED):
                out = cleanup._own_cwds()
            self.assertEqual(out, [U, N + "lsof could not read the folder of alpha (pid 11)",
                                   N + "lsof could not read the folder of beta (pid 12)"])
            self.assertEqual(reread, [11, 12])
            reread.clear()
            with mock.patch.object(cleanup, "SCAN_BUDGET", -1), \
                    mock.patch.object(cleanup, "_cwd_of", lambda p: reread.append(p) or U):
                out = cleanup._own_cwds()
            self.assertEqual(reread, [11])               # the first unknown starts the limit; nothing more is read
            self.assertEqual(out, [U, f"{U}:alpha (pid 11)", N + "time ran out reading processes' folders"])
            reread.clear()
            with mock.patch.object(cleanup, "SCAN_BUDGET", -1), \
                    mock.patch.object(cleanup, "_cwd_of", lambda p: reread.append(p) or "/srv/y"):
                out = cleanup._own_cwds()
            self.assertEqual(reread, [11, 12])           # healthy: never cut short
            self.assertNotIn(U, out)

    def test_ah_a_long_list_of_reasons_is_shortened(self):
        U, N = cleanup.UNREAD, cleanup.UNNAMED
        live = [U] + [N + f"lsof could not read the folder of job{n} (pid {n})" for n in range(30)]
        self.assertIn("and 20 more", cleanup._unknown_text(live))

    def test_aj_one_stray_lsof_failure_on_a_skipped_child_never_cuts_a_readable_scan(self):
        from unittest import mock
        root = self._one_session_run("s-stray")
        kids = list(range(999800, 999810))
        def cwd(p):
            return cleanup.LSOF_FAILED if p == kids[-1] else "/srv/ok"
        clock = iter(range(0, 10000, 30))                # each reading 30 s later: a slow but readable scan
        with mock.patch.object(cleanup, "_children", lambda p: kids if p == root else []), \
                mock.patch.object(cleanup, "_cwd_of", cwd), mock.patch.object(cleanup, "_comm_of", return_value="ssh-agent"), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", {"ssh-agent"}), \
                mock.patch.object(cleanup.time, "monotonic", lambda: next(clock)):
            out = cleanup._proc_cwds(self.db)
        self.assertNotIn(cleanup.UNREAD, out)
        self.assertIn(os.path.realpath("/srv/ok"), out)

    def test_aj_a_pid_from_another_boot_or_reused_is_not_a_sessions_agent(self):
        from unittest import mock
        from nightdesk import procs
        U = cleanup.UNREAD
        for pid, start, boot in ((4301, 1, "another-boot"), (os.getpid(), 1, procs.boot_id())):
            with self.db as conn:
                conn.execute("DELETE FROM runs")
                ledger.ensure_session(conn, "claude", f"s-{pid}", status_if_new="live", cwd=str(self.repo))
                sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id=?", (f"s-{pid}",)).fetchone()[0]
                conn.execute("INSERT INTO runs(session_id, pid, proc_start, boot_id) VALUES (?,?,?,?)", (sid, pid, start, boot))
            if boot != "another-boot" and procs.proc_start(pid) in (None, 1):
                continue                                 # cannot show a reused pid here
            with mock.patch.object(cleanup, "_proc_cwds", return_value=[]), \
                    mock.patch.object(cleanup, "_own_cwds", return_value=[U, f"{U}:myjob (pid {pid})"]):
                self.assertEqual(cleanup._blockers(cleanup._live(self.db)), [f"myjob (pid {pid})"], (pid, boot))

    def test_aj_a_blank_process_name_is_never_named(self):
        from unittest import mock
        if not os.path.isdir("/proc"):
            self.skipTest("no /proc here")
        import builtins, io
        real_open, me = builtins.open, str(os.getpid())
        def fake_open(f, *a, **kw):
            return io.StringIO("   \n") if str(f) == f"/proc/{me}/comm" else real_open(f, *a, **kw)
        def readlink(p, *a, **kw):
            raise PermissionError(p)
        real_listdir = os.listdir
        with mock.patch.object(cleanup.os, "listdir", lambda d: [me] if d == "/proc" else real_listdir(d)), \
                mock.patch("builtins.open", fake_open), mock.patch.object(cleanup.os, "readlink", readlink), \
                mock.patch.object(cleanup, "HIDDEN_DAEMONS", set()), mock.patch.object(cleanup, "_skip_setting", return_value=()):
            out = cleanup._own_cwds()
        self.assertEqual(out, [cleanup.UNREAD, cleanup.UNNAMED + "a process whose name could not be read"])
        U = cleanup.UNREAD
        self.assertEqual(cleanup._blockers([U, f"{U}:claude (pid 5)", f"{U}: (pid 5)"]), ["claude (pid 5)"])
        self.assertNotIn('""', cleanup._unread_fix([" (pid 5)", "myjob (pid 6)"]))

    def test_aj_prune_gives_a_passing_failure_one_more_look(self):
        from unittest import mock
        a, b = self.wt("merged"), self.wt("merged-too")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        U = cleanup.UNREAD
        answers = iter([[U, f"{U}:myjob (pid 7)"]])
        with mock.patch.object(cleanup, "_own_cwds", lambda: next(answers, [])):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(len(said), 2)                   # the same worktree got its second look: both archived
        self.assertTrue(all(x.startswith("Archived") for x in said), said)
        self.assertFalse(os.path.exists(a["path"]) or os.path.exists(b["path"]))

    def _archived_one(self, name="merged"):
        w = self.wt(name)
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertTrue(said[0].startswith("Archived"), said)
        return w, self.dest_of(w["path"])

    def test_am_the_sweep_keeps_anything_made_or_used_in_the_archive(self):
        w, dest = self._archived_one()
        open(os.path.join(dest, "notes.txt"), "w").write("found later\n")         # new work in the archive
        said = self.sweep()
        self.assertEqual(said, [f"Kept {dest}: has uncommitted or untracked work."])
        self.assertTrue(os.path.isdir(dest))
        self.assertTrue(cleanup.archived(self.db))                              # still recorded: next Sunday again
        os.remove(os.path.join(dest, "notes.txt"))
        from unittest import mock
        with mock.patch.object(cleanup, "_last_session", return_value=self.old + 3 * 86400):   # a session there since
            self.assertEqual(self.sweep(weeks=8), [f"Kept {dest}: used since it was archived."])
        self.assertTrue(os.path.isdir(dest))

    def test_am_the_sweep_keeps_one_a_session_works_in_or_that_cannot_be_read(self):
        from unittest import mock
        w, dest = self._archived_one()
        with mock.patch.object(cleanup, "_own_cwds", return_value=[os.path.join(dest, "sub")]):
            self.assertEqual(self.sweep(), [f"Kept {dest}: a session is running in it."])
        with mock.patch.object(cleanup, "_own_cwds", return_value=[cleanup.UNREAD, f"{cleanup.UNREAD}:myjob (pid 7)"]):
            said = self.sweep(weeks=8)
        self.assertIn("myjob (pid 7)", said[0])
        self.assertTrue(said[0].startswith(f"Kept {dest}: "))
        self.assertTrue(os.path.isdir(dest))

    def test_am_the_sweep_never_deletes_a_folder_that_is_no_longer_a_worktree(self):
        a, b = self.wt("merged"), self.wt("merged-two")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        cleanup.prune(self.db, self.data, item, "owner", self.old)
        da, db_ = self.dest_of(a["path"]), self.dest_of(b["path"])
        git(self.repo, "worktree", "remove", da)                                # gone by hand: its record goes too
        import shutil
        shutil.rmtree(git(db_, "rev-parse", "--absolute-git-dir").strip())    # git no longer lists it; files stay
        git(self.repo, "worktree", "prune")
        said = self.sweep()
        self.assertIn(f"Gone already: {da}.", said)
        self.assertIn(f"Kept {db_}: it is no longer a worktree of its repository, so it is left as it is.", said)
        self.assertTrue(os.path.isdir(db_))
        self.assertEqual([d for d, v in cleanup.archived(self.db)], [db_])

    def test_am_the_sweep_runs_once_a_week_and_a_bad_record_is_never_deleted(self):
        w, dest = self._archived_one()
        with self.db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES (?, 'not json')", (cleanup.ARCHIVED + "/srv/odd",))
        self.assertEqual(len(self.sweep()), 1)                                  # the unreadable record is skipped
        self.assertEqual(self.sweep(), [])                                      # the same Sunday: once
        self.assertIn("/srv/odd", [d for d, v in cleanup.archived(self.db)])

    def test_am_the_archive_sits_beside_the_repository_and_never_overwrites(self):
        elsewhere = self.tmp / "other-disk"
        elsewhere.mkdir()
        base = os.path.join(os.path.realpath(elsewhere), cleanup.ARCHIVE_DIR)   # beside the worktree, not the repo
        os.makedirs(os.path.join(base, "orchard.x"))
        self.assertEqual(cleanup._archive_path(str(self.repo), str(elsewhere / "orchard.x")),
                         os.path.join(base, "orchard.x-2"))

    def test_ao_a_huge_report_is_shortened_never_refused(self):
        lines = [f"Deleted /srv/archive/{'w' * 80}-{n} and branch agent/claude/x-{n}." for n in range(400)]
        out = cleanup._capped("\n".join(lines))
        self.assertLessEqual(len(out), cleanup.board.MAX_TEXT)
        self.assertRegex(out, r"\.\.\. and \d+ more lines \(nd worktrees and the actions log have them all\)\.$")
        self.assertEqual(cleanup._capped("short"), "short")

    def test_an_a_refused_move_leaves_no_record_and_the_record_comes_before_the_move(self):
        w = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        real, seen = cleanup.subprocess.run, []
        def run(argv, *a, **kw):
            if "move" in argv:
                seen.append(len(cleanup.archived(self.db)))   # the record is there before git moves anything
                return subprocess.CompletedProcess(argv, 128, stdout="", stderr="fatal: refused\n")
            return real(argv, *a, **kw)
        from unittest import mock
        with mock.patch.object(cleanup.subprocess, "run", run):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(seen, [1])
        self.assertIn("git would not move it (fatal: refused)", said[0])
        self.assertEqual(cleanup.archived(self.db), [])
        self.assertTrue(os.path.isdir(w["path"]))

    def test_an_the_done_lines_never_fail_on_long_paths_and_a_refused_one_is_kept(self):
        a, b = self.wt("merged-" + "x" * 120), self.wt("merged-" + "y" * 120)
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(sum(x.startswith("Archived") for x in said), 2)
        line = self.db.query("SELECT summary, detail FROM items WHERE kind='task' ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual(line["summary"], "Old worktrees: 2 moved to the archive, 0 kept.")
        self.assertIn(self.dest_of(a["path"]), line["detail"])
        from unittest import mock
        with mock.patch.object(cleanup.board, "add", side_effect=Refused("no")):
            said = self.sweep()
        self.assertEqual(sum(x.startswith("Deleted") for x in said), 2)      # deleted, and the report not lost:
        self.assertEqual(len(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'worktree_retry_note_report-%'")), 1)
        cleanup._retry_notes(self.db)
        self.assertIn("2 deleted after 30 days", self.db.query(
            "SELECT summary FROM items WHERE kind='note' ORDER BY id DESC LIMIT 1")[0]["summary"])

    def test_an_the_sweep_files_its_line_where_the_project_is_now(self):
        w, dest = self._archived_one()
        with self.db as conn:
            p = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Private', ?)", (ledger.now_iso(),)).lastrowid
            conn.execute("UPDATE projects SET workspace_id=?", (p,))           # moved after it was archived
        self.sweep()
        line = self.db.query("SELECT workspace_id, detail FROM items WHERE kind='task' ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual(line["workspace_id"], p)

    def test_an_a_timed_out_delete_says_part_may_be_gone_and_errors_after_it_never_read_as_kept(self):
        w, dest = self._archived_one()
        real = cleanup.subprocess.run
        def stuck(argv, *a, **kw):
            if "remove" in argv:
                raise cleanup.subprocess.TimeoutExpired(argv, 600)
            return real(argv, *a, **kw)
        from unittest import mock
        with mock.patch.object(cleanup.subprocess, "run", stuck):
            said = self.sweep()
        self.assertIn("part of it may already be deleted", said[0])
        self.assertTrue(cleanup.archived(self.db))
        with mock.patch.object(cleanup.control, "log_action", side_effect=OSError("disk full")):
            said = self.sweep(weeks=8)
        self.assertTrue(said[0].startswith(f"Deleted {dest} and branch {w['branch']}"), said)
        self.assertFalse(os.path.exists(dest))

    def test_an_the_last_check_resolves_a_linked_archive_path(self):
        w, dest = self._archived_one()
        link = str(self.tmp / "via-link")
        os.symlink(os.path.dirname(dest), link)
        linked = os.path.join(link, os.path.basename(dest))
        with self.db as conn:                                                   # the record reached through a link
            v = conn.execute("SELECT value FROM kv WHERE key=?", (cleanup.ARCHIVED + dest,)).fetchone()[0]
            conn.execute("DELETE FROM kv WHERE key=?", (cleanup.ARCHIVED + dest,))
            conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (cleanup.ARCHIVED + linked, v))
        from unittest import mock
        calls = []
        def own():
            calls.append(1)                                                     # a session starts there mid-sweep
            return [] if len(calls) == 1 else [os.path.realpath(dest)]
        with mock.patch.object(cleanup, "_own_cwds", own):
            said = self.sweep()
        self.assertEqual(said, [f"Kept {linked}: a session started in it while it was being checked."])
        self.assertTrue(os.path.isdir(dest))

    def test_ao_the_sweep_never_posts_paths_outside_a_private_workspace(self):
        w, dest = self._archived_one()
        with self.db as conn:
            p = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Private', ?)", (ledger.now_iso(),)).lastrowid
            q = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Other', ?)", (ledger.now_iso(),)).lastrowid
            # filed privately on the folder the worktree was made in (as the survey counted it)
            conn.execute("INSERT INTO projects(name, cwd, workspace_id, created_at) VALUES ('made-here', ?, ?, ?)",
                         (w["path"], p, ledger.now_iso()))
        v = dict(cleanup.archived(self.db)[0][1])
        self.assertIs(cleanup._sweep_workspace(self.db, dest, v), cleanup.AMBIGUOUS)   # repo unfiled, its folder private
        with self.db as conn:
            conn.execute("UPDATE projects SET workspace_id=? WHERE cwd=?", (p, str(self.repo)))
        self.assertEqual(cleanup._sweep_workspace(self.db, dest, v), p)
        self.assertIs(cleanup._sweep_workspace(self.db, dest, {**v, "ws": q}), cleanup.AMBIGUOUS)     # they disagree
        with self.db as conn:
            conn.execute("DELETE FROM projects")                                # nothing matches any more
        self.assertEqual(cleanup._sweep_workspace(self.db, dest, {**v, "ws": p}), p)                  # the recorded one
        self.assertIs(cleanup._sweep_workspace(self.db, dest, {**v, "ws": None}), cleanup.AMBIGUOUS)  # no paths
        self.sweep()
        line = self.db.query("SELECT workspace_id, detail FROM items WHERE kind='task' ORDER BY id DESC LIMIT 1")[0]
        self.assertIsNone(line["workspace_id"])
        self.assertNotIn(dest, line["detail"])
        self.assertIn("not named here", line["detail"])

    def test_ao_a_workspace_left_or_deleted_since_never_gets_the_paths(self):
        w, dest = self._archived_one()
        v = dict(cleanup.archived(self.db)[0][1])
        with self.db as conn:
            p = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Private', ?)", (ledger.now_iso(),)).lastrowid
        # the project is unfiled now (its row has no workspace), but was filed in Private when archived
        self.assertIs(cleanup._sweep_workspace(self.db, dest, {**v, "ws": p}), cleanup.AMBIGUOUS)
        with self.db as conn:
            conn.execute("DELETE FROM workspaces WHERE id=?", (p,))
        self.assertIsNone(cleanup._sweep_workspace(self.db, dest, {**v, "ws": p}))   # gone: as if never recorded

    def test_ao_the_question_says_resuming_stops_once_archived(self):
        w = self.wt("merged")
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s-ended-here", status_if_new="ended", cwd=w["path"])
        item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIn("cannot be resumed once it is archived (on YES)", board.get(self.db, item)["detail"])
        self.assertIn("cannot be resumed once the worktrees are archived, on YES", board.get(self.db, item)["reasoning"])

    def test_ao_archive_records_follow_a_project_move(self):
        w, dest = self._archived_one()
        from nightdesk import moves
        old, new = str(self.repo), str(self.repo) + "-moved"
        with self.db as conn:
            self.assertEqual(moves._archived(conn, old, new), 1)
        v = cleanup.archived(self.db)[0][1]
        self.assertEqual(v["repo"], new)
        with self.db as conn:
            self.assertEqual(moves._archived(conn, "/nowhere", "/else"), 0)

    def test_ap_the_day_named_is_the_first_day_the_sweep_can_delete(self):
        from datetime import datetime as D, timedelta
        for weekday in range(7):
            for hour in (10, 15, 23):
                base = D(2027, 3, 1, hour) + timedelta(days=weekday)          # 2027-03-01 is a Monday
                at = base.timestamp()
                named = D.strptime(cleanup.deletion_day(at).split()[1], "%Y-%m-%d")
                self.assertEqual(named.weekday(), 6)
                # the sweep's own rule: the first Sunday, from noon, on which the age is 30 days or more
                t = D.fromtimestamp(at).replace(minute=0, second=0)
                while not (t.weekday() == 6 and t.hour >= 12 and t.timestamp() - at >= 30 * 86400):
                    t += timedelta(hours=1)
                self.assertEqual(named.date(), t.date(), (weekday, hour))

    def test_aq_git_gc_after_the_move_is_not_use(self):
        w, dest = self._archived_one()                                          # archived at self.old
        git(self.repo, "gc", "-q")                                              # rewrites logs/HEAD
        gd = git(dest, "rev-parse", "--absolute-git-dir").strip()
        later = self.old + 86400                                                # housekeeping after the move
        for f in ("logs/HEAD", "index", "HEAD"):
            os.utime(os.path.join(gd, f), (later, later))
        self.assertEqual(self.sweep(), [f"Deleted {dest} and branch {w['branch']}."])

    def test_aq_something_git_did_in_it_since_is_use(self):
        w, dest = self._archived_one()
        env = {**os.environ, "GIT_COMMITTER_DATE": f"@{int(self.old + 86400)} +0000"}   # a reflog entry after it
        subprocess.run(["git", "-C", dest, "reset", "-q", "--hard", "HEAD"], check=True, env=env)
        self.assertEqual(self.sweep(), [f"Kept {dest}: used since it was archived."])
        self.assertTrue(os.path.isdir(dest))

    def test_ar_a_yes_taken_back_in_the_30_days_deletes_nothing(self):
        w, dest = self._archived_one()
        item = cleanup.archived(self.db)[0][1]["item"]
        with self.db as conn:                                                   # reopened, then NO
            conn.execute("UPDATE items SET state='answered', answer='no' WHERE id=?", (item,))
        self.assertEqual(self.sweep(), [f"Kept {dest}: the YES on item {item} was taken back (now NO)."])
        with self.db as conn:
            conn.execute("UPDATE items SET state='open', answer=NULL WHERE id=?", (item,))
        self.assertEqual(self.sweep(weeks=8), [f"Kept {dest}: the YES on item {item} was taken back."])
        with self.db as conn:
            conn.execute("UPDATE items SET state='done', answer='yes' WHERE id=?", (item,))   # closed with YES
        self.assertTrue(self.sweep(weeks=9)[0].startswith(f"Deleted {dest}"))

    def test_am_the_clock_runs_the_sweep(self):
        import inspect
        from nightdesk import clock
        self.assertIn('("archive", lambda: _cleanup().sweep(db, data, now))', inspect.getsource(clock.tick))

    def _two_in_alpha(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
        pear, quince = self._repo_in("pear", a), self._repo_in("quince", a)
        worktrees.create(self.db, str(pear), "grok", "p")
        worktrees.create(self.db, str(quince), "grok", "q")
        real = cleanup._linked
        return a, quince, lambda repo: None if repo == str(quince.resolve()) else real(repo)

    def test_ad_a_refused_first_line_writes_no_note_and_the_retry_names_the_repository(self):
        a, quince, linked = self._two_in_alpha()
        real, calls = cleanup._post_line, []
        def once(db, g, ws):
            calls.append(ws)
            if len(calls) == 1:
                raise Refused("database is locked")
            return real(db, g, ws)
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", linked), mock.patch.object(cleanup, "_post_line", once):
            for _ in range(cleanup.FAIL_TRIES - 1):
                cleanup.post(self.db, sunday(13, weeks=2))
            with self.assertRaises(Refused):
                cleanup.post(self.db, sunday(13, weeks=2))
            self.assertFalse(self.db.query("SELECT 1 FROM items"))             # the week was given back
            cleanup.post(self.db, sunday(13, weeks=2))
        self.assertFalse(self.db.query("SELECT 1 FROM items WHERE kind='note'"))
        d = self.db.query("SELECT detail FROM items WHERE kind='decision'")
        self.assertEqual(len(d), 1)
        self.assertIn(str(quince.resolve()), d[0]["detail"])

    def test_ad_a_line_refused_on_every_tick_gets_its_notes_once_the_retries_are_spent(self):
        a, quince, linked = self._two_in_alpha()
        def refuse(*a, **kw):
            raise Refused("database is locked")
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", linked), mock.patch.object(cleanup, "_post_line", refuse):
            for _ in range(cleanup.FAIL_TRIES - 1):
                cleanup.post(self.db, sunday(13, weeks=2))
            for _ in range(cleanup.FAIL_TRIES - 1):
                with self.assertRaises(Refused):
                    cleanup.post(self.db, sunday(13, weeks=2))
            self.assertFalse(self.db.query("SELECT 1 FROM items"))             # held while a line may follow
            for _ in range(2):
                with self.assertRaises(Refused):
                    cleanup.post(self.db, sunday(13, weeks=2))
        r = self.db.query("SELECT detail, workspace_id FROM items WHERE kind='note'")
        self.assertEqual(len(r), 1)                                            # once, not on every refusal
        self.assertEqual(r[0]["workspace_id"], a)
        self.assertIn(str(quince.resolve()), r[0]["detail"])

    def test_ad_a_refusal_that_cannot_be_counted_writes_the_notes_at_once(self):
        a, quince, linked = self._two_in_alpha()
        def refuse(*a, **kw):
            raise Refused("database is locked")
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", linked), mock.patch.object(cleanup, "_post_line", refuse):
            for _ in range(cleanup.FAIL_TRIES - 1):
                cleanup.post(self.db, sunday(13, weeks=2))
            with mock.patch.object(cleanup, "_count_refusal", refuse), self.assertRaises(Refused):
                cleanup.post(self.db, sunday(13, weeks=2))
        self.assertEqual(len(self.db.query("SELECT 1 FROM items WHERE kind='note'")), 1)
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key='weekly_worktrees'"))

    def test_ad_a_note_that_cannot_be_claimed_stops_no_other_note(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
            b = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Beta', ?)", (ledger.now_iso(),)).lastrowid
        for name, ws in (("pear", a), ("quince", b)):
            worktrees.create(self.db, str(self._repo_in(name, ws)), "grok", name[0])
        real, calls = cleanup._claim_note, []
        def claim(db, key):
            calls.append(key)
            if len(calls) == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(db, key)
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", return_value=None), mock.patch.object(cleanup, "_claim_note", claim):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))                    # never raises
        self.assertEqual(len(self.db.query("SELECT 1 FROM items WHERE kind='note'")), 1)

    def test_ad_a_week_that_cannot_be_given_back_still_gets_its_notes(self):
        a, quince, linked = self._two_in_alpha()
        def refuse(*a, **kw):
            raise Refused("database is locked")
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", linked), mock.patch.object(cleanup, "_post_line", refuse), \
                mock.patch("nightdesk.weekly.release", refuse):
            for _ in range(cleanup.FAIL_TRIES - 1):
                cleanup.post(self.db, sunday(13, weeks=2))
            with self.assertRaises(Refused):
                cleanup.post(self.db, sunday(13, weeks=2))
        r = self.db.query("SELECT detail, workspace_id FROM items WHERE kind='note'")
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["workspace_id"], a)
        self.assertIn(str(quince.resolve()), r[0]["detail"])

    def test_ad_a_workspace_whose_line_was_written_gets_no_failed_note(self):
        a, quince, linked = self._two_in_alpha()
        from unittest import mock
        with mock.patch.object(cleanup, "_linked", linked):
            for _ in range(cleanup.FAIL_TRIES):
                cleanup.post(self.db, sunday(13, weeks=2))
        self.assertFalse(self.db.query("SELECT 1 FROM items WHERE kind='note'"))
        d = self.db.query("SELECT detail FROM items WHERE kind='decision'")
        self.assertEqual(len(d), 1)
        self.assertIn(str(quince.resolve()), d[0]["detail"])              # the line names it instead

    def test_ac_notes_are_written_when_a_later_decision_fails_and_the_week_stays(self):
        with self.db as conn:
            a = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Alpha', ?)", (ledger.now_iso(),)).lastrowid
        self.wt("merged")                                                 # unfiled: a line is posted
        pear = self._repo_in("pear", a)
        worktrees.create(self.db, str(pear), "grok", "p")
        real_linked, real_post = cleanup._linked, cleanup._post_line
        calls = []
        def post_line(db, g, ws):
            calls.append(ws)
            if len(calls) > 1:
                raise Refused("refused")
            return real_post(db, g, ws)
        from unittest import mock
        with self.db as conn:
            b = conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Beta', ?)", (ledger.now_iso(),)).lastrowid
        third = self._repo_in("quince", b)
        worktrees.create(self.db, str(third), "grok", "q")
        def linked(repo):
            return None if repo == str(third.resolve()) else real_linked(repo)
        with mock.patch.object(cleanup, "_linked", linked), mock.patch.object(cleanup, "_post_line", post_line):
            for _ in range(cleanup.FAIL_TRIES - 1):
                cleanup.post(self.db, sunday(13, weeks=2))
            try:
                cleanup.post(self.db, sunday(13, weeks=2))
            except Refused:
                pass
        self.assertTrue([r for r in self.db.query("SELECT detail FROM items WHERE kind='note'")
                         if str(third.resolve()) in (r["detail"] or "")])

