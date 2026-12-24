"""Sunday-night chores (docs/UPKEEP.md section 5): the worktree survey, removing only on the owner's YES, and the
auto-mode block roundup, proposing allow rules a project's session adds itself."""
import json
import os
import subprocess
import time
from datetime import datetime, timedelta

from nightdesk import blocks, board, cleanup, ledger, prompts, standing, weekly, worktrees
from nightdesk.control import Refused
from tests.test_prompts import BLOCKED, REVIEW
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


class CleanupTest(TempCase):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "orchard"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "dev")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "one")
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

    def test_e_a_review_worktree_at_an_open_prs_head_goes_after_two_days(self):
        feat = self.wt("feature")
        git(feat["path"], "commit", "-q", "--allow-empty", "-m", "unmerged PR work")
        r = worktrees.create(self.db, feat["path"], "claude", "pr-4", prefix="review")       # at the PR head
        out = [w["path"] for w in cleanup.survey(self.db, time.time() + 3 * 86400)["remove"]]
        self.assertIn(r["path"], out)
        self.assertNotIn(feat["path"], out)

    def test_e_a_failed_removal_does_not_use_up_the_yes(self):
        merged = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        real = cleanup.subprocess.run
        def stuck(argv, *a, **kw):
            if "remove" in argv:
                raise cleanup.subprocess.TimeoutExpired(argv, 600)
            return real(argv, *a, **kw)
        from unittest import mock
        with mock.patch.object(cleanup.subprocess, "run", stuck):
            said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertIn("was stopped; part of it may be gone", said[0])
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)           # the YES still works
        self.assertTrue(said[0].startswith("Removed"), said)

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
        self.assertEqual(now[merged["path"]], "changed in the last 7 days")                       # not idle yet

    def test_a_review_worktree_goes_after_two_days(self):
        r = self.wt("pr-3", prefix="review")
        self.assertEqual([w["path"] for w in cleanup.survey(self.db, time.time() + 3 * 86400)["remove"]], [r["path"]])

    def test_posted_on_sunday_and_removed_only_on_yes(self):
        merged = self.wt("merged")
        self.assertIsNone(cleanup.post(self.db, self.old if datetime.fromtimestamp(self.old).weekday() != 6 else self.old - 86400))
        item = cleanup.post(self.db, sunday(13, weeks=2))
        self.assertIsNotNone(item)
        self.assertIn("Remove 1 old worktree", board.get(self.db, item)["summary"])
        with self.assertRaisesRegex(Refused, "needs the owner's YES"):
            cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertTrue(os.path.isdir(merged["path"]))
        press_yes(self.db, item)
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(said, [f"Removed {merged['path']} and branch {merged['branch']}."])
        self.assertFalse(os.path.exists(merged["path"]))
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM worktrees")[0]["n"], 0)
        with self.assertRaisesRegex(Refused, "already been used"):
            cleanup.prune(self.db, self.data, item, "owner", self.old)

    def test_work_added_after_the_listing_is_kept(self):
        merged = self.wt("merged")
        item = cleanup.post(self.db, sunday(13, weeks=2))
        press_yes(self.db, item)
        open(os.path.join(merged["path"], "new.txt"), "w").write("started after the survey")
        said = cleanup.prune(self.db, self.data, item, "owner", self.old)
        self.assertEqual(said, [f"Kept {merged['path']}: has uncommitted or untracked work."])
        self.assertTrue(os.path.isdir(merged["path"]))


