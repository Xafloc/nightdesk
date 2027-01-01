"""The SQLite database. Every write goes through nightdesk.ledger and friends,
holding DB.lock, so there is one writer at a time inside the server."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA_VERSION = 1
IMPORT_VERSION = 2      # bump when the importer reads something it did not read before

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS sessions(
  session_id        TEXT PRIMARY KEY,
  agent             TEXT NOT NULL,
  agent_session_id  TEXT NOT NULL,
  name              TEXT,
  name_source       TEXT,              -- user | agent | NULL
  cwd               TEXT,
  model             TEXT,
  transcript_path   TEXT,
  entrypoint        TEXT,              -- cli, sdk-cli, ... NULL = unknown
  source            TEXT,
  started_at        TEXT,
  last_seen         TEXT,
  ended_at          TEXT,
  status            TEXT NOT NULL CHECK(status IN ('starting','live','ended','lost','killed')),
  end_reason        TEXT,
  activity          TEXT CHECK(activity IN ('working','waiting','idle') OR activity IS NULL),
  activity_at       TEXT,
  turns             INTEGER,
  first_message     TEXT,
  summary           TEXT,
  context_tokens    INTEGER,
  tmux_target       TEXT,
  archived          INTEGER NOT NULL DEFAULT 0,
  UNIQUE(agent, agent_session_id)
);
CREATE INDEX IF NOT EXISTS sessions_last_seen ON sessions(last_seen DESC);
CREATE INDEX IF NOT EXISTS sessions_status ON sessions(status);

CREATE TABLE IF NOT EXISTS runs(
  run_id       INTEGER PRIMARY KEY,
  session_id   TEXT NOT NULL REFERENCES sessions(session_id),
  pid          INTEGER NOT NULL,
  proc_start   INTEGER NOT NULL,
  boot_id      TEXT,
  launch_token TEXT,
  started_at   TEXT,
  ended_at     TEXT,
  UNIQUE(session_id, pid, proc_start, boot_id)
);
CREATE INDEX IF NOT EXISTS runs_open ON runs(session_id) WHERE ended_at IS NULL;

CREATE TABLE IF NOT EXISTS events(
  id          INTEGER PRIMARY KEY,
  event_id    TEXT NOT NULL UNIQUE,
  session_id  TEXT NOT NULL,
  agent       TEXT NOT NULL,
  event       TEXT NOT NULL,
  ts          TEXT NOT NULL,
  payload     TEXT,
  ingested_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_session ON events(session_id, ts);

CREATE TABLE IF NOT EXISTS turns(
  id          INTEGER PRIMARY KEY,
  session_id  TEXT NOT NULL,
  uuid        TEXT NOT NULL UNIQUE,
  role        TEXT NOT NULL,
  ts          TEXT,
  text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_session ON turns(session_id, id);

CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(text, content='turns', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN
  INSERT INTO turns_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS turns_ad AFTER DELETE ON turns BEGIN
  INSERT INTO turns_fts(turns_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;

CREATE TABLE IF NOT EXISTS import_state(
  path        TEXT PRIMARY KEY,
  agent       TEXT NOT NULL,
  size        INTEGER NOT NULL,
  mtime       REAL NOT NULL,
  offset      INTEGER NOT NULL,
  session_id  TEXT,
  skipped     TEXT                     -- JSON: entry types the importer did not understand
);

CREATE TABLE IF NOT EXISTS standing(
  agent_session_id TEXT PRIMARY KEY,
  agent            TEXT NOT NULL,
  name             TEXT NOT NULL UNIQUE,
  cwd              TEXT NOT NULL,
  remote_control   INTEGER NOT NULL DEFAULT 1,
  position         INTEGER NOT NULL DEFAULT 0,
  attempts         INTEGER NOT NULL DEFAULT 0,
  last_attempt     TEXT,
  last_error       TEXT
);

-- Tokens as the vendor reported them on each reply, summed per session and local day.
-- kind: main = the conversation itself, sub = sub-agents it started.
-- Workspaces group projects that share rules: personal, a client, an employer.
CREATE TABLE IF NOT EXISTS workspaces(
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
  colour     TEXT,
  position   INTEGER NOT NULL DEFAULT 0,
  archived   INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

-- A project is a folder on disk. Folders sessions ran in are projects without a row here;
-- a row exists once the owner names it, files it in a workspace, or creates it.
CREATE TABLE IF NOT EXISTS projects(
  cwd          TEXT PRIMARY KEY,
  name         TEXT,
  workspace_id INTEGER REFERENCES workspaces(id),
  created_at   TEXT NOT NULL,
  note         TEXT,             -- the owner's words on what the project is (cards.py)
  suggested    TEXT,             -- a session's draft of that note; never the note until the owner saves it
  suggested_by TEXT,
  suggested_at TEXT,
  agents       TEXT,             -- agents the owner allowed here besides Claude Code, a JSON list (allow.py)
  primary_agent TEXT,            -- the agent that works in the main checkout; NULL is Claude Code (guard.py)
  tier          TEXT,            -- the owner's tier for new sessions there; NULL is the roles' (tiers.py)
  reviewer      TEXT             -- who reviews its pull requests (rule 9); NULL is an agent other than the author
);

CREATE TABLE IF NOT EXISTS token_days(
  session_id  TEXT NOT NULL,
  day         TEXT NOT NULL,
  kind        TEXT NOT NULL,
  input       INTEGER NOT NULL DEFAULT 0,
  output      INTEGER NOT NULL DEFAULT 0,
  cache_read  INTEGER NOT NULL DEFAULT 0,
  cache_write INTEGER NOT NULL DEFAULT 0,
  replies     INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(session_id, day, kind)
);
CREATE INDEX IF NOT EXISTS token_days_day ON token_days(day);

CREATE TABLE IF NOT EXISTS launches(
  token            TEXT PRIMARY KEY,
  agent            TEXT NOT NULL,
  agent_session_id TEXT NOT NULL,
  kind             TEXT NOT NULL,      -- launch | resume
  name             TEXT,
  cwd              TEXT,
  tmux_session     TEXT,
  requested_at     TEXT NOT NULL,
  requested_epoch  REAL NOT NULL
);

-- Work that is planned but not started: Up next, on the Now tab.
CREATE TABLE IF NOT EXISTS plans(
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL,
  cwd        TEXT NOT NULL,
  prompt     TEXT,
  model      TEXT,
  effort     TEXT,
  agent_name TEXT,
  created_at TEXT NOT NULL,
  started_session_id TEXT,             -- set when it was launched; the card then leaves the plan
  tier       TEXT                      -- the tier picked (tiers.py); NULL: the project's or the role's at the start
);

-- Everything said to a session through Nightdesk, in order. The readable log.
CREATE TABLE IF NOT EXISTS messages(
  id            INTEGER PRIMARY KEY,
  ts            TEXT NOT NULL,
  sender        TEXT NOT NULL,          -- 'owner' or a session id
  to_session_id TEXT NOT NULL,
  kind          TEXT NOT NULL,          -- reply | broadcast | mail
  text          TEXT NOT NULL,
  state         TEXT NOT NULL CHECK(state IN ('queued','delivered','cancelled')),
  delivered_at  TEXT,
  note          TEXT,                   -- why it is still queued, in plain words
  item_id       INTEGER,                -- the board item it is about, if any
  fyi           INTEGER NOT NULL DEFAULT 0   -- the sender expects no answer
);
CREATE INDEX IF NOT EXISTS messages_queue ON messages(state, to_session_id);

-- Mail that expects something back: from the chief or the owner to another session. Open until
-- the recipient answers its sender, or the chief is told it finished, stopped or went quiet.
CREATE TABLE IF NOT EXISTS loops(
  message_id    INTEGER PRIMARY KEY,
  to_session_id TEXT NOT NULL,
  sender        TEXT NOT NULL,
  item_id       INTEGER,
  opened_at     TEXT NOT NULL,
  state         TEXT NOT NULL CHECK(state IN ('open','answered','finished','waiting','stopped','quiet')),
  closed_at     TEXT,
  answer_id     INTEGER
);
CREATE INDEX IF NOT EXISTS loops_state ON loops(state);

CREATE TABLE IF NOT EXISTS readings(
  agent            TEXT NOT NULL,
  agent_session_id TEXT NOT NULL,
  read_at          REAL NOT NULL,      -- when the agent reported it (unix seconds)
  model_id         TEXT,
  model_name       TEXT,
  ctx_pct          REAL,               -- NULL = the agent did not say
  ctx_tokens       INTEGER,
  ctx_size         INTEGER,
  rate_limits      TEXT,               -- JSON exactly as the vendor reported it, or NULL
  PRIMARY KEY(agent, agent_session_id)
);

-- The whiteboard. An item's id is its permanent number: "item 214" means one thing forever.
CREATE TABLE IF NOT EXISTS items(
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  kind          TEXT NOT NULL CHECK(kind IN ('decision','task','note','rule')),
  state         TEXT NOT NULL CHECK(state IN ('open','answered','parked','done','dismissed','withdrawn')),
  summary       TEXT NOT NULL,
  detail        TEXT,
  recommendation TEXT,
  reasoning     TEXT,
  answer        TEXT,                -- yes | no, once answered
  parked_until  REAL,                -- unix time a LATER item comes back
  session_id    TEXT,                -- the session it is about, if any
  workspace_id  INTEGER,
  created_by    TEXT NOT NULL,       -- 'owner' or a session id
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL,
  answered_at   TEXT,
  done_at       TEXT,
  read          INTEGER NOT NULL DEFAULT 0,  -- the owner ticked a Done line as read
  follows       INTEGER,             -- the item this one follows up
  screen        INTEGER NOT NULL DEFAULT 0,  -- the owner must act on the host screen (a sign-in)
  yours         INTEGER NOT NULL DEFAULT 0,  -- the work is the owner's: a to-do, or a YES that hands it to them
  own_window    INTEGER NOT NULL DEFAULT 0,  -- answered in the asking session's own window (its permission check)
  waiting_on    TEXT,                -- Waiting on others: who the line waits on (a task line)
  chase_days    REAL,                -- days before it is marked 'chase?'
  chase_from    TEXT,                -- when the chase clock started (posted, or re-armed)
  chased_at     TEXT                 -- when the chief was told it is due a chase; NULL until then
);
CREATE INDEX IF NOT EXISTS items_state ON items(kind, state);

-- The record of every button the owner pressed. Only the web page, signed in, writes here.
-- The chief checks a press here before acting: mail claiming a press proves nothing.
CREATE TABLE IF NOT EXISTS presses(
  id      INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  action  TEXT NOT NULL CHECK(action IN ('yes','no','later','chat','reopen','dismiss','reply','done')),
  text    TEXT,
  until   REAL,
  ts      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS presses_item ON presses(item_id);

CREATE TABLE IF NOT EXISTS rules(
  id         INTEGER PRIMARY KEY,
  text       TEXT NOT NULL,
  item_id    INTEGER REFERENCES items(id),
  created_at TEXT NOT NULL,
  retired_at TEXT,
  retired_by INTEGER           -- the rule that replaced it ("Replaces rule N." at the start of its agreed text)
);

CREATE TABLE IF NOT EXISTS drafts(
  day        TEXT PRIMARY KEY,        -- local date
  text       TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

-- Small settings and switch states the page changes: night hours, NIGHT, AFK, autopilot.
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);

-- A second agent (docs/SECOND-AGENT.md). Each non-Claude session works in its own git worktree (worktrees.py).
CREATE TABLE IF NOT EXISTS worktrees(
  path       TEXT PRIMARY KEY,
  repo       TEXT NOT NULL,        -- the main working tree it came from (its project)
  branch     TEXT NOT NULL,
  base_sha   TEXT NOT NULL,        -- where the branch started: the handoff report's diff is base..HEAD
  agent      TEXT NOT NULL,
  created_at TEXT NOT NULL
);
-- What each turn of a metered agent cost, as the agent reported it; NULL is unknown, never 0 (budget.py).
CREATE TABLE IF NOT EXISTS agent_spend(
  id         INTEGER PRIMARY KEY,
  agent      TEXT NOT NULL,
  session_id TEXT,
  ts         TEXT NOT NULL,
  cost_usd   REAL,
  tokens     INTEGER,             -- input + output + cache writes, as the agent reported them; NULL is unknown
  cache_read INTEGER              -- cache reads, beside it (the counting rules)
);
CREATE INDEX IF NOT EXISTS agent_spend_ts ON agent_spend(agent, ts);
-- Every Grok turn on this machine, as Grok itself recorded it (its sessions' usage.json: tokens and costUsdTicks, one
-- tick a ten-billionth of a dollar), copied by grokcost.sync. The usage card and the review budget read it.
CREATE TABLE IF NOT EXISTS grok_turns(
  path       TEXT NOT NULL,        -- the usage.json it came from
  turn       INTEGER NOT NULL,
  ended_at   TEXT NOT NULL,
  cwd        TEXT,                 -- the folder Grok ran in (its sessions folder's name)
  usd        REAL,
  tokens     INTEGER,              -- input less cache reads, plus output (the counting rules)
  cache_read INTEGER,
  calls      INTEGER,
  PRIMARY KEY (path, turn)
);
CREATE INDEX IF NOT EXISTS grok_turns_at ON grok_turns(ended_at);
-- Tests a session ran through `nd report --tests`: Nightdesk ran them and kept the result (handoff.py).
CREATE TABLE IF NOT EXISTS test_runs(
  id         INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  cwd        TEXT,
  cmd        TEXT NOT NULL,
  exit       INTEGER,
  tail       TEXT,
  ts         TEXT NOT NULL
);

-- The 8-bit animation each project's window shows (looks.py). Keyed by project folder.
CREATE TABLE IF NOT EXISTS looks(key TEXT PRIMARY KEY, look TEXT NOT NULL, chosen_by TEXT NOT NULL, at TEXT NOT NULL);

-- The one list of everything that runs on a clock: routines, timed launches, queued night work.
CREATE TABLE IF NOT EXISTS jobs(
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  kind        TEXT NOT NULL CHECK(kind IN ('desk','launch','command','night')),
  target      TEXT,            -- desk name (desk), folder (launch, night), command line (command)
  text        TEXT,            -- first line for a desk; prompt for a launch or night task
  model       TEXT,
  effort      TEXT,
  sched       TEXT NOT NULL CHECK(sched IN ('daily','every','once','manual','night')),
  at_time     TEXT,            -- HH:MM, for daily
  days        TEXT,            -- mon,tue,... for daily; empty means every day
  every_min   INTEGER,
  once_at     REAL,
  night_ok    INTEGER NOT NULL DEFAULT 0,   -- may fire while NIGHT is on
  enabled     INTEGER NOT NULL DEFAULT 1,
  next_due    REAL,
  system      TEXT UNIQUE,     -- set for jobs Nightdesk itself keeps (the morning report)
  created_by  TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  tier        TEXT              -- a timed start's tier picked in New session (tiers.py); NULL: the project's or role's
);

-- Reviews waiting for, or done by, the two reviewer desk slots (reviewq.py).
CREATE TABLE IF NOT EXISTS review_queue(
  id         INTEGER PRIMARY KEY,
  pr         INTEGER NOT NULL,
  repo       TEXT NOT NULL,
  cwd        TEXT,
  head       TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK(kind IN ('code-review','grok','claude')),   -- claude: a second review by Claude Code
  caller     TEXT NOT NULL,
  state      TEXT NOT NULL CHECK(state IN ('queued','running','done','failed','cancelled')),
  session_id TEXT,
  worktree   TEXT,
  note       TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  ended_at   TEXT,
  attempts   INTEGER NOT NULL DEFAULT 0,
  not_before REAL,
  callers    TEXT,               -- JSON: everyone else who asked for this review
  level      TEXT NOT NULL DEFAULT 'medium'   -- /code-review's effort: low, medium or high
);

-- Verify runs and reviews recorded on a commit (checks.py). Facts about who said what on which commit; never edited.
CREATE TABLE IF NOT EXISTS checks(
  id         INTEGER PRIMARY KEY,
  kind       TEXT NOT NULL CHECK(kind IN ('verify','review')),
  repo       TEXT NOT NULL,
  sha        TEXT NOT NULL,
  pr         INTEGER,
  result     TEXT NOT NULL CHECK(result IN ('pass','fail','findings')),
  findings   INTEGER,
  text       TEXT NOT NULL,
  session_id TEXT NOT NULL,
  agent      TEXT,
  at         TEXT NOT NULL,
  project    TEXT              -- the project folder as Nightdesk knows it, so a move carries the row
);
CREATE INDEX IF NOT EXISTS checks_sha ON checks(repo, sha);

-- Weekly upkeep the owner ticked on a project's card (upkeep.py; the page is its only writer).
CREATE TABLE IF NOT EXISTS upkeep(
  cwd       TEXT NOT NULL,
  routine   TEXT NOT NULL,
  day       TEXT NOT NULL CHECK(day IN ('mon','tue','wed','thu','fri','sat','sun')),
  chosen_at TEXT NOT NULL,
  PRIMARY KEY(cwd, routine)
);

-- Each time a job ran, and how it went. A routine's health is read from here.
CREATE TABLE IF NOT EXISTS job_runs(
  id         INTEGER PRIMARY KEY,
  job_id     INTEGER NOT NULL REFERENCES jobs(id),
  started_at REAL NOT NULL,
  ended_at   REAL,
  status     TEXT NOT NULL CHECK(status IN ('running','ok','failed','skipped')),
  result     TEXT,
  session_id TEXT,
  pid        INTEGER,
  log_path   TEXT
);
CREATE INDEX IF NOT EXISTS job_runs_job ON job_runs(job_id, id);

CREATE TABLE IF NOT EXISTS checkpoints(
  agent_session_id TEXT PRIMARY KEY,
  state      TEXT NOT NULL CHECK(state IN ('asked','compacting','done','gave_up')),
  asked_at   REAL NOT NULL,
  updated_at REAL NOT NULL,
  pct        REAL
);

-- Browsers that asked for push notifications (web push). One row per browser.
CREATE TABLE IF NOT EXISTS push_subs(
  id         INTEGER PRIMARY KEY,
  endpoint   TEXT NOT NULL UNIQUE,
  p256dh     TEXT NOT NULL,
  auth       TEXT NOT NULL,
  device     TEXT NOT NULL,
  created_at REAL NOT NULL,
  last_ok    REAL,
  last_error TEXT
);

-- Every notification Nightdesk sent or held, newest last.
CREATE TABLE IF NOT EXISTS notices(
  id      INTEGER PRIMARY KEY,
  at      REAL NOT NULL,
  title   TEXT NOT NULL,
  body    TEXT NOT NULL,
  sent    INTEGER NOT NULL,
  detail  TEXT
);

-- The question each waiting session has on screen, read from the screen itself.
CREATE TABLE IF NOT EXISTS prompts(
  session_id TEXT PRIMARY KEY,
  text       TEXT NOT NULL,
  options    TEXT NOT NULL,       -- JSON [{"key": "1", "label": "Yes"}, ...]
  form       TEXT,                -- JSON questions of a pending AskUserQuestion, when the dialog is one
  hash       TEXT NOT NULL,
  first_seen REAL NOT NULL,
  notified   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS shown(
  id         INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  hash       TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK(kind IN ('png','jpeg')),
  caption    TEXT,
  ts         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS shown_session ON shown(session_id, id);
-- Documents a session hands the owner (nd show FILE.md|.txt|.pdf). Kept apart from pictures so that
-- table's kinds never change.
CREATE TABLE IF NOT EXISTS shared(
  id         INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  hash       TEXT NOT NULL,
  kind       TEXT NOT NULL CHECK(kind IN ('md','txt','pdf')),
  name       TEXT NOT NULL,
  size       INTEGER NOT NULL,
  caption    TEXT,
  ts         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS shared_session ON shared(session_id, id);
-- Audio, video and other files a session hands the owner (nd show), up to shown.MAX_MEDIA. Their own table, so
-- neither of the two above changes. kind: a media kind (played in the page) or 'file' (download only).
CREATE TABLE IF NOT EXISTS media(
  id         INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  hash       TEXT NOT NULL,
  kind       TEXT NOT NULL,
  name       TEXT NOT NULL,
  size       INTEGER NOT NULL,
  caption    TEXT,
  ts         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS media_session ON media(session_id, id);

CREATE TABLE IF NOT EXISTS web_sessions(
  token_hash TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  label      TEXT
);
"""


