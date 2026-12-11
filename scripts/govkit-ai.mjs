#!/usr/bin/env node
/**
 * govkit-ai — which commits an AI agent helped write (govkit 0.20.0, #66).
 *
 * A commit is "AI touched" when one of its Co-authored-by trailers matches a marker in govkit.json
 * guardrails.agents.markers.trailers (default: Claude Code's "noreply@anthropic.com"). git matches
 * the trailer key without regard to case, so "Co-Authored-By" counts. Read with
 * `git log --format=%(trailers:...)`: the message body is never parsed.
 *
 * What the trailer says, and what it doesn't: "an agent helped with this commit", not which lines.
 * A person can remove it, and other agents mark commits in other ways: the marker list is a
 * setting. When the repo has Git AI notes (refs/notes/ai), each note's line counts are read too
 * (0.22.0): a note says which lines.
 *
 * Usage:
 *   node scripts/govkit-ai.mjs <range>          e.g. main..HEAD, v1.2.0..v1.3.0
 *   node scripts/govkit-ai.mjs <range> --json   for the evidence pack
 *
 * Node built-ins and git only; git runs without a shell.
 */

import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const DEFAULT_TRAILERS = ["noreply@anthropic.com"];

/** The marker list from govkit.json, or the default. */
export function markers(manifest) {
  const list = manifest?.guardrails?.agents?.markers?.trailers;
  return Array.isArray(list) && list.length ? list.map(String) : DEFAULT_TRAILERS;
}

/**
 * Each commit in the range, oldest first: { sha, subject, ai, signal, agents }.
 * signal is "trailer" when a marker matched, else "none". agents: the matching trailer values.
 */