class BlocksTest(TempCase):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "orchard"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "dev")
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "s1", status_if_new="live", name="Orchard",
                                                name_source="user", cwd=str(self.repo))

    def block(self, cmd, allowed=True, n=0):
        p = {"kind": "blocked", "text": f"Blocked by auto mode: Reason\n{cmd}\nctrl+x o to allow once and retry",
             "hash": f"h{n}-{cmd}"}
        blocks.record(self.db, self.sid, p)
        if allowed:
            blocks.mark_allowed(self.db, self.sid, p["hash"])

    def test_commands_are_read_from_both_block_screens(self):
        self.assertEqual(blocks.command_of(prompts.extract_any(BLOCKED)),
                         "cd ~/code/site && git push -q origin main && git log --oneline -1 origin/main")
        self.assertEqual(blocks.command_of(prompts.extract_any(REVIEW)), "timeout 300 node ./dedupe-apply.js 2>&1 | tail -30")

    def test_patterns_are_narrow_and_never_for_arbitrary_code(self):
        self.assertEqual(blocks.pattern("npm run build"), "Bash(npm run build)")       # exact, never a wildcard
        self.assertEqual(blocks.pattern("pytest -q tests"), "Bash(pytest -q tests)")
        self.assertIsNone(blocks.pattern("gh api -X PUT repos/o/r/pulls/1/merge"))
        for cmd in ("bash -c 'x'", "python3 script.py", "sudo apt update", "FOO=1 make", "cd x && make", "make | tee x",
                    "./run.sh", "rm -rf build", "curl https://example.invalid", "(withheld: it looked like it held a key)"):
            self.assertIsNone(blocks.pattern(cmd), cmd)

    def test_e_compound_cut_off_and_code_running_commands_propose_nothing(self):
        for cmd in ("npm run build\nrm -rf ~/old", "npm run serve & rm -rf build", "npm run " + "x" * 300,
                    "uv run migrate.py", "find . -name x -delete", "npx some-tool", "docker run img", "command -v git",
                    "builtin rm -rf x", "awk '{print}' f"):
            self.assertIsNone(blocks.pattern(blocks._shorten(cmd)), cmd)

    def test_e_the_same_block_seen_again_counts_again(self):
        for _ in range(3):
            self.block("npm run build", n=0)                                  # one screen text, three times
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM blocks")[0]["n"], 3)
        self.assertIn("Bash(npm run build)", [r["rule"] for r in blocks.proposals(self.db)[str(self.repo.resolve())]])
        self.block("npm run build", allowed=False, n=0)                      # a fourth, not allowed
        self.assertEqual(blocks.proposals(self.db), {})

    def test_e_a_session_in_a_worktree_of_the_project_is_found(self):
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "one")
        wt = worktrees.create(self.db, str(self.repo), "claude", "side")
        with self.db as conn:
            conn.execute("UPDATE sessions SET cwd=? WHERE session_id=?", (wt["path"], self.sid))
        self.assertEqual(blocks._project_session(self.db, str(self.repo.resolve())), self.sid)

    def test_e_a_private_projects_line_is_filed_in_its_workspace(self):
        from nightdesk import workspaces
        ws = workspaces.create(self.db, "Private client")["id"]
        workspaces.assign_project(self.db, self.data, str(self.repo), ws)
        for i in range(3):
            self.block("npm run build", n=i)
        item = (blocks.roundup(self.db, sunday(13)) or blocks.roundup(self.db, sunday(13, weeks=1)))[0]
        self.assertEqual(board.get(self.db, item)["workspace_id"], ws)

    def test_e2_a_long_command_on_the_review_screen_is_cut_off_not_whole(self):
        screen = REVIEW.replace("  ⎿  $ timeout 300 node ./dedupe-apply.js 2>&1 | tail -30\n",
                                "  ⎿  $ npm run build\n       && rm -rf ~/old\n")
        p = prompts.extract_any(screen)
        self.assertTrue(p["continued"])
        self.assertIsNone(blocks.pattern(blocks._shorten(blocks.command_of(p))))

    def test_e3_stars_and_options_before_the_subcommand_propose_nothing(self):
        for cmd in ("git add *", "ls src/*.py", "git --no-pager push origin dev", "git -c a=b push", "gh -R o/r pr merge 12"):
            self.assertIsNone(blocks.pattern(cmd), cmd)

    def test_e3_the_mailed_rules_are_valid_json(self):
        import json as _json
        for i in range(3):
            self.block('echo "hi there"', n=i)
        item = (blocks.roundup(self.db, sunday(13)) or blocks.roundup(self.db, sunday(13, weeks=1)))[0]
        press_yes(self.db, item)
        blocks.apply(self.db, self.data, item, "owner")
        m = self.db.query("SELECT text FROM messages ORDER BY id DESC LIMIT 1")[0]["text"]
        line = next(ln for ln in m.splitlines() if "Bash(echo" in ln)
        self.assertEqual(_json.loads(line.strip()), 'Bash(echo "hi there")')

    def test_e3_a_session_in_a_private_workspace_keeps_the_line_private(self):
        from nightdesk import workspaces
        ws = workspaces.create(self.db, "Private client")["id"]
        with self.db as conn:
            conn.execute("UPDATE workspaces SET private=1 WHERE id=?", (ws,))
            conn.execute("UPDATE sessions SET workspace_id=? WHERE session_id=?", (ws, self.sid))
        for i in range(3):
            self.block("npm run build", n=i)
        item = (blocks.roundup(self.db, sunday(13)) or blocks.roundup(self.db, sunday(13, weeks=1)))[0]
        self.assertEqual(board.get(self.db, item)["workspace_id"], ws)

    def test_never_a_rule_that_covers_something_nightdesk_denies(self):
        self.assertEqual(blocks.denied_by("Bash(git push *)"), "Bash(git push *)")
        self.assertTrue(blocks.denied_by("Bash(gh pr *)"))                    # broader than gh pr merge
        self.assertEqual(blocks.denied_by("Bash(git push origin dev)"), "Bash(git push *)")   # an exact one too
        self.assertTrue(blocks.denied_by("Bash(git merge *)"))
        self.assertIsNone(blocks.denied_by("Bash(npm run *)"))

    def test_a_key_shaped_command_is_withheld(self):
        key = "sk-ant-" + "api03-" + "A" * 40
        self.block(f"deploy --token {key}")
        self.assertEqual(self.db.query("SELECT command FROM blocks")[0]["command"], "(withheld: it looked like it held a key)")

    def test_proposed_only_when_allowed_every_time_and_often_enough(self):
        for i in range(3):
            self.block("npm run build", n=i)
        for i in range(3):
            self.block("make deploy", allowed=(i != 1), n=i)
        for i in range(2):
            self.block("cargo test", n=i)
        for i in range(4):
            self.block("git push origin dev", n=i)
        props = blocks.proposals(self.db)
        self.assertEqual(list(props), [str(self.repo.resolve())])
        self.assertEqual([r["rule"] for r in props[str(self.repo.resolve())]], ["Bash(npm run build)"])

    def test_roundup_posts_once_on_sunday_and_apply_mails_the_projects_session_on_yes(self):
        for i in range(3):
            self.block("npm run build", n=i)
        now = time.time()
        self.assertEqual(blocks.roundup(self.db, sunday(9)), [])
        items = blocks.roundup(self.db, max(sunday(13), now))
        if not items:                                                          # this week's Sunday has passed
            items = blocks.roundup(self.db, sunday(13, weeks=1))
        self.assertEqual(len(items), 1)
        it = board.get(self.db, items[0])
        self.assertEqual(it["summary"], "Add 1 allow rule to orchard's Claude Code settings?")
        self.assertIn("`Bash(npm run build)`: blocked 3 times, allowed 3", it["detail"])
        with self.assertRaisesRegex(Refused, "needs the owner's YES"):
            blocks.apply(self.db, self.data, items[0], "owner")
        press_yes(self.db, items[0])
        out = blocks.apply(self.db, self.data, items[0], "owner")
        self.assertIn("Mailed Orchard", out)
        m = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual(m["to_session_id"], self.sid)
        self.assertIn('"Bash(npm run build)"', m["text"])
        self.assertIn("Do not touch settings.local.json", m["text"])
        self.assertIn("do not replace the array", m["text"])
        self.assertNotIn('"permissions": {', m["text"])

    def test_nobody_to_tell_keeps_the_yes_unused(self):
        for i in range(3):
            self.block("npm run build", n=i)
        item = (blocks.roundup(self.db, sunday(13)) or blocks.roundup(self.db, sunday(13, weeks=1)))[0]
        press_yes(self.db, item)
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='ended'")
        with self.assertRaisesRegex(Refused, "No live session or desk"):
            blocks.apply(self.db, self.data, item, "owner")
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"allow_applied_{item}",)))

    def test_old_blocks_are_dropped_after_thirty_days(self):
        self.block("npm run build")
        blocks.roundup(self.db, time.time() + 31 * 86400)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM blocks")[0]["n"], 0)