class DB:
    """One connection shared by the server's threads, guarded by a lock."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        with self.lock:
            self.conn.executescript(SCHEMA)
            self._migrate()
            self.conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            self.conn.commit()

    def _migrate(self):
        """Small additive changes to tables that already exist in someone's database."""
        rcols = {r[1] for r in self.conn.execute("PRAGMA table_info(rules)")}
        if rcols and "retired_by" not in rcols:   # a rule another rule replaced (board.retire_replaced)
            self.conn.execute("ALTER TABLE rules ADD COLUMN retired_by INTEGER")
        scols = {r[1] for r in self.conn.execute("PRAGMA table_info(sessions)")}
        if "workspace_id" not in scols:   # set only when one session was moved on its own
            self.conn.execute("ALTER TABLE sessions ADD COLUMN workspace_id INTEGER REFERENCES workspaces(id)")
        if "parent_session_id" not in scols:   # a worker: the session that started it
            self.conn.execute("ALTER TABLE sessions ADD COLUMN parent_session_id TEXT")
        wcols = {r[1] for r in self.conn.execute("PRAGMA table_info(workspaces)")}
        if "allow_push" not in wcols:          # night work may push its own branch
            self.conn.execute("ALTER TABLE workspaces ADD COLUMN allow_push INTEGER NOT NULL DEFAULT 0")
        ccols = {r[1] for r in self.conn.execute("PRAGMA table_info(checks)")}
        if ccols and "project" not in ccols:   # checks follow a moved project by its folder (0.1.88)
            self.conn.execute("ALTER TABLE checks ADD COLUMN project TEXT")
        prcols = {r[1] for r in self.conn.execute("PRAGMA table_info(projects)")}
        if "note" not in prcols:               # the owner's note on a project's card
            self.conn.execute("ALTER TABLE projects ADD COLUMN note TEXT")
        for col in ("suggested", "suggested_by", "suggested_at"):    # a session's draft of the note
            if col not in prcols:
                self.conn.execute(f"ALTER TABLE projects ADD COLUMN {col} TEXT")
        if "agents" not in prcols:             # agents the owner allowed in this project (allow.py)
            self.conn.execute("ALTER TABLE projects ADD COLUMN agents TEXT")
        if "primary_agent" not in prcols:      # the agent that works in the main checkout (guard.py)
            self.conn.execute("ALTER TABLE projects ADD COLUMN primary_agent TEXT")
        if "tier" not in prcols:               # the owner's tier for new sessions there (tiers.py, #187)
            self.conn.execute("ALTER TABLE projects ADD COLUMN tier TEXT")
        if "reviewer" not in prcols:           # who reviews its pull requests (allow.reviewer, rule 9)
            self.conn.execute("ALTER TABLE projects ADD COLUMN reviewer TEXT")
        pcols = {r[1] for r in self.conn.execute("PRAGMA table_info(prompts)")}
        if pcols and "form" not in pcols:
            self.conn.execute("ALTER TABLE prompts ADD COLUMN form TEXT")
        if "private" not in wcols:             # notifications name the workspace, never the content
            self.conn.execute("ALTER TABLE workspaces ADD COLUMN private INTEGER NOT NULL DEFAULT 0")
        stcols = {r[1] for r in self.conn.execute("PRAGMA table_info(standing)")}
        if "role" not in stcols:               # a named agent's desk: the agent file it was created as
            self.conn.execute("ALTER TABLE standing ADD COLUMN role TEXT")
        mcols = {r[1] for r in self.conn.execute("PRAGMA table_info(messages)")}
        if "item_id" not in mcols:             # mail about a board item: the answer shows on that item
            self.conn.execute("ALTER TABLE messages ADD COLUMN item_id INTEGER")
        if "fyi" not in mcols:                 # the sender expects no answer
            self.conn.execute("ALTER TABLE messages ADD COLUMN fyi INTEGER NOT NULL DEFAULT 0")
        icols = {r[1] for r in self.conn.execute("PRAGMA table_info(items)")}
        if "follows" not in icols:             # a follow-up names the item it follows
            self.conn.execute("ALTER TABLE items ADD COLUMN follows INTEGER")
        if "screen" not in icols:              # the owner must act on the host screen
            self.conn.execute("ALTER TABLE items ADD COLUMN screen INTEGER NOT NULL DEFAULT 0")
        if "yours" not in icols:               # the owner's own to-do
            self.conn.execute("ALTER TABLE items ADD COLUMN yours INTEGER NOT NULL DEFAULT 0")
        if "own_window" not in icols:          # answered in the asking session's own window
            self.conn.execute("ALTER TABLE items ADD COLUMN own_window INTEGER NOT NULL DEFAULT 0")
        for col, typ in (("waiting_on", "TEXT"), ("chase_days", "REAL"), ("chase_from", "TEXT"), ("chased_at", "TEXT")):
            if col not in icols:               # Waiting on others: who, and when to chase
                self.conn.execute(f"ALTER TABLE items ADD COLUMN {col} {typ}")
        # Presses gained 'done' (the owner's to-do). SQLite cannot change a CHECK, so the table is
        # copied into a new one, every row and id kept, in one transaction.
        psql = self.conn.execute("SELECT sql FROM sqlite_master WHERE name='presses'").fetchone()
        if psql and "'done'" not in psql[0]:
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("BEGIN")
            try:
                self.conn.execute("ALTER TABLE presses RENAME TO presses_old")
                self.conn.execute("DROP INDEX IF EXISTS presses_item")
                start = SCHEMA.index("CREATE TABLE IF NOT EXISTS presses(")
                self.conn.execute(SCHEMA[start:SCHEMA.index(");", start) + 2])
                self.conn.execute("INSERT INTO presses(id, item_id, action, text, until, ts)"
                                  " SELECT id, item_id, action, text, until, ts FROM presses_old")
                self.conn.execute("DROP TABLE presses_old")
                self.conn.execute("CREATE INDEX IF NOT EXISTS presses_item ON presses(item_id)")
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        scols = {r[1] for r in self.conn.execute("PRAGMA table_info(agent_spend)")}
        for col in ("tokens", "cache_read"):  # a second agent's own token figures per turn (owner item 698); each
            if scols and col not in scols:     # checked on its own, so a stop between the two heals on the next start
                self.conn.execute(f"ALTER TABLE agent_spend ADD COLUMN {col} INTEGER")
        # The review queue gained 'claude' (a second review by Claude Code, #187, owner item 692). As for presses:
        # copied into a new table, every row and id kept, in one transaction; the columns both share are copied.
        qsql = self.conn.execute("SELECT sql FROM sqlite_master WHERE name='review_queue'").fetchone()
        if qsql and "'claude'" not in qsql[0]:
            if self.conn.in_transaction:
                self.conn.commit()
            self.conn.execute("BEGIN IMMEDIATE")    # the write lock first: it waits for another writer (busy_timeout)
            try:
                qsql = self.conn.execute("SELECT sql FROM sqlite_master WHERE name='review_queue'").fetchone()
                if "'claude'" in qsql[0]:           # another process rebuilt it meanwhile
                    self.conn.execute("COMMIT")
                    qsql = None
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        if qsql and "'claude'" not in qsql[0]:
            try:
                old = [r[1] for r in self.conn.execute("PRAGMA table_info(review_queue)")]
                self.conn.execute("ALTER TABLE review_queue RENAME TO review_queue_old")
                start = SCHEMA.index("CREATE TABLE IF NOT EXISTS review_queue(")
                self.conn.execute(SCHEMA[start:SCHEMA.index(");", start) + 2])
                new = {r[1] for r in self.conn.execute("PRAGMA table_info(review_queue)")}
                both = ", ".join(c for c in old if c in new)
                self.conn.execute(f"INSERT INTO review_queue({both}) SELECT {both} FROM review_queue_old")
                if (self.conn.execute("SELECT COUNT(*) FROM review_queue").fetchone()[0]
                        != self.conn.execute("SELECT COUNT(*) FROM review_queue_old").fetchone()[0]):
                    raise RuntimeError("review_queue rebuild: row counts differ; nothing was changed")
                self.conn.execute("DROP TABLE review_queue_old")
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        for table in ("plans", "jobs"):         # the tier picked for a queued or timed start (tiers.py, #187)
            tcols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if tcols and "tier" not in tcols:
                # saved before tiers with nothing picked meant "no flag": keep it, or NULL (Auto) would start them on
                # a project's or role's tier set later. One transaction, so a crash never adds the column without it.
                if self.conn.in_transaction:
                    self.conn.commit()
                self.conn.execute("BEGIN IMMEDIATE")    # the write lock first, then look again: another process may
                try:                                     # have added it meanwhile
                    if "tier" not in {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}:
                        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN tier TEXT")
                        self.conn.execute(f"UPDATE {table} SET tier='default' WHERE COALESCE(model, '')=''"
                                          " AND COALESCE(effort, '')=''"
                                          + (" AND started_session_id IS NULL" if table == "plans" else " AND kind='launch'"))
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(import_state)")}
        if "last_msg" not in cols:
            self.conn.execute("ALTER TABLE import_state ADD COLUMN last_msg TEXT")
        # When the importer learns to read something new, every transcript is read again.
        # Turns are keyed by uuid, so a second read adds nothing twice.
        row = self.conn.execute("SELECT value FROM meta WHERE key='import_version'").fetchone()
        if row is None or row[0] != str(IMPORT_VERSION):
            self.conn.execute("DELETE FROM import_state")
            self.conn.execute("DELETE FROM token_days")
            self.conn.execute("INSERT INTO meta(key, value) VALUES ('import_version', ?)"
                              " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(IMPORT_VERSION),))

    def __enter__(self) -> sqlite3.Connection:
        self.lock.acquire()
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
        finally:
            self.lock.release()

    def query(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, params).fetchall()

    def close(self):
        with self.lock:
            self.conn.close()
