#!/usr/bin/env node
/**
 * govkit-doctor — is this project actually conformant?
 *
 * WHY THIS EXISTS
 * ---------------
 * Every other guardrail answers a question about the CODE. This one answers a question about the
 * GUARDRAILS, and nothing else could.
 *
 * The failure it exists to catch: a project adopts govkit, govkit turns out not to ship some piece
 * yet, the project ends up less protected than before, and nobody notices for months because
 * nothing errors. Adopting a standard felt like a completion, so no one re-checked. That happened —
 * it is why this file exists.
 *
 * The manifest (govkit.json) is the DECLARED state. This compares it against what is actually on
 * disk. Every guardrail is then in exactly one of three states, and the third is the point:
 *
 *   OK       declared on, present
 *   SKIPPED  declared off, with a recorded reason  -> a decision
 *   MISSING  declared on, absent                   -> a finding
 *
 * A guardrail is never silently absent. It is either a decision or a finding.
 *
 * Dependency-free: Node built-ins only. No git (it reads .git/config directly), no network, no install step.
 *
 * Usage:
 *   node scripts/govkit-doctor.mjs           # report; exit 0 always
 *   node scripts/govkit-doctor.mjs --ci      # exit 1 if anything is MISSING
 *   node scripts/govkit-doctor.mjs config    # print the manifest as a readable table
 *   node scripts/govkit-doctor.mjs --json    # the result as JSON (0.24.0): the evidence pack reads it
 *
 * --json prints one object and nothing else, and never reads the network: { schema, govkitVersion,
 * ok, skipped: [{ name, reason }], missing: [{ name, items }], undecided, oldNames, agents }.
 */

import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, realpathSync, statSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, isAbsolute, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const MANIFEST = "govkit.json";
const JSON_OUT = process.argv.includes("--json");
const print = console.log.bind(console);
// --json: the report's lines are not printed; one JSON object is, at the end.
if (JSON_OUT) console.log = () => {};

/**
 * Why a govkit.json `paths` value may not be used, or null if it may. Values are confined to the
 * repo: an absolute path, one that climbs out with "..", or one that leaves through a symlinked
 * directory is refused (the upgrade, which writes there, refuses the same values).
 */
function confined(value) {
  if (typeof value !== "string" || value.trim() === "") return "is not a relative path";
  if (isAbsolute(value) || /^[a-zA-Z]:/.test(value) || value.startsWith("\\")) return "is absolute";
  const root = process.cwd();
  const inside = (base, target) => {
    const rel = relative(base, target);
    return rel === "" || (!rel.startsWith("..") && !isAbsolute(rel));
  };
  if (relative(root, resolve(root, value)) === "") return "is the repo root, not a file";
  if (!inside(root, resolve(root, value))) return "points outside the repo";
  let dir = resolve(root, value);
  while (!existsSync(dir) && dirname(dir) !== dir) dir = dirname(dir);
  if (!inside(realpathSync(root), realpathSync(dir))) return "points outside the repo through a symlink";
  return null;
}

const read = (p) => {
  try {
    return JSON.parse(readFileSync(p, "utf-8"));
  } catch {
    return null;
  }
};

const manifest = read(MANIFEST);

if (!manifest) {
  if (JSON_OUT) print(JSON.stringify({ schema: "govkit-doctor/1", error: `no ${MANIFEST}` }));
  console.log(`
❌ No ${MANIFEST} found.

   This project has not been scaffolded by govkit, or the manifest was deleted.
   Run /govkit-init to scaffold it, or /govkit-doctor via the skill to audit by
   inspection instead (it can infer state without a manifest).
`);
  process.exit(process.argv.includes("--ci") ? 1 : 0);
}

const pkg = read("package.json") ?? {};
const scripts = pkg.scripts ?? {};
const guardrails = Object.entries(manifest.guardrails ?? {});

/**
 * Where a finding's fix is documented: the guides of the release THIS doctor came from, so its
 * links match its own findings. Not the repo's govkitVersion: a repo that hasn't upgraded records
 * an old one (every 0.5.0 install says 0.4.0), and the plugin's newest doctor runs against it.
 *   - the plugin's copy (what /govkit-doctor runs) reads its own plugin.json;
 *   - the repo's copy reads govkit.json files["scripts/govkit-doctor.mjs"].version (the newest
 *     release in it, when record wrote a range);
 *   - anything else, or anything below 0.10.0 (the first release with docs/modules/), is v0.10.0.
 * MODULE_GUIDES lists the modules with a guide; a test keeps it equal to module.json's ids.
 */