export function aiMarkers(range, list = DEFAULT_TRAILERS, cwd = process.cwd()) {
  const SEP = "\x1f";
  const END = "\x1e";
  const out = execFileSync(
    "git",
    ["log", "--reverse", `--format=%H${SEP}%s${SEP}%(trailers:key=Co-authored-by,valueonly,separator=%x1d)${END}`, range],
    { cwd, encoding: "utf-8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: 64 * 1024 * 1024 },
  );
  const needles = list.map((m) => m.toLowerCase());
  return out
    .split(END)
    .map((r) => r.replace(/^\n/, ""))
    .filter((r) => r.trim())
    .map((r) => {
      const [sha, subject, trailers = ""] = r.split(SEP);
      const values = trailers.split("\x1d").map((v) => v.trim()).filter(Boolean);
      const hits = values.filter((v) => needles.some((n) => v.toLowerCase().includes(n)));
      return { sha, subject, ai: hits.length > 0, signal: hits.length ? "trailer" : "none", agents: hits };
    });
}

// ------------------------------------------------------------------ Git AI notes (0.22.0)

export const NOTES_REF = "refs/notes/ai";

/** How many lines a Git AI range names: "1-4,9,12-13" → 7. null when it isn't a range. */
export function countRange(text) {
  let n = 0;
  for (const part of String(text).split(",")) {
    const m = /^(\d+)(?:-(\d+))?$/.exec(part);
    if (!m) return null;
    const a = Number(m[1]);
    const b = m[2] === undefined ? a : Number(m[2]);
    if (a < 1 || b < a) return null;
    n += b - a + 1;
  }
  return n;
}

/**
 * A note in the Git AI authorship format v3 (spec: git-ai-project/git-ai, specs/git_ai_standard_v3.0.0.md).
 * Attestation part: a file path at column 0 (double-quoted when it has spaces), then
 * "  <key> <ranges>" lines; a line holding only "---"; then one JSON object.
 * Keys: s_…::t_… (an AI session) and a bare 7–16 hex hash (a legacy AI session) are AI lines;
 * h_… are a known human's lines. Lines no key names are untracked, and not counted here.
 * Only schema_version "authorship/3.*" is read; anything else is "unknown-format", never guessed.
 * Kept from the metadata: each session's agent_id.tool and agent_id.model. No prompt text.
 *
 * → { status: "ok", aiLines, humanLines, files: { path: { ai, human } }, agents: [{ tool, model }] }
 *   | { status: "malformed" | "unknown-format", reason }
 */
export function parseNoteV3(text) {
  const lines = String(text).replace(/\r\n/g, "\n").split("\n");
  const sep = lines.indexOf("---");
  if (sep < 0) return { status: "malformed", reason: "no line holding only ---" };
  let meta;
  try {
    meta = JSON.parse(lines.slice(sep + 1).join("\n"));
  } catch {
    return { status: "malformed", reason: "the metadata after --- isn't JSON" };
  }
  const version = String(meta?.schema_version ?? "");
  if (!version.startsWith("authorship/3.")) return { status: "unknown-format", reason: `schema_version ${JSON.stringify(version || null)}` };

  const files = {};
  let file = null;
  for (const line of lines.slice(0, sep)) {
    if (!line.trim()) continue;
    if (!line.startsWith(" ")) {
      file = line.startsWith('"') && line.endsWith('"') ? line.slice(1, -1) : line;
      files[file] = files[file] ?? { ai: 0, human: 0 };
      continue;
    }
    const m = /^ {2}(\S+) (\S+)$/.exec(line);
    const count = m ? countRange(m[2]) : null;
    if (!file || count === null) return { status: "malformed", reason: `can't read the line ${JSON.stringify(line)}` };
    const key = m[1];
    if (/^h_[0-9a-f]+$/i.test(key)) files[file].human += count;
    else if (/^s_[0-9a-f]+::t_[0-9a-f]+$/i.test(key) || /^[0-9a-f]{7,16}$/i.test(key)) files[file].ai += count;
    else return { status: "malformed", reason: `unknown key ${JSON.stringify(key)}` };
  }
  const records = [...Object.values(meta.sessions ?? {}), ...Object.values(meta.prompts ?? {})];
  const agents = [];
  for (const r of records) {
    const a = { tool: r?.agent_id?.tool ?? null, model: r?.agent_id?.model ?? null };
    if ((a.tool || a.model) && !agents.some((x) => x.tool === a.tool && x.model === a.model)) agents.push(a);
  }
  const sum = (k) => Object.values(files).reduce((n, f) => n + f[k], 0);
  return { status: "ok", aiLines: sum("ai"), humanLines: sum("human"), files, agents };
}

const gitOut = (args, cwd) => {
  try {
    return execFileSync("git", args, { cwd, encoding: "utf-8", stdio: ["ignore", "pipe", "ignore"] });
  } catch {
    return null;
  }
};

/** Whether the repo has Git AI notes locally. */
export const hasNotes = (cwd = process.cwd()) => gitOut(["rev-parse", "--verify", "-q", NOTES_REF], cwd) !== null;

/** A commit's Git AI note, or null. govkit only reads notes; it never writes refs/notes/ai. */
export const readNote = (sha, cwd = process.cwd()) => gitOut(["notes", `--ref=${NOTES_REF}`, "show", sha], cwd);

/**
 * The commits of a range, with the Git AI note's answer where there is one. A commit with a
 * readable note: signal "git-ai-notes", ai when it has AI lines (or an AI trailer). Without one,
 * the trailer's answer stands.
 */
export function withNotes(commits, cwd = process.cwd()) {
  if (!hasNotes(cwd)) return commits;
  return commits.map((c) => {
    const text = readNote(c.sha, cwd);
    if (text === null) return c;
    const note = parseNoteV3(text);
    if (note.status !== "ok") return { ...c, note: { status: note.status, reason: note.reason } };
    return {
      ...c,
      ai: note.aiLines > 0 || c.ai,
      signal: "git-ai-notes",
      note: { status: "ok", aiLines: note.aiLines, humanLines: note.humanLines, agents: note.agents },
    };
  });
}

/**
 * The same test on a commit message, for a commit read from the host instead of git (the
 * sensitive-path check, 0.21.0). Trailer lines only: `Co-authored-by: value`, key in any case.
 */
export function isAiMessage(message, list = DEFAULT_TRAILERS) {
  const needles = list.map((m) => m.toLowerCase());
  return String(message ?? "")
    .split("\n")
    .map((l) => /^co-authored-by:\s*(.+)$/i.exec(l.trim())?.[1])
    .filter(Boolean)
    .some((v) => needles.some((n) => v.toLowerCase().includes(n)));
}

const isMain =process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const args = process.argv.slice(2);
  const range = args.find((a) => !a.startsWith("--"));
  if (!range) {
    console.error("usage: node scripts/govkit-ai.mjs <range> [--json]");
    process.exit(2);
  }
  let manifest = null;
  try {
    manifest = JSON.parse(readFileSync("govkit.json", "utf-8"));
  } catch {
    // no govkit.json: the default markers
  }
  let commits;
  try {
    commits = withNotes(aiMarkers(range, markers(manifest)));
  } catch (e) {
    console.error(`govkit-ai: git log ${range} failed: ${String(e.stderr || e.message).trim()}`);
    process.exit(1);
  }
  if (args.includes("--json")) {
    console.log(JSON.stringify({ range, markers: markers(manifest), commits }, null, 2));
  } else {
    const ai = commits.filter((c) => c.ai).length;
    const noted = commits.filter((c) => c.signal === "git-ai-notes").length;
    console.log(`\n${range}: ${commits.length} commit(s), ${ai} marked as AI-assisted (signal: Co-authored-by trailer${noted ? `; Git AI notes on ${noted}` : ""})\n`);
    for (const c of commits) {
      const n = c.note?.status === "ok"
        ? `  [${c.note.aiLines} AI line(s), ${c.note.humanLines} human${c.note.agents.length ? `; ${c.note.agents.map((a) => [a.tool, a.model].filter(Boolean).join(" ")).join(", ")}` : ""}]`
        : c.note
          ? `  [Git AI note: ${c.note.status}, ${c.note.reason}]`
          : "";
      console.log(`  ${c.ai ? "🤖" : "  "} ${c.sha.slice(0, 9)} ${c.subject}${n}`);
    }
    console.log("");
  }
}
