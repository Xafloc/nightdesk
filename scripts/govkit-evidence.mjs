#!/usr/bin/env node
/**
 * govkit-evidence — the audit evidence pack for one release (govkit 0.23.0, #67).
 *
 * For a release tag, one JSON file (the record) and one Markdown file made from it (for people)
 * that answer an auditor's change-management questions: what changed and through which pull
 * requests, who approved each one and whether that was someone other than the author, which
 * checks ran, whether the doc-sync gate and the local release gate passed, which work items each
 * change traces to, and which commits an AI agent helped write. Exceptions come first.
 *
 * The pack says which control each item **supports**, never that a control is met: the auditor
 * decides. The mapping is a data file (guardrails.evidence-pack.controls), so a team can use its
 * auditor's mapping instead of govkit's.
 *
 * Anything that couldn't be read is listed as unknown and as an exception, never as a pass.
 *
 * Usage:
 *   node scripts/govkit-evidence.mjs                    the latest v* tag
 *   node scripts/govkit-evidence.mjs --release v1.4.0
 *   node scripts/govkit-evidence.mjs --release v1.4.0 --check   print the exceptions; exit 1 if any
 *   --no-doctor   leave out govkit's checks on the released code (E14, E15)
 *
 * 0.24.0 adds: tag and branch protection (E2, E3), the sensitive-path results (E11, with
 * govkit-sensitive.mjs when the tag has scripts/sensitive-paths.json), decisions recorded (E13),
 * and the release's own doctor run with --json on a temporary worktree of the tag (E14, E15).
 *
 * Locally it reads GitHub with your gh login; in CI with GITHUB_TOKEN and GITHUB_REPOSITORY.
 * It writes files under guardrails.evidence-pack.dir (default evidence/, ignored by git) and
 * never posts, comments or changes a setting. Node built-ins and git; GitHub only through
 * govkit-adapters.mjs (DEC-008).
 */

import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { evidenceSource, localGithubIdentity, makeGithubApi, settings } from "./govkit-adapters.mjs";
import { aiMarkers, markers, withNotes } from "./govkit-ai.mjs";

export const SCHEMA = "govkit-evidence/1";
export const DEFAULT_CONTROLS = "scripts/evidence-controls.json";
export const DEFAULT_DIR = "evidence";

/** The items a pack holds, by the design note's numbers (docs/design/audit-evidence-pack.md). */
export const ITEMS = {
  E1: "Release identity",
  E2: "Release tags can't be moved or deleted",
  E3: "Protection of the release branch",
  E4: "A pull request for each change",
  E5: "Approval by someone other than the author",
  E6: "Checks at the merged commit",
  E7: "Doc-sync result",
  E8: "Local release gate, when CI couldn't run",
  E9: "Linked work items",
  E10: "AI-assisted commits",
  E11: "Sensitive-path review",
  E12: "Commits that came through no pull request",
  E13: "Decisions recorded",
  E14: "govkit's checks on the released code",
  E15: "Agent rules and personal tokens",
};

/** Limits every pack states in its header. */
export const LIMITS = [
  "Tag and branch protection are the settings when the pack was made, not at each merge: the host keeps no history of them that govkit can read.",
  "On a private repo, whether the host enforces branch protection depends on the plan, which the pack can't read.",
  "govkit's checks on the released code (E14, E15) are the doctor of that release, run on a copy of the tag; a release made before govkit 0.24.0 has no doctor that can report them.",
  "Sensitive-path results (E11) apply the rules as they were at the tag to each pull request's reviews as they are now.",
  "The doc-sync override (COMPLIANCE_DOC_REVIEWED=true) leaves no record, so the pack can't show it was used.",
  "AI assistance is known from the Co-authored-by trailer, or from Git AI notes when the repo has them. A removed trailer can't be seen.",
  "This pack shows evidence that may support a control. Whether a control is met is the auditor's decision.",
];

// ------------------------------------------------------------------ git

const git = (args, cwd) => execFileSync("git", args, { cwd, encoding: "utf-8", stdio: ["ignore", "pipe", "pipe"] }).trim();
const gitOrNull = (args, cwd) => {
  try {
    return git(args, cwd);
  } catch {
    return null;
  }
};

/** The newest v* tag reachable from HEAD, or null. */
export const latestTag = (cwd) => gitOrNull(["describe", "--tags", "--abbrev=0", "--match", "v*", "HEAD"], cwd);

/**
 * E1 and the range: the tag, its commit and date, the previous v* tag, and the commits between
 * them on the first-parent line (one per merged change on a squash or merge-commit flow).
 */