const FIRST_GUIDES = "0.10.0";
const semverOf = (s) => String(s ?? "").match(/\d+\.\d+\.\d+/g)?.at(-1) ?? null;
const atLeast = (v, min) => {
  const [a, b] = [v, min].map((x) => x.split(".").map(Number));
  return a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
};
function doctorRelease() {
  try {
    const own = JSON.parse(readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../../../../.claude-plugin/plugin.json"), "utf-8"));
    if (own.name === "govkit" && semverOf(own.version)) return semverOf(own.version);
  } catch {
    // not running from the plugin: the repo's copy
  }
  return semverOf(manifest.files?.["scripts/govkit-doctor.mjs"]?.version);
}
const DOCTOR_RELEASE = doctorRelease();
const GUIDE_REF = `v${DOCTOR_RELEASE && atLeast(DOCTOR_RELEASE, FIRST_GUIDES) >= 0 ? DOCTOR_RELEASE : FIRST_GUIDES}`;
const guide = (path) => `https://github.com/techsilon-oss/govkit/blob/${GUIDE_REF}/${path}`;
const MODULE_GUIDES = ["trackers", "release-gate", "ci", "pre-push-hook", "doc-sync", "docs-sync-check", "versioning", "supabase-account", "tracker", "agents", "evidence-pack", "docs-kit"];
const fixLink = (name) => (MODULE_GUIDES.includes(name) ? `        fix: ${guide(`docs/modules/${name}.md#fix-a-finding`)}` : null);

// ------------------------------------------------------------------ config view

if (process.argv.includes("config")) {
  console.log(`\ngovkit ${manifest.govkitVersion ?? "?"} — declared configuration\n`);
  console.log(
    `  branches: working=${manifest.branches?.working ?? "?"}  release=${manifest.branches?.release ?? "?"}\n`,
  );
  for (const [name, g] of guardrails) {
    const mark = g.enabled ? "on " : "off";
    console.log(`  [${mark}] ${name.padEnd(18)} ${g.description ?? ""}`);
    if (!g.enabled && g.skippedReason) console.log(`        reason: ${g.skippedReason}`);
    if (g.vendoredFrom) console.log(`        vendored from ${g.vendoredFrom}@${g.vendoredVersion}`);
  }
  const ups = manifest.upstreams ?? {};
  const names = Object.keys(ups).filter((k) => !k.startsWith("$"));
  if (names.length) {
    console.log(`\n  Upstreams — fix a guardrail in the repo that OWNS it, not in the local copy:\n`);
    for (const n of names) {
      console.log(`    ${n.padEnd(18)} ${ups[n].url ?? ""}`);
      if (ups[n].owns) console.log(`    ${"".padEnd(18)} ${ups[n].owns}`);
      if (ups[n].vendoredHere) {
        console.log(`    ${"".padEnd(18)} vendored here as ${ups[n].vendoredHere} — do not patch locally`);
      }
    }
  }

  console.log(
    `\n  Change what is installed with /govkit-init --skip <name>, or by editing ${MANIFEST}\n` +
      `  and re-running /govkit-init. Turning one OFF requires a skippedReason — an unexplained\n` +
      `  gap is the thing this whole mechanism exists to prevent.\n`,
  );
  process.exit(0);
}

// ------------------------------------------------------------------ doctor view

const ok = [];
const skipped = [];
const missing = [];

const ADAPTERS = "scripts/govkit-adapters.mjs";
/** Where an owned file is, through govkit.json `paths` (a refused value counts as not there). */
const at = (f) => {
  const p = manifest.paths?.[f];
  return p === undefined ? f : confined(p) ? null : p;
};
function importsAdapters(f) {
  const p = at(f);
  try {
    return p !== null && /govkit-adapters\.mjs/.test(readFileSync(p, "utf-8"));
  } catch {
    return false;
  }
}
// Opt-in modules not decided yet: a notice, never a failure, so --ci stays green in every repo that
// upgraded before choosing (enabled: null, or no entry at all).
const OPT_IN = ["tracker", "agents", "evidence-pack"];
const undecided = OPT_IN.filter((n) => !manifest.guardrails?.[n] || manifest.guardrails[n].enabled === null);

for (const [name, g] of guardrails) {
  if (OPT_IN.includes(name) && g.enabled === null) continue; // listed in `undecided`
  if (!g.enabled) {
    skipped.push([name, g.skippedReason ?? "no reason recorded"]);
    continue;
  }

  // `paths` relocates an owned file (a repo that runs govkit's files from elsewhere); look there.
  // A value outside the repo is refused and reported, never followed (see confined()).
  const absent = (f) => {
    const p = manifest.paths?.[f];
    if (p === undefined) return existsSync(f) ? null : f;
    const why = confined(p);
    if (why) return `${f}: govkit.json paths value ${JSON.stringify(p)} ${why} (refused)`;
    return existsSync(p) ? null : `${f} (at ${p})`;
  };
  const absentFiles = (g.expects ?? []).map(absent).filter(Boolean);
  const absentScripts = (g.expectsScripts ?? []).filter((s) => !scripts[s]);
  // A lessons file, once named, must exist: /govkit-session close adds to it (#48). The handoff
  // archive may be absent: the first archive run creates it.
  if (name === "trackers" && typeof g.lessons === "string" && g.lessons.trim() && !existsSync(g.lessons)) {
    absentFiles.push(`${g.lessons} (guardrails.trackers.lessons)`);
  }
  // The tracker, once on, needs its decision register: the session and the report read it.
  if (name === "tracker" && !Number.isInteger(g.issues?.register)) {
    absentFiles.push("the decision register's issue number (guardrails.tracker.issues.register)");
  }
  // The status report, once on: its two files, a delivery govkit knows, and (for github-issue) the
  // issue it posts on. Secrets live in GitHub, which the doctor never contacts: it can't check them.
  if (name === "tracker" && g.report?.enabled === true) {
    for (const f of ["scripts/daily-report/report.mjs", ".github/workflows/govkit-daily-report.yml"]) {
      const a = absent(f);
      if (a) absentFiles.push(a);
    }
    const delivery = g.report.delivery ?? "github-issue";
    if (!["github-issue", "resend"].includes(delivery)) absentFiles.push(`a known delivery (tracker.report.delivery is "${delivery}")`);
    if (delivery === "github-issue" && !Number.isInteger(g.report.issue)) absentFiles.push("the status issue's number (guardrails.tracker.report.issue)");
  }

  // The agents module, once on (0.20.0, #66): its instruction file, and every declared `deny` rule
  // in the committed .claude/settings.json. Never settings.local.json: that one is personal.
  if (name === "agents") {
    const file = typeof g.instructionFile === "string" && g.instructionFile ? g.instructionFile : "CLAUDE.md";
    if (!existsSync(file)) absentFiles.push(`${file} (guardrails.agents.instructionFile)`);
    const deny = Array.isArray(g.deny) ? g.deny : [];
    if (deny.length) {
      const have = read(".claude/settings.json")?.permissions?.deny ?? [];
      for (const rule of deny) if (!have.includes(rule)) absentFiles.push(`.claude/settings.json permissions.deny entry ${JSON.stringify(rule)}`);
    }
    // The sensitive-path PR check (0.21.0): its runner, workflow and rules, and what the runner imports.
    if (g.sensitivePaths === true) {
      for (const f of ["scripts/govkit-sensitive.mjs", ".github/workflows/govkit-sensitive-paths.yml", ADAPTERS, "scripts/sensitive-paths.json"]) {
        const a = absent(f);
        if (a) absentFiles.push(a);
      }
    }
  }

  // A script from 0.14.0 on imports the adapters next to it (#64); without them it fails at once.
  // Asked only of a script that imports them, so a repo still on older scripts gets no finding.
  const needsAdapters = { "docs-sync-check": "scripts/docs-sync-check.mjs", tracker: g.report?.enabled === true ? "scripts/daily-report/report.mjs" : null }[name];
  if (needsAdapters && importsAdapters(needsAdapters)) {
    const a = absent(ADAPTERS);
    if (a) absentFiles.push(`${a} (${needsAdapters} imports it)`);
  }

  if (absentFiles.length === 0 && absentScripts.length === 0) {
    ok.push(name);
  } else {
    missing.push([name, [...absentFiles, ...absentScripts.map((s) => `package.json script "${s}"`)]]);
  }
}

console.log(`\ngovkit-doctor — ${manifest.govkitVersion ?? "?"}\n`);

for (const name of ok) console.log(`  ✅ ${name}`);

for (const [name, reason] of skipped) {
  console.log(`  ⏭️  ${name} — skipped: ${reason}`);
  // A skip with no reason reads as an oversight; the guide's Undo/Fix sections say what to record.
  if (reason === "no reason recorded" && fixLink(name)) console.log(fixLink(name));
}

for (const [name, items] of missing) {
  console.log(`  ❌ ${name} — declared on, but not installed:`);
  for (const i of items) console.log(`        missing ${i}`);
  if (fixLink(name)) console.log(fixLink(name));
}

for (const name of undecided) {
  console.log(`  ℹ️  ${name} — not decided (opt-in): run /govkit-init ${name} to turn it on or record "no"`);
  if (fixLink(name)) console.log(fixLink(name));
}

// Where the code lives and where the work is recorded (DEC-008, #64). GitHub when not set. The
// known values come from the adapters next to this script; an older copy without them checks
// nothing here rather than guess.
let adapterSettings = null;
try {
  const { settings, describeProblem } = await import(new URL("./govkit-adapters.mjs", import.meta.url).href);
  adapterSettings = { ...settings(manifest), describeProblem };
} catch {
  // no adapters next to the doctor: a repo on scripts older than 0.14.0
}
if (adapterSettings && (manifest.host !== undefined || manifest.tracker !== undefined || adapterSettings.problems.length)) {
  console.log(`  🔌 host: ${adapterSettings.host} · tracker: ${adapterSettings.tracker}`);
  for (const p of adapterSettings.problems) {
    console.log(`        ${p.kind === "unknown" ? "❌" : "⚠️ "} ${adapterSettings.describeProblem(p)}`);
    if (p.kind === "unknown") missing.push([p.setting, [`a known value for govkit.json "${p.setting}"`]]);
  }
}

// Git AI notes lost at merge (0.22.0, #66): a squash or rebase merge on the host writes new commits
// without notes, unless Git AI's CI step rewrites them. Advisory; asked only with the agents module
// on and refs/notes/ai present here. An unknown answer (no gh, no sign-in) says nothing.
if (manifest.guardrails?.agents?.enabled === true && adapterSettings && !JSON_OUT) {
  let notes = false;
  try {
    execFileSync("git", ["rev-parse", "--verify", "-q", "refs/notes/ai"], { stdio: "ignore" });
    notes = true;
  } catch {
    // no Git AI notes in this clone
  }
  if (notes) {
    try {
      const { localHost } = await import(new URL("./govkit-adapters.mjs", import.meta.url).href);
      const m = localHost(adapterSettings).mergeSettings?.();
      if (m && typeof m === "object" && !m.unsupported && (m.squash || m.rebase)) {
        const ways = [m.squash && "squash", m.rebase && "rebase"].filter(Boolean).join(" and ");
        console.log(`  ⚠️  This repo has Git AI notes, and the host allows ${ways} merges: those write new commits without notes,`);
        console.log("        so the line record is lost at merge unless Git AI's CI step rewrites the notes. (advisory)");
        console.log(`        ${guide("docs/modules/agents.md#git-ai-notes")}\n`);
      }
    } catch {
      // adapters too old for mergeSettings: nothing to say
    }
  }
}

console.log(
  `\n  ${ok.length} ok · ${skipped.length} skipped by decision · ${missing.length} missing` +
    `${undecided.length ? ` · ${undecided.length} not decided` : ""}\n`,
);

if (missing.length > 0) {
  console.log(
    `  Re-run /govkit-init to install what is missing, or if a gap is deliberate, set\n` +
      `  enabled:false with a skippedReason in ${MANIFEST} so it reads as a decision.\n`,
  );
}

// A guardrail present on disk but absent from the manifest is worth surfacing too — it usually
// means a hand-installed copy that govkit-init will not maintain, which is how forks start.
const known = new Set(guardrails.map(([n]) => n));
const strays = [];
if (existsSync(".githooks/pre-push") && !known.has("pre-push-hook")) strays.push(".githooks/pre-push");
if (existsSync("scripts/govkit-docsync.mjs") && !known.has("doc-sync")) strays.push("scripts/govkit-docsync.mjs");
if (strays.length) {
  console.log(`  ⚠️  Installed but not in the manifest — govkit will not maintain these:`);
  for (const s of strays) console.log(`        ${s}`);
  console.log("");
}

// ------------------------------------------------------------------ standards (0.17.0, #61)

/**
 * Which standards apply: govkit's default (docs/STANDARDS.md, owned) and the house standard that
 * govkit.json standards.house names, a file in the repo or an https:// link (never fetched).
 * Advisory only: a missing file or a bad value is reported with its fix and never fails --ci, so no
 * repo's CI turns red because a govkit release came out.
 */
function standardsReport(m) {
  if (m.guardrails?.trackers?.enabled === false) return [];
  const [exists, refuse] = [existsSync, confined];
  const lines = [];
  const base = at("docs/STANDARDS.md");
  const house = m.standards?.house;
  let houseText = null;
  const problems = [];
  if (house === undefined || house === null || house === "") houseText = null;
  else if (typeof house !== "string") problems.push(`standards.house must be a path or an https:// link, not ${JSON.stringify(house)}`);
  else if (/^https:\/\//i.test(house)) houseText = `${house} (a link: not checked)`;
  else if (/^[a-z]+:\/\//i.test(house)) problems.push(`standards.house "${house}" must be a file in the repo or an https:// link`);
  else if (refuse(house)) problems.push(`standards.house "${house}" ${refuse(house)}`);
  else if (!exists(house)) problems.push(`standards.house names ${house}, which does not exist`);
  else houseText = house;
  const hasBase = base !== null && exists(base);
  lines.push(`  📏 standards: ${hasBase ? `govkit default (${base})` : "govkit default (missing)"}${houseText ? ` + house: ${houseText}` : ""}`);
  if (!hasBase) problems.unshift("docs/STANDARDS.md is missing: /govkit-init --upgrade adds it");
  for (const p of problems) lines.push(`        ⚠️  ${p}`);
  if (problems.length) lines.push(`        fix: ${guide("docs/modules/trackers.md#the-working-standard-and-a-house-standard")}`);
  return lines;
}
const standardsLines = standardsReport(manifest);
if (standardsLines.length) console.log(`${standardsLines.join("\n")}\n`);

// ------------------------------------------------------------------ agents (0.20.0, #66)

/**
 * Two advisory checks; neither ever fails --ci.
 * 1. One instruction file: Claude Code reads AGENTS.md only when CLAUDE.md imports it (@AGENTS.md)
 *    or there is no CLAUDE.md. Both files and no import gives Claude half its rules, silently. Runs
 *    in every repo, because that failure is silent.
 * 2. Tokens, when the agents module is on: where a personal token is used or written. The doctor
 *    sees only the repo: never a secret's value or expiry. A literal token is named by file and line
 *    only; its value is never printed.
 */
if (existsSync("AGENTS.md") && existsSync("CLAUDE.md") && !/^\s*@AGENTS\.md\s*$/m.test(readFileSync("CLAUDE.md", "utf-8"))) {
  console.log("  ⚠️  AGENTS.md and CLAUDE.md both exist, and CLAUDE.md doesn't import AGENTS.md: Claude Code reads only CLAUDE.md.");
  console.log("        fix: add a line with only `@AGENTS.md` to CLAUDE.md");
  console.log(`        ${guide("docs/modules/agents.md#one-instruction-file")}\n`);
}

const agents = manifest.guardrails?.agents;
const agentsReport = { enabled: agents?.enabled ?? null, instructionFile: null, tokens: [] };
if (agents?.enabled === true) {
  const file = typeof agents.instructionFile === "string" && agents.instructionFile ? agents.instructionFile : "CLAUDE.md";
  const text = existsSync(file) ? readFileSync(file, "utf-8") : null;
  agentsReport.instructionFile = {
    path: file,
    sha256: text === null ? null : createHash("sha256").update(text.replace(/\r\n/g, "\n")).digest("hex"),
    importsAgentsMd: text === null ? null : /^\s*@AGENTS\.md\s*$/m.test(text),
  };
  agentsReport.deny = { declared: Array.isArray(agents.deny) ? agents.deny : [], set: read(".claude/settings.json")?.permissions?.deny ?? [] };
  const names = (agents.tokens?.secretNames ?? ["PAT", "PERSONAL", "GH_TOKEN", "GITHUB_PAT"]).map((n) => String(n).toUpperCase());
  // Whole parts of the name: "PAT" matches GH_PAT and PAT_RELEASE, never DEPLOY_PATH. A name with
  // an underscore (GH_TOKEN) matches as a run of parts.
  const personal = (name) => {
    const up = String(name).toUpperCase();
    if (up === "GITHUB_TOKEN") return false;
    const parts = up.split("_");
    return names.some((n) => (n.includes("_") ? `_${up}_`.includes(`_${n}_`) : parts.includes(n)));
  };
  const LITERAL = /\b(ghp_[A-Za-z0-9]{30,}|gho_[A-Za-z0-9]{30,}|ghs_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|glpat-[A-Za-z0-9_-]{20,}|xox[abp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b/;
  const accepted = (agents.tokens?.accepted ?? []).filter((a) => a && typeof a.at === "string");
  const acceptedFor = (file, line) => accepted.find((a) => a.at === file || a.at === `${file}:${line}`);
  const findings = [];
  const add = (file, line, what, fix) => findings.push({ file, line, what, fix, ok: acceptedFor(file, line) });

  for (const f of filesUnder(".github/workflows").filter((p) => /\.ya?ml$/i.test(p))) {
    const lines = readFileSync(f, "utf-8").split("\n");
    if (!lines.some((l) => /^permissions\s*:/.test(l))) {
      add(f, 1, "no top-level permissions: block, so GITHUB_TOKEN gets the repo's default", "set the least it needs, for example `permissions: { contents: read }`");
    }
    lines.forEach((l, i) => {
      for (const m of l.matchAll(/\bsecrets\.([A-Za-z0-9_]+)/g)) {
        if (personal(m[1])) add(f, i + 1, `secret ${m[1]} looks like a personal access token`, "use GITHUB_TOKEN with the least permissions:, or a GitHub App token; if a person's token is needed, a fine-grained one with an expiry");
      }
      if (LITERAL.test(l)) add(f, i + 1, "a token is written in the file", "rotate it now, then use a secret");
    });
  }
  for (const f of [".mcp.json", ".claude/settings.json"].filter((p) => existsSync(p))) {
    readFileSync(f, "utf-8")
      .split("\n")
      .forEach((l, i) => {
        if (LITERAL.test(l)) add(f, i + 1, "a token is written in the file", "rotate it now, then read it from the environment");
        for (const m of l.matchAll(/"([A-Za-z0-9_]+)"\s*:/g)) {
          if (personal(m[1]) && /TOKEN|PAT|KEY/i.test(m[1])) add(f, i + 1, `${m[1]} names a personal token`, "prefer the user's own short-lived sign-in (gh auth) over a stored token");
        }
      });
  }
  for (const [key, value] of Object.entries(scripts)) {
    for (const m of String(value).matchAll(/\$\{?([A-Z][A-Z0-9_]*)/g)) {
      if (personal(m[1])) add("package.json", 0, `script "${key}" reads ${m[1]}, which looks like a personal token`, "use a short-lived sign-in or a GitHub App token");
    }
  }
  agentsReport.tokens = findings.map((x) => ({ file: x.file, line: x.line || null, what: x.what, accepted: x.ok ? x.ok.reason ?? "(no reason)" : null }));
  const open = findings.filter((x) => !x.ok);
  const kept = findings.filter((x) => x.ok);
  if (findings.length) {
    console.log(`  🔑 tokens — ${open.length} to look at${kept.length ? `, ${kept.length} accepted` : ""} (advisory: never fails --ci)`);
    for (const x of open) console.log(`        ${x.file}${x.line ? `:${x.line}` : ""}  ${x.what}\n          → ${x.fix}`);
    for (const x of kept) console.log(`        ✓ ${x.file}${x.line ? `:${x.line}` : ""}  accepted: ${x.ok.reason ?? "(no reason)"}`);
    console.log(`        ${guide("docs/modules/agents.md#tokens")}\n`);
  }
}

// The repo behind this doctor's release (0.18.0, #82). The plugin's doctor is the installed
// govkit, so this says the repo's files are older than what is installed. Advisory: never --ci.
const repoRelease = semverOf(manifest.govkitVersion);
if (repoRelease && DOCTOR_RELEASE && atLeast(repoRelease, DOCTOR_RELEASE) < 0 && manifest.updates?.notice !== false) {
  console.log(`  ⬆️  This repo's govkit files are from ${repoRelease}; this doctor is govkit ${DOCTOR_RELEASE}. Run /govkit-init --upgrade.`);
  console.log(`        what changed: ${guide("CHANGELOG.md")}\n`);
}

// ------------------------------------------------------------------ docs-kit (optional, #49)

/**
 * docs-kit owns the docs layout (https://github.com/techsilon-oss/docs-kit). With docs-kit.json at
 * the repo root, the doctor says so and which version the repo has. It never runs `docs-kit check`:
 * that is the repo's code. /govkit-doctor runs it after this, through the normal permission prompt.
 * A docs-kit result never fails --ci; the check belongs in the repo's own tests. Without
 * docs-kit.json, or with guardrails["docs-kit"].enabled false, nothing is printed.
 */
if (existsSync("docs-kit.json") && manifest.guardrails?.["docs-kit"]?.enabled !== false) {
  const installed = read("node_modules/docs-kit/package.json")?.version;
  const spec = pkg.devDependencies?.["docs-kit"] ?? pkg.dependencies?.["docs-kit"];
  if (installed) {
    console.log(`  📚 docs-kit — configured (docs-kit.json), version ${installed}`);
    console.log("        layout check: npx --no-install docs-kit check (docs-kit's own; the doctor doesn't run it)");
  } else {
    console.log(`  📚 docs-kit — configured (docs-kit.json), but not installed${spec ? ` (package.json asks for ${spec}: run npm install)` : " (not in package.json)"}`);
    if (fixLink("docs-kit")) console.log(fixLink("docs-kit"));
  }
  console.log("");
}

// ------------------------------------------------------------------ project steps (.govkit/session.md)

/**
 * A repo's own steps for /govkit-session. Listed so the difference from the standard is visible,
 * with every command spelled out, and whether this machine has trusted the file: until it has,
 * /govkit-session uses none of it. (Parsing matches project-steps.mjs: a sh/bash/shell fence is a
 * command, anything else under a point is a text step.)
 */
const SESSION_FILE = ".govkit/session.md";
const SESSION_POINTS = ["On start", "Before work", "Before commit", "Before release", "On close"];
if (existsSync(SESSION_FILE)) {
  const text = readFileSync(SESSION_FILE, "utf-8").replace(/\r\n/g, "\n");
  const points = Object.fromEntries(SESSION_POINTS.map((p) => [p, { text: 0, commands: [] }]));
  const unknown = [];
  let at = null;
  let inPara = false;
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const h = /^##\s+(.+?)\s*$/.exec(lines[i]);
    if (h) {
      at = SESSION_POINTS.find((p) => p.toLowerCase() === h[1].toLowerCase()) ?? null;
      if (!at) unknown.push(h[1]);
      inPara = false;
      continue;
    }
    const fence = /^```\s*(\w*)\s*$/.exec(lines[i]);
    if (fence) {
      const body = [];
      for (i++; i < lines.length && !/^```\s*$/.test(lines[i]); i++) body.push(lines[i]);
      if (at && ["sh", "bash", "shell"].includes(fence[1].toLowerCase())) points[at].commands.push(body.join(" ; ").trim());
      else if (at) points[at].text++;
      inPara = false;
      continue;
    }
    if (/^\s*$/.test(lines[i]) || /^#\s/.test(lines[i])) {
      inPara = false;
      continue;
    }
    const item = /^\s*(?:[-*]|\d+\.)\s+/.test(lines[i]);
    if (at && (item || !inPara)) points[at].text++;
    inPara = true;
  }
  let trusted = "not trusted on this machine (/govkit-session uses none of it until the user trusts it)";
  try {
    const record = JSON.parse(readFileSync(".git/govkit/session-trust.json", "utf-8"));
    const sha = createHash("sha256").update(text).digest("hex");
    trusted = record.sha256 === sha ? `trusted on this machine (${record.trustedAt})` : "CHANGED since it was trusted on this machine: not used until trusted again";
  } catch {
    // no record, or .git is elsewhere (worktree): reported as not trusted
  }
  console.log(`  🧩 Project steps for /govkit-session, from ${SESSION_FILE}: ${trusted}`);
  if (!trusted.startsWith("trusted")) console.log(`        how trust works: ${guide("docs/EXTENDING.md#trust-why-the-file-must-be-approved-first")}`);
  for (const p of SESSION_POINTS) {
    const { text: t, commands } = points[p];
    console.log(`        ${p.padEnd(14)} ${t + commands.length} step(s), ${commands.length} command(s)`);
    for (const c of commands) console.log(`          $ ${c}`);
  }
  if (unknown.length) console.log(`        unknown sections, ignored: ${unknown.join(", ")}`);
  console.log("");
}

// ------------------------------------------------------------------ old names (renamed in 0.8.0)

/**
 * govkit 0.8.0 renamed /sdlc -> /govkit-session, /sdlc-docs -> /govkit-docsync, the runner
 * scripts/sdlc-docs.mjs -> scripts/govkit-docsync.mjs, its workflow file, and the sdlc-docs:* npm
 * scripts -> docsync:*. 0.16.0 removed the old names (#29). Listed here with file and line so a
 * repo can fix its own docs and CI.
 *
 * Two kinds. govkit-only names (the scripts, the runner, the workflow file) are always listed. The
 * skill names /sdlc and /sdlc-docs are listed only when the repo has no skill of its own by that
 * name (.claude/skills/<name>/): a project with its own /sdlc is why govkit renamed, and its
 * mentions are correct. govkit.json `oldNames.ignore` takes "path" (glob) or "path:line" entries.
 */
const GOVKIT_ONLY = [
  [/\bsdlc-docs:(audit|gate|report)\b/, "sdlc-docs:* npm script (now docsync:*)"],
  [/scripts\/sdlc-docs\.mjs/, "scripts/sdlc-docs.mjs (now scripts/govkit-docsync.mjs)"],
  [/\bsdlc-docs\.yml\b/, "sdlc-docs.yml (now govkit-docsync.yml)"],
];
const SKILL_NAMES = [
  ["sdlc-docs", /(^|[^\w/.-])\/sdlc-docs\b/, "/sdlc-docs (now /govkit-docsync)"],
  ["sdlc", /(^|[^\w/.-])\/sdlc\b(?!-)/, "/sdlc (now /govkit-session)"],
];

function hooksPath() {
  try {
    return readFileSync(".git/config", "utf-8").match(/^\s*hookspath\s*=\s*(.+?)\s*$/im)?.[1] ?? null;
  } catch {
    return null; // a worktree or submodule keeps .git elsewhere; .githooks/ is scanned regardless
  }
}

function filesUnder(dir) {
  if (!existsSync(dir)) return [];
  if (!statSync(dir).isDirectory()) return [dir];
  return readdirSync(dir).flatMap((name) => (name === ".git" || name === "node_modules" ? [] : filesUnder(`${dir}/${name}`)));
}

const globRe = (g) => new RegExp(`^${g.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*\*/g, "\0").replace(/\*/g, "[^/]*").replace(/\0/g, ".*")}$`);
const ignore = (manifest.oldNames?.ignore ?? []).map((e) => {
  const m = /^(.*):(\d+)$/.exec(e);
  return m ? { re: globRe(m[1]), line: Number(m[2]) } : { re: globRe(e), line: null };
});
const ignored = (file, line) => ignore.some((i) => i.re.test(file) && (i.line === null || i.line === line));

const scanned = [...new Set(["CLAUDE.md", "docs", ".github", ".githooks", hooksPath()].filter(Boolean).flatMap(filesUnder))]
  .filter((f) => !/(^|\/)CHANGELOG\.md$/.test(f) && statSync(f).size < 1_000_000);
const ownSkill = (name) => existsSync(`.claude/skills/${name}`);
const oldNames = [];
for (const file of scanned) {
  const lines = readFileSync(file, "utf-8").split("\n");
  lines.forEach((text, i) => {
    const hits = GOVKIT_ONLY.filter(([re]) => re.test(text)).map(([, what]) => ({ what, govkitOnly: true }));
    for (const [name, re, what] of SKILL_NAMES) if (!ownSkill(name) && re.test(text)) hits.push({ what, govkitOnly: false });
    for (const h of hits) if (!ignored(file, i + 1)) oldNames.push({ file, line: i + 1, ...h });
  });
}
// A package.json script whose value runs an old name breaks when run. Its line, for the report.
const pkgText = existsSync("package.json") ? readFileSync("package.json", "utf-8") : "";
for (const [key, value] of Object.entries(pkg.scripts ?? {})) {
  if (typeof value !== "string") continue;
  for (const [re, what] of GOVKIT_ONLY) {
    if (!re.test(value)) continue;
    const line = pkgText.split("\n").findIndex((l) => l.includes(JSON.stringify(key))) + 1;
    if (!ignored("package.json", line)) oldNames.push({ file: "package.json", line, what: `${what}, run by "${key}"`, govkitOnly: true });
  }
}
// 0.16.0 removed the aliases (#29). A govkit-only name where something runs it (a workflow, a git
// hook, a package.json script) now fails: it no longer works. In a doc it is only a warning, and
// so is /sdlc or /sdlc-docs anywhere: the name may be the project's own.
const runs = (o) => o.govkitOnly && (o.file === "package.json" || /^\.git(hub|hooks)\//.test(o.file) || o.file.startsWith(`${hooksPath()}/`));
const broken = oldNames.filter(runs);
if (oldNames.length) {
  console.log(`  ⚠️  Old names, renamed in govkit 0.8.0 (their aliases were removed in 0.16.0):`);
  for (const o of oldNames) console.log(`        ${runs(o) ? "❌" : "  "} ${o.file}:${o.line}  ${o.what}`);
  console.log(`        fix: ${guide("docs/UPGRADING.md#015--016")}`);
  console.log(
    `\n  /govkit-init --upgrade moves the files and scripts; fix the rest by hand. To keep a\n` +
      `  reference on purpose, add "path" or "path:line" to oldNames.ignore in ${MANIFEST}.\n`,
  );
  if (broken.length) console.log(`  ❌ ${broken.length} of them would run a name that no longer exists: --ci fails on these.\n`);
}

if (JSON_OUT) {
  print(
    JSON.stringify({
      schema: "govkit-doctor/1",
      govkitVersion: manifest.govkitVersion ?? null,
      doctorRelease: DOCTOR_RELEASE ?? null,
      ok,
      skipped: skipped.map(([name, reason]) => ({ name, reason })),
      missing: missing.map(([name, items]) => ({ name, items })),
      undecided,
      oldNames: oldNames.map((o) => ({ file: o.file, line: o.line, what: o.what, breaks: runs(o) })),
      agents: agentsReport,
    }),
  );
}
process.exit(process.argv.includes("--ci") && (missing.length > 0 || broken.length > 0) ? 1 : 0);