export function gitRelease(tag, cwd = process.cwd()) {
  const sha = gitOrNull(["rev-list", "-n", "1", tag], cwd);
  if (!sha) throw new Error(`there is no tag ${tag}`);
  const previousTag = gitOrNull(["describe", "--tags", "--abbrev=0", "--match", "v*", `${tag}^`], cwd);
  const taggedAt = git(["for-each-ref", `refs/tags/${tag}`, "--format=%(creatordate:iso-strict)"], cwd) || null;
  const range = previousTag ? `${previousTag}..${tag}` : tag;
  const out = git(["log", "--first-parent", "--format=%H%x1f%s%x1f%cI", range], cwd);
  const commits = out
    ? out.split("\n").map((l) => {
        const [csha, subject, date] = l.split("\x1f");
        return { sha: csha, subject, date };
      })
    : [];
  const previousTaggedAt = previousTag ? git(["for-each-ref", `refs/tags/${previousTag}`, "--format=%(creatordate:iso-strict)"], cwd) || null : null;
  return { tag, version: tag.replace(/^v/, ""), sha, taggedAt, previousTag, previousTaggedAt, range, commits };
}

/** A file's text at a ref, or null when it isn't there. */
export const fileAt = (ref, path, cwd) => gitOrNull(["show", `${ref}:${path}`], cwd);

/**
 * E14, E15: the doctor of the release, run with --json on a temporary worktree of the tag, so the
 * result is the tagged state and not today's working tree. → the doctor's object, or { error }.
 */
export function doctorAtTag(tag, cwd = process.cwd()) {
  const manifestText = fileAt(tag, "govkit.json", cwd);
  if (!manifestText) return { error: `${tag} has no govkit.json` };
  let doctor = "scripts/govkit-doctor.mjs";
  try {
    const p = JSON.parse(manifestText).paths?.[doctor];
    if (typeof p === "string" && p && !p.includes("..") && !/^([a-zA-Z]:|[\\/])/.test(p)) doctor = p;
  } catch {
    return { error: `${tag}'s govkit.json isn't valid JSON` };
  }
  const dir = mkdtempSync(join(tmpdir(), "govkit-evidence-"));
  try {
    git(["worktree", "add", "--detach", "--quiet", dir, tag], cwd);
    if (!existsSync(join(dir, doctor))) return { error: `${tag} has no ${doctor}` };
    let out;
    try {
      out = execFileSync(process.execPath, [doctor, "--json"], { cwd: dir, encoding: "utf-8", stdio: ["ignore", "pipe", "pipe"] });
    } catch (e) {
      out = e.stdout ?? ""; // --ci isn't passed, but a doctor that exits non-zero still printed its result
    }
    try {
      const j = JSON.parse(out.trim());
      return j.error ? { error: `the doctor at ${tag}: ${j.error}` } : j;
    } catch {
      return { error: `the doctor at ${tag} can't report as JSON (it is older than govkit 0.24.0)` };
    }
  } catch (e) {
    return { error: `a copy of ${tag} for the doctor (${String(e.message).split("\n")[0]})` };
  } finally {
    gitOrNull(["worktree", "remove", "--force", dir], cwd);
    rmSync(dir, { recursive: true, force: true });
  }
}

/** The DEC-### entries in a hub's text: Map id → { id, title, text }. */
export function hubDecisions(text) {
  const out = new Map();
  const lines = String(text ?? "").replace(/\r\n/g, "\n").split("\n");
  let cur = null;
  for (const l of lines) {
    const m = /^###\s+(DEC-\d+)\s*[:—-]\s*(.*)$/.exec(l);
    if (m) {
      cur = { id: m[1], title: m[2].trim(), lines: [] };
      out.set(cur.id, cur);
      continue;
    }
    if (/^#{1,3}\s/.test(l)) cur = null;
    else if (cur) cur.lines.push(l);
  }
  for (const d of out.values()) {
    d.text = d.lines.join("\n").trim();
    delete d.lines;
  }
  return out;
}

/** E13: decisions added or changed between two versions of the hub. */
export function decisionsChanged(before, after) {
  const a = hubDecisions(before);
  const out = [];
  for (const d of hubDecisions(after).values()) {
    const old = a.get(d.id);
    if (!old) out.push({ id: d.id, title: d.title, change: "added" });
    else if (old.text !== d.text || old.title !== d.title) out.push({ id: d.id, title: d.title, change: "changed" });
  }
  return out;
}

/** E2, E3: the settings' exceptions, in plain words. */
export function settingsExceptions({ tags, branch, name }) {
  const out = [];
  if (tags?.state === "off") out.push({ kind: "tag-not-protected", text: "Release tags can be moved or deleted: no active rule protects v* tags." });
  if (branch && !branch.protected) out.push({ kind: "branch-not-protected", text: `The release branch ${name} has no protection rule: anyone with write access can push to it.` });
  else if (branch && branch.prRequired === false) out.push({ kind: "pr-not-required", text: `The release branch ${name} doesn't require a pull request.` });
  if (branch?.enforced === false) out.push({ kind: "protection-not-enforced", text: "The host doesn't enforce branch protection on this repo's plan; the pre-push hook is the only block." });
  return out;
}

/** E14, E15: the doctor's result's exceptions. */
export function doctorExceptions(d, tag) {
  if (!d || d.error) return [];
  const out = (d.missing ?? []).map((m) => ({ kind: "guardrail-missing", text: `At ${tag}, the ${m.name} guardrail was declared on but not installed: ${m.items.join("; ")}.` }));
  const open = (d.agents?.tokens ?? []).filter((t) => !t.accepted);
  if (open.length) out.push({ kind: "personal-token", text: `At ${tag}, ${open.length} place(s) use or write a personal token, e.g. ${open[0].file}${open[0].line ? `:${open[0].line}` : ""}: ${open[0].what}.` });
  // A declared agent limit missing from .claude/settings.json is already one of `missing`'s items.
  return out;
}

// ------------------------------------------------------------------ reading one change

export const GATE_HEADING = "## 🔐 Local Release Gate —";

/** The local release gate's PR comment (release-gate-kit's renderReport()), or null. */
export function parseGateComment(body) {
  const text = String(body ?? "");
  if (!text.startsWith(GATE_HEADING)) return null;
  const verdict = /^## 🔐 Local Release Gate — \S+ (GREEN|RED)/.exec(text)?.[1] ?? null;
  const commit = /^- \*\*Commit:\*\* `([0-9a-f]+)`/m.exec(text)?.[1] ?? null;
  const when = /^- \*\*When:\*\* (.+)$/m.exec(text)?.[1]?.trim() ?? null;
  const mode = /^- \*\*Mode:\*\* (\w+)/m.exec(text)?.[1] ?? null;
  return verdict ? { verdict, commit, when, mode } : null;
}

/** Work items a PR names: "Closes #12" (closes: true) and "Part of #12", "#12" anywhere else. */
export function workItems(body) {
  const text = String(body ?? "");
  const closes = new Set();
  for (const m of text.matchAll(/\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)/gi)) closes.add(Number(m[1]));
  const named = new Set([...text.matchAll(/(?:^|[\s(])#(\d+)\b/g)].map((m) => Number(m[1])));
  return [...new Set([...closes, ...named])].sort((a, b) => a - b).map((id) => ({ id, closes: closes.has(id) }));
}

const same = (a, b) => String(a ?? "").toLowerCase() === String(b ?? "").toLowerCase();
const GREEN = new Set(["success", "neutral", "skipped"]);

/**
 * One change's evidence and its exceptions, from what the host returned. Pure: no reads.
 * reviews: oldest first. runs: null when they couldn't be read. required: null when unknown.
 */
export function assessChange({ detail, reviews, runs, required, comments, ai, sensitive = null }) {
  const n = detail.number;
  const exceptions = [];
  const add = (kind, text) => exceptions.push({ kind, pr: n, text });

  // E5: each reviewer's latest decisive review counts; the author never counts.
  const latest = new Map();
  for (const r of reviews) if (["APPROVED", "CHANGES_REQUESTED", "DISMISSED"].includes(r.state)) latest.set(String(r.login).toLowerCase(), r);
  const approvals = [...latest.values()]
    .filter((r) => r.state === "APPROVED")
    .map((r) => ({ by: r.login, state: r.state, commit: r.commitId, independent: !same(r.login, detail.author), onLastCommit: r.commitId === detail.headSha }));
  const independent = approvals.filter((a) => a.independent);
  if (!independent.length) add("no-independent-approval", `PR ${n} was merged with no approval from someone other than its author.`);
  else if (!independent.some((a) => a.onLastCommit)) add("approval-before-last-commit", `PR ${n} was approved, then changed; the last commit had no approval.`);

  // E6, E7: the latest run of each check at the merged head.
  const byName = new Map();
  for (const r of runs ?? []) byName.set(r.name, r);
  const checks = [...byName.values()].map((r) => ({ name: r.name, conclusion: r.conclusion ?? r.status, required: required ? required.includes(r.name) : null }));
  if (runs && required) {
    for (const name of required) {
      const r = byName.get(name);
      if (!r) add("required-check-not-green", `PR ${n} was merged with no result for the required check '${name}'.`);
      else if (!GREEN.has(r.conclusion)) add("required-check-not-green", `PR ${n} was merged while the required check '${name}' was ${r.conclusion ?? r.status}.`);
    }
  }
  const ds = [...byName.values()].find((r) => /^Doc-sync \((gate|warn)\)$/.test(r.name));
  const docSync = ds ? { mode: /gate/.test(ds.name) ? "gate" : "warn", conclusion: ds.conclusion ?? ds.status } : null;
  if (docSync?.mode === "gate" && docSync.conclusion === "failure") add("doc-sync-gate-failed", `PR ${n} was merged while the doc-sync gate failed.`);

  // E8: the gate's comment; needed only when no check ran at all.
  const gates = comments.map((c) => parseGateComment(c.body)).filter(Boolean);
  const releaseGate = gates.length ? gates[gates.length - 1] : null;
  if (runs && runs.length === 0 && releaseGate?.verdict !== "GREEN") {
    add("gate-red-or-missing", `PR ${n} was merged with no CI result and no GREEN release-gate comment.`);
  }

  // E11: the sensitive-path rules that applied (govkit-sensitive.mjs evaluate()). A gate rule with
  // no approval is an exception; a warn rule is shown, not counted.
  const sensitivePaths = sensitive
    ? sensitive.rules
        .filter((r) => r.applies)
        .map((r) => ({ rule: r.id, when: r.when, severity: r.severity, result: r.result, files: r.files.length, example: r.files[0] ?? null, required: r.reviewers, approvedBy: r.approvedBy, unknownTeams: r.unknownTeams }))
    : null;
  for (const r of sensitivePaths ?? []) {
    if (r.result !== "fail") continue;
    const need = r.required.length ? r.required.join(" or ") : "someone other than its author";
    add("sensitive-path-unreviewed", `PR ${n} changed ${r.example}${r.when === "ai" ? " with AI help" : ""} (rule ${r.rule}) and its last commit had no approval from ${need}.`);
  }

  return {
    exceptions,
    change: {
      pr: n,
      title: detail.title,
      url: detail.url,
      author: detail.author,
      mergedBy: detail.mergedBy,
      mergedAt: detail.mergedAt,
      headSha: detail.headSha,
      approvals,
      checks,
      docSync,
      releaseGate,
      workItems: workItems(detail.body),
      ai,
      sensitivePaths,
    },
  };
}

// ------------------------------------------------------------------ the pack

/** The control mapping file, or null with the reason. */
export function loadControls(path) {
  try {
    const data = JSON.parse(readFileSync(path, "utf-8"));
    if (!Array.isArray(data.controls) || typeof data.frameworks !== "object") return { error: `${path} has no "frameworks" object and "controls" list` };
    return { data };
  } catch (e) {
    return { error: `${path}: ${e.code === "ENOENT" ? "not found" : e.message}` };
  }
}

/**
 * The pack for a release. `source` is the adapter (evidenceSource), `release` comes from
 * gitRelease, `ai` maps a commit SHA to its AI record. Reads through the adapter only.
 */
export async function collect({
  release,
  source,
  branch,
  ai = {},
  controls = null,
  repo = null,
  host = "github",
  unknown = [],
  generatedBy = null,
  sensitive = null, // { rules, evaluate, markerList } when the tag has sensitive-path rules
  decisions = null, // decisionsChanged() of the hub, or null when there is no hub
  registerLabel = null, // the tracker's needs-decision label, when the tracker module is on
  doctor = null, // doctorAtTag()
}) {
  const exceptions = [];
  const changes = [];
  const directCommits = [];
  const readAt = new Date().toISOString();

  // E2, E3: the settings now (the host keeps no history of them).
  const branchRules = source.branchRules ? await source.branchRules(branch) : null;
  const tagRules = source.tagRules ? await source.tagRules() : null;
  const required = branchRules ? { protected: branchRules.protected, names: branchRules.names } : await source.requiredChecks(branch);
  const requiredNames = required ? required.names : null;
  exceptions.push(...settingsExceptions({ tags: tagRules, branch: branchRules, name: branch }));
  const seen = new Set();

  for (const c of release.commits) {
    const prs = await source.commitPrs(c.sha);
    if (prs === null) continue; // listed under unknown by the adapter
    if (!prs.length) {
      directCommits.push({ sha: c.sha, subject: c.subject, date: c.date, ai: ai[c.sha] ?? null });
      exceptions.push({ kind: "no-pr", sha: c.sha, text: `Commit ${c.sha.slice(0, 7)} reached ${branch} without a pull request.` });
      continue;
    }
    for (const n of prs) {
      if (seen.has(n)) continue;
      seen.add(n);
      const detail = await source.prDetail(n);
      if (!detail) continue;
      const [reviews, runs, comments] = await Promise.all([source.prReviews(n), detail.headSha ? source.checkRuns(detail.headSha) : null, source.prComments(n)]);
      let sens = null;
      if (sensitive) {
        const [files, commits] = await Promise.all([source.prFiles(n), source.prCommits(n)]);
        sens = await sensitive.evaluate({ rules: sensitive.rules, files, commits, reviews, author: detail.author, headSha: detail.headSha, markerList: sensitive.markerList, teamMember: source.teamMember });
      }
      const res = assessChange({ detail, reviews, runs, required: requiredNames, comments, ai: ai[c.sha] ?? null, sensitive: sens });
      changes.push({ ...res.change, commit: c.sha });
      exceptions.push(...res.exceptions);
    }
  }

  // E13: register items (issues labelled needs-decision) closed between the two tags.
  const register = registerLabel && source.closedIssues ? await source.closedIssues({ label: registerLabel, since: release.previousTaggedAt ?? "1970-01-01T00:00:00Z", until: release.taggedAt }) : null;

  // E14, E15: the release's own doctor.
  if (doctor?.error) unknown.push(`govkit's checks on the released code: ${doctor.error}`);
  exceptions.push(...doctorExceptions(doctor, release.tag));

  for (const u of unknown) exceptions.push({ kind: "unknown", text: `Couldn't read ${u}.` });

  const items = Object.keys(ITEMS).filter((i) => {
    if (i === "E2") return tagRules !== null;
    if (i === "E3") return branchRules !== null;
    if (i === "E11") return sensitive !== null;
    if (i === "E13") return decisions !== null || register !== null;
    if (i === "E14" || i === "E15") return Boolean(doctor && !doctor.error);
    return true;
  });
  return {
    schema: SCHEMA,
    kind: "release",
    repo,
    host,
    generated: { at: new Date().toISOString(), by: generatedBy },
    release: { version: release.version, tag: release.tag, sha: release.sha, taggedAt: release.taggedAt, previousTag: release.previousTag, branch },
    settings: {
      requiredChecks: required ? { ...required, readAt } : null,
      tagProtection: tagRules ? { ...tagRules, readAt } : null,
      branchProtection: branchRules ? { ...branchRules, readAt } : null,
    },
    changes,
    directCommits,
    sensitivePaths: sensitive ? { rules: sensitive.rules.length } : null,
    decisions,
    register,
    guardrails: doctor && !doctor.error ? { ok: doctor.ok, skipped: doctor.skipped, missing: doctor.missing, undecided: doctor.undecided, govkitVersion: doctor.govkitVersion } : null,
    agents: doctor && !doctor.error ? doctor.agents ?? null : null,
    exceptions,
    unknown,
    limits: LIMITS,
    frameworks: controls?.frameworks ?? {},
    controls: (controls?.controls ?? []).filter((x) => items.includes(x.item)),
  };
}

// ------------------------------------------------------------------ Markdown, made from the JSON only

const cell = (s) => String(s ?? "").replace(/\|/g, "\\|").replace(/\r?\n/g, " ");

/** The Markdown for people. Made from the JSON text only, and ends with that text's sha256. */
export function renderMarkdown(jsonText) {
  const p = JSON.parse(jsonText);
  const r = p.release;
  const L = [];
  L.push(`# Evidence pack: ${p.repo ?? "this repo"} ${r.tag}`, "");
  L.push(`Release ${r.version}, tag \`${r.tag}\` on \`${r.sha.slice(0, 12)}\`, tagged ${r.taggedAt ?? "(unknown)"}. Previous release: ${r.previousTag ?? "none"}. Branch: \`${r.branch}\`.`);
  L.push(`Made ${p.generated.at}${p.generated.by ? ` by ${p.generated.by}` : ""}. Schema ${p.schema}.`, "");

  L.push(`## Exceptions (${p.exceptions.length})`, "");
  if (!p.exceptions.length) L.push("None found.");
  for (const e of p.exceptions) L.push(`- ${e.text}`);
  L.push("");

  L.push("## What this pack can't show", "");
  for (const l of p.limits) L.push(`- ${l}`);
  L.push("");

  const yn = (v, yes = "yes", no = "**no**") => (v === true ? yes : v === false ? no : "unknown");
  const tp = p.settings.tagProtection;
  const bp = p.settings.branchProtection;
  if (tp !== undefined || bp !== undefined) {
    L.push("## Settings", "");
    L.push(`Read ${(bp ?? tp)?.readAt ?? "—"}: the settings now, not at each merge.`, "");
    if (tp) L.push(`- **Release tags (E2):** ${tp.state === "on" ? "can't be moved or deleted" : "**can be moved or deleted**"}${tp.rules.length ? ` (${tp.rules.map((r) => `'${cell(r.name)}' blocks ${r.blocks.join(", ")}${r.bypass ? `, ${r.bypass} bypass` : ""}`).join("; ")})` : ""}.`);
    else L.push("- **Release tags (E2):** unknown.");
    if (bp) {
      L.push(`- **Release branch \`${r.branch}\` (E3):** protected: ${yn(bp.protected)} · pull request required: ${yn(bp.prRequired)} · approvals required: ${bp.approvals ?? "unknown"} · force pushes blocked: ${yn(bp.forcePushBlocked)} · deletion blocked: ${yn(bp.deletionBlocked)} · admins included: ${yn(bp.adminsIncluded)} · enforced by the host: ${yn(bp.enforced, "yes", "**no**")}.`);
      if (!bp.detailsRead) L.push("  Some details need admin access to read, so they show as unknown.");
    } else L.push("- **Release branch (E3):** unknown.");
    L.push("");
  }

  const rc = p.settings.requiredChecks;
  L.push("## Changes", "");
  L.push(`Required checks on \`${r.branch}\` (read ${rc?.readAt ?? "—"}): ${rc ? (rc.names.length ? rc.names.map((x) => `'${x}'`).join(", ") : "none") : "unknown"}.`, "");
  if (!p.changes.length) L.push("No pull requests in this release.");
  else {
    L.push("| PR | Title | Author | Merged by | Independent approval | Checks | Doc-sync | Release gate | Work items | AI |");
    L.push("|---|---|---|---|---|---|---|---|---|---|");
    for (const c of p.changes) {
      const ind = c.approvals.filter((a) => a.independent);
      const appr = ind.length ? ind.map((a) => `${a.by}${a.onLastCommit ? "" : " (earlier commit)"}`).join(", ") : "**none**";
      const bad = c.checks.filter((k) => !["success", "neutral", "skipped"].includes(k.conclusion));
      const checks = c.checks.length ? (bad.length ? `${bad.length} of ${c.checks.length} not green` : `${c.checks.length} green`) : "none";
      const ai = c.ai ? (c.ai.marked ? `yes (${c.ai.signal}${c.ai.lines ? `, ${c.ai.lines.ai} AI lines` : ""})` : "no") : "—";
      const gate = c.releaseGate ? `${c.releaseGate.verdict} ${c.releaseGate.when ?? ""}`.trim() : "—";
      const wi = c.workItems.map((w) => `#${w.id}${w.closes ? " (closes)" : ""}`).join(", ") || "—";
      L.push(`| [#${c.pr}](${c.url}) | ${cell(c.title)} | ${cell(c.author)} | ${cell(c.mergedBy)} | ${cell(appr)} | ${checks} | ${c.docSync ? `${c.docSync.mode}: ${c.docSync.conclusion}` : "—"} | ${cell(gate)} | ${wi} | ${ai} |`);
    }
  }
  L.push("");
  if (p.directCommits.length) {
    L.push("## Commits without a pull request", "");
    for (const d of p.directCommits) L.push(`- \`${d.sha.slice(0, 12)}\` ${cell(d.subject)} (${d.date})`);
    L.push("");
  }

  if (p.sensitivePaths) {
    L.push("## Sensitive paths (E11)", "");
    const hits = p.changes.flatMap((c) => (c.sensitivePaths ?? []).map((s) => ({ pr: c.pr, ...s })));
    L.push(`${p.sensitivePaths.rules} rule(s) at ${r.tag}. ${hits.length ? "Where they applied:" : "None applied to a change in this release."}`, "");
    if (hits.length) {
      L.push("| PR | Rule | When | Severity | Files | Needs approval from | Approved by | Result |");
      L.push("|---|---|---|---|---|---|---|---|");
      for (const h of hits) {
        L.push(`| #${h.pr} | ${cell(h.rule)} | ${h.when} | ${h.severity} | ${h.files} (e.g. ${cell(h.example)}) | ${cell(h.required.join(", ") || "anyone but the author")} | ${cell(h.approvedBy.join(", ") || "nobody")} | ${h.result === "fail" ? "**fail**" : h.result} |`);
      }
    }
    L.push("");
  }

  if (p.decisions || p.register) {
    L.push("## Decisions (E13)", "");
    if (p.decisions) {
      if (!p.decisions.length) L.push("No decision was added or changed in the project hub in this release.");
      for (const d of p.decisions) L.push(`- ${d.id} ${d.change}: ${cell(d.title)}`);
    }
    if (p.register) {
      L.push("", p.register.length ? "Owner decisions closed in this release:" : "No owner decision was closed in this release.");
      for (const i of p.register) L.push(`- [#${i.number}](${i.url}) ${cell(i.title)} (closed ${i.closedAt})`);
    }
    L.push("");
  }

  if (p.guardrails) {
    const g = p.guardrails;
    L.push(`## govkit's checks on the released code (E14)`, "");
    L.push(`The doctor of ${r.tag} (govkit ${g.govkitVersion ?? "?"}), run on a copy of the tag: ${g.ok.length} on, ${g.skipped.length} skipped by decision, ${g.missing.length} missing${g.undecided?.length ? `, ${g.undecided.length} not decided` : ""}.`, "");
    if (g.ok.length) L.push(`- On: ${g.ok.join(", ")}`);
    for (const s of g.skipped) L.push(`- Skipped: ${s.name} (${cell(s.reason)})`);
    for (const m of g.missing) L.push(`- **Missing:** ${m.name}: ${cell(m.items.join("; "))}`);
    if (g.undecided?.length) L.push(`- Not decided: ${g.undecided.join(", ")}`);
    L.push("");
  }
  if (p.agents) {
    const a = p.agents;
    L.push("## Agent rules and personal tokens (E15)", "");
    if (a.enabled !== true) L.push(`The agents module was ${a.enabled === false ? "off" : "not decided"} at ${r.tag}.`);
    else {
      const f = a.instructionFile;
      if (f) L.push(`- Instruction file: \`${f.path}\`${f.sha256 ? ` (sha256 \`${f.sha256.slice(0, 16)}…\`)` : " (**missing**)"}`);
      if (a.deny) L.push(`- Agent limits declared: ${a.deny.declared.length ? a.deny.declared.map((x) => `\`${cell(x)}\``).join(", ") : "none"}; set in .claude/settings.json: ${a.deny.set.length}`);
      const open = a.tokens.filter((t) => !t.accepted);
      L.push(`- Personal tokens: ${open.length} to look at, ${a.tokens.length - open.length} accepted`);
      for (const t of a.tokens) L.push(`  - ${t.file}${t.line ? `:${t.line}` : ""}: ${cell(t.what)}${t.accepted ? ` (accepted: ${cell(t.accepted)})` : ""}`);
    }
    L.push("");
  }

  L.push("## Controls this evidence may support", "");
  if (!p.controls.length) L.push("No control mapping was loaded.");
  else {
    L.push("| Evidence | Framework | Control | Topic (our words) | Checked against | Strength |");
    L.push("|---|---|---|---|---|---|");
    for (const c of p.controls) {
      const f = p.frameworks[c.framework];
      L.push(`| ${c.item} ${ITEMS[c.item] ?? ""} | ${cell(f ? `${f.name} (${f.version})` : c.framework)} | ${cell(c.id)} | ${cell(c.topic)} | ${cell(c.checked)} | ${cell(c.strength)} |`);
    }
    const sources = Object.values(p.frameworks).filter((f) => f.source);
    if (sources.length) {
      L.push("", "Sources:");
      for (const f of sources) L.push(`- ${f.name} (${f.version}): ${f.source}`);
    }
  }
  L.push("");
  if (p.unknown.length) {
    L.push("## Couldn't read", "");
    for (const u of p.unknown) L.push(`- ${u}`);
    L.push("");
  }
  L.push("---", "", `JSON record: sha256 \`${createHash("sha256").update(jsonText).digest("hex")}\``, "");
  return L.join("\n");
}

// ------------------------------------------------------------------ CLI

const isMain = process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const args = process.argv.slice(2);
  const at = args.indexOf("--release");
  let manifest = null;
  try {
    manifest = JSON.parse(readFileSync("govkit.json", "utf-8"));
  } catch {
    // no govkit.json: github host, the defaults
  }
  const cfg = settings(manifest);
  const opts = manifest?.guardrails?.["evidence-pack"] ?? {};
  const tag = at >= 0 ? args[at + 1] : latestTag();
  let release;
  try {
    if (!tag) throw new Error("no v* tag found; name one with --release");
    release = gitRelease(tag);
  } catch (e) {
    console.error(`govkit-evidence: ${e.message}`);
    process.exit(2);
  }
  const local = process.env.GITHUB_TOKEN ? { token: process.env.GITHUB_TOKEN, repo: process.env.GITHUB_REPOSITORY } : localGithubIdentity();
  if (!local.token || !local.repo) {
    console.error("govkit-evidence: can't read GitHub. Log in with `gh auth login`, or set GITHUB_TOKEN and GITHUB_REPOSITORY.");
    process.exit(2);
  }
  const unknown = [];
  let source;
  try {
    source = evidenceSource(cfg, {
      api: makeGithubApi({ token: local.token, base: process.env.GITHUB_API_URL || undefined }),
      repo: local.repo,
      onFail: (what, res) => unknown.push(`${what} (HTTP ${res?.status ?? "?"}${res?.rateLimited ? ", rate limited" : ""})`),
    });
  } catch (e) {
    console.error(`govkit-evidence: ${e.message}`);
    process.exit(2);
  }

  const ai = {};
  try {
    for (const c of withNotes(aiMarkers(release.range, markers(manifest)))) {
      ai[c.sha] = { marked: c.ai, signal: c.signal, agents: c.agents, lines: c.note?.status === "ok" ? { ai: c.note.aiLines, human: c.note.humanLines } : null };
    }
  } catch (e) {
    unknown.push(`AI markers (${String(e.message).split("\n")[0]})`);
  }
  const controlsPath = typeof opts.controls === "string" && opts.controls ? opts.controls : DEFAULT_CONTROLS;
  const controls = loadControls(controlsPath);
  if (controls.error) unknown.push(`the control mapping (${controls.error})`);
  const branch = manifest?.branches?.release ?? "main";

  // E11: the sensitive-path rules as they were at the tag, applied with govkit-sensitive.mjs (the
  // agents module's check). No rules at the tag: the item isn't in the pack.
  let sensitive = null;
  const rulesText = fileAt(release.tag, "scripts/sensitive-paths.json");
  if (rulesText) {
    try {
      const mod = await import(new URL("./govkit-sensitive.mjs", import.meta.url).href);
      sensitive = { rules: mod.parseRules(rulesText), evaluate: mod.evaluate, markerList: markers(manifest) };
    } catch (e) {
      unknown.push(`the sensitive-path results (${String(e.message).split("\n")[0]})`);
    }
  }

  // E13: the hub's decisions between the two tags; register items when the tracker module is on.
  const hub = "docs/PROJECT-HUB.md";
  const hubAfter = fileAt(release.tag, hub);
  const decisions = hubAfter === null ? null : decisionsChanged(release.previousTag ? fileAt(release.previousTag, hub) ?? "" : "", hubAfter);
  const registerLabel = manifest?.guardrails?.tracker?.enabled === true ? "needs-decision" : null;

  // E14, E15: the release's own doctor, on a copy of the tag. --no-doctor leaves them out.
  const doctor = args.includes("--no-doctor") ? null : doctorAtTag(release.tag);

  const pack = await collect({
    release,
    source,
    branch,
    ai,
    controls: controls.data ?? null,
    repo: local.repo,
    host: cfg.host,
    unknown,
    generatedBy: manifest?.govkitVersion ? `govkit ${manifest.govkitVersion}` : "govkit",
    sensitive,
    decisions,
    registerLabel,
    doctor,
  });

  if (args.includes("--check")) {
    console.log(`\n${release.tag}: ${pack.changes.length} change(s), ${pack.exceptions.length} exception(s)\n`);
    for (const e of pack.exceptions) console.log(`  ⚠️  ${e.text}`);
    process.exitCode = pack.exceptions.length ? 1 : 0;
  } else {
    const dir = typeof opts.dir === "string" && opts.dir ? opts.dir : DEFAULT_DIR;
    if (!existsSync(dir)) mkdirSync(dir, { recursive: true });
    const jsonText = `${JSON.stringify(pack, null, 2)}\n`;
    writeFileSync(join(dir, `${release.tag}.json`), jsonText);
    writeFileSync(join(dir, `${release.tag}.md`), renderMarkdown(jsonText));
    console.log(`\nEvidence pack for ${release.tag}: ${pack.changes.length} change(s), ${pack.exceptions.length} exception(s), ${pack.unknown.length} unread.`);
    console.log(`  ${join(dir, `${release.tag}.md`)}\n  ${join(dir, `${release.tag}.json`)}\n`);
  }
}
