#!/usr/bin/env node
/**
 * govkit-adapters — where the code lives (host) and where the work is recorded (tracker).
 *
 * WHY THIS EXISTS
 * ---------------
 * govkit's scripts used to call GitHub directly: `gh` for the ground truth, api.github.com for the
 * status report. A team whose code or work is somewhere else could not use them, and each new host
 * would have meant a second copy of every script. Now every script asks for an operation ("the
 * default branch", "open work items", "comment on the status issue") and an adapter answers it.
 * The scripts never check which host they run on; only the adapter differs (DEC-008, #64).
 *
 * Two settings in govkit.json choose the adapters, because teams mix them (GitHub repos with Azure
 * Boards, for example, while they move):
 *
 *   "host":    where the code and CI live      github (default) | azure-devops (planned, #69)
 *   "tracker": where the work is recorded      github (default) | azure-boards (planned, #69)
 *
 * A missing setting means github, so a govkit.json written before 0.14.0 needs no edit.
 *
 * Each adapter declares the operations it supports. Asking an adapter for one it doesn't support
 * gives `unsupported(...)`, which the scripts show as "unknown (…)" and the doctor reports; nothing
 * goes missing silently.
 *
 * Dependency-free: Node built-ins, `gh` for the local GitHub reads (optional: without it the
 * answers are "unknown"), and `fetch` for the REST reads in CI.
 */

import { execFileSync } from "node:child_process";

export const SETTINGS = {
  host: { default: "github", known: ["github", "azure-devops"], built: ["github"] },
  tracker: { default: "github", known: ["github", "azure-boards"], built: ["github"] },
};

/**
 * The two settings from a parsed govkit.json, with defaults, and what's wrong with them.
 * problems: [{ setting, value, kind: "unknown" | "not-built" }]
 */
export function settings(manifest) {
  const out = { problems: [] };
  for (const [key, s] of Object.entries(SETTINGS)) {
    const raw = manifest?.[key];
    const value = raw === undefined || raw === null ? s.default : String(raw);
    out[key] = value;
    if (!s.known.includes(value)) out.problems.push({ setting: key, value, kind: "unknown" });
    else if (!s.built.includes(value)) out.problems.push({ setting: key, value, kind: "not-built" });
  }
  return out;
}

/** One line per settings problem, in plain words. */
export function describeProblem(p) {
  const s = SETTINGS[p.setting];
  return p.kind === "unknown"
    ? `govkit.json "${p.setting}": "${p.value}" is not a known value (${s.known.join(", ")})`
    : `govkit.json "${p.setting}": "${p.value}" is planned but not built yet (https://github.com/techsilon-oss/govkit/issues/69): the ground truth shows its facts as unknown, and the status report stops with this message`;
}

/** What an adapter answers for an operation it does not support. */
export const unsupported = (adapter, op) => ({ unsupported: true, adapter, op });
export const isUnsupported = (v) => Boolean(v && v.unsupported === true);

// ------------------------------------------------------------------ local reads (gh)

/** Runs `gh`; null when gh is missing, unauthenticated or fails. Never throws. */
export function ghRunner(args) {
  try {
    return execFileSync("gh", args, { encoding: "utf-8", stdio: ["ignore", "pipe", "ignore"] }).trim();
  } catch {
    return null;
  }
}

/**
 * The local host: read from a developer's machine, for the ground truth at session start.
 *   label(what)       the fact's name as this host calls it
 *   defaultBranch()   string | null (unknown)
 *   lastCiRun()       { conclusion, branch } | "none" | null (unknown)
 *   mergedSince(date) [{ number, title, base }] | null
 *   mergeSettings()   { squash, rebase, merge } | null (0.22.0)
 * `run` is injectable for tests.
 */
export function localHost(cfg, { run = ghRunner } = {}) {
  if (cfg.host !== "github") return notBuiltLocal("host", cfg.host);
  return {
    name: "github",
    label: (what) => ({ defaultBranch: "GitHub default branch", lastCiRun: "last CI run" })[what] ?? what,
    defaultBranch() {
      return run(["repo", "view", "--json", "defaultBranchRef", "--jq", ".defaultBranchRef.name"]) || null;
    },
    lastCiRun() {
      const out = run(["run", "list", "--limit", "1", "--json", "conclusion,headBranch"]);
      if (out === null) return null;
      let runs;
      try {
        runs = JSON.parse(out);
      } catch {
        return null;
      }
      if (!Array.isArray(runs) || !runs.length) return "none";
      return { conclusion: runs[0].conclusion || "in progress", branch: runs[0].headBranch ?? "?" };
    },
    // 0.22.0: which merge methods the host allows. A squash or rebase merge done on the server
    // writes new commits, which carry no Git AI notes. { squash, rebase, merge } | null (unknown).
    mergeSettings() {
      const out = run(["repo", "view", "--json", "squashMergeAllowed,rebaseMergeAllowed,mergeCommitAllowed"]);
      if (out === null) return null;
      try {
        const s = JSON.parse(out);
        return { squash: s.squashMergeAllowed === true, rebase: s.rebaseMergeAllowed === true, merge: s.mergeCommitAllowed === true };
      } catch {
        return null;
      }
    },
    mergedSince(date) {
      const out = run(["pr", "list", "--state", "merged", "--search", `merged:>${date}`, "--limit", "30", "--json", "number,title,baseRefName"]);
      if (out === null) return null;
      try {
        return JSON.parse(out).map((p) => ({ number: p.number, title: p.title, base: p.baseRefName }));
      } catch {
        return null;
      }
    },
  };
}

/**
 * The local tracker.
 *   openCount() number | null (unknown). Counts up to 100, like the GitHub CLI default page.
 */
export function localTracker(cfg, { run = ghRunner } = {}) {
  if (cfg.tracker !== "github") return notBuiltLocal("tracker", cfg.tracker);
  return {
    name: "github",
    label: (what) => ({ openCount: "open issues" })[what] ?? what,
    openCount() {
      const out = run(["issue", "list", "--state", "open", "--limit", "100", "--json", "number"]);
      if (out === null) return null;
      try {
        const list = JSON.parse(out);
        return Array.isArray(list) ? list.length : null;
      } catch {
        return null;
      }
    },
  };
}

function notBuiltLocal(setting, value) {
  const stub = () => unsupported(value, setting);
  return {
    name: value,
    label: (what) => ({ defaultBranch: "default branch", lastCiRun: "last CI run", openCount: "open work items" })[what] ?? what,
    defaultBranch: stub,
    lastCiRun: stub,
    mergedSince: stub,
    mergeSettings: stub,
    openCount: stub,
  };
}

// ------------------------------------------------------------------ REST reads in CI (the report)

const RATE_LIMITED = (status, headers) =>
  (status === 403 || status === 429) && (headers.get?.("x-ratelimit-remaining") === "0" || headers.get?.("retry-after") != null);

/**
 * The GitHub REST API: `api(path, {method, body})` → `{ ok, status, data, next, rateLimited }`.
 * A failure is retried once; a rate-limited answer never is.
 */
export function makeGithubApi({ token, base = "https://api.github.com", fetchImpl = fetch } = {}) {
  return async function api(path, { method = "GET", body } = {}) {
    const url = path.startsWith("http") ? path : `${base}/${path.replace(/^\//, "")}`;
    let last;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const res = await fetchImpl(url, {
          method,
          headers: {
            accept: "application/vnd.github+json",
            ...(token ? { authorization: `Bearer ${token}` } : {}),
            "x-github-api-version": "2022-11-28",
            ...(body ? { "content-type": "application/json" } : {}),
          },
          body: body ? JSON.stringify(body) : undefined,
        });
        const data = await res.json().catch(() => null);
        const next = /<([^>]+)>;\s*rel="next"/.exec(res.headers.get?.("link") ?? "")?.[1] ?? null;
        last = { ok: res.ok, status: res.status, data, next, rateLimited: RATE_LIMITED(res.status, res.headers) };
        if (res.ok || last.rateLimited || res.status < 500) return last;
      } catch (e) {
        last = { ok: false, status: 0, data: null, next: null, rateLimited: false, error: String(e) };
      }
    }
    return last;
  };
}

/**
 * Every page of a list endpoint. Accepts a page only if it's an array; stops at `until(item)`.
 * A failed page is reported through `onFail(what, res)` and ends the list.
 */
export async function paginate(api, path, onFail, what, { until, pick } = {}) {
  const out = [];
  let next = path;
  while (next) {
    const res = await api(next);
    const page = pick ? pick(res.data) : res.data;
    if (!res.ok || !Array.isArray(page)) {
      onFail(what, res);
      return out;
    }
    for (const item of page) {
      if (until?.(item)) return out;
      out.push(item);
    }
    next = res.next;
  }
  return out;
}

/**
 * The report's source: everything the status report reads and the one thing it writes, as
 * operations. Items keep GitHub's shape (number, title, html_url, labels, state, created_at,
 * closed_at), which is the shape every adapter returns.
 *
 *   lastReportRun(workflowFile)      { started } | null
 *   openItems()                       open work items (PRs left out)
 *   itemsUpdatedSince(since)          items of any state updated since (PRs left out)
 *   mergedInto(branch, since)         merged changes into a branch, newest first
 *   commits(branch, since)            commits on a branch
 *   milestones()                      open milestones
 *   item(number)                      one item (the register), or null
 *   comments(number)                  an item's comments
 *   labelled(label)                   items of any state with a label
 *   postComment(number, body)         { ok, status, rateLimited }
 *
 * `onFail(what, res)` collects what couldn't be read, so the report can say so.
 */
export function githubReportSource({ api, repo, onFail = () => {} }) {
  const isIssue = (i) => i && !i.pull_request;
  const list = (path, what, opts) => paginate(api, path, onFail, what, opts);
  return {
    name: "github",
    async lastReportRun(workflowFile) {
      const runs = await api(`repos/${repo}/actions/workflows/${workflowFile}/runs?status=success&per_page=30`);
      if (!runs.ok || !Array.isArray(runs.data?.workflow_runs)) return null;
      // A test run (the workflow names it "… (test)") delivered nothing, so it doesn't count.
      const r = runs.data.workflow_runs.find((x) => !/\(test\)\s*$/.test(x.display_title ?? ""));
      return r ? { started: r.run_started_at ?? r.created_at } : null;
    },
    async openItems() {
      return (await list(`repos/${repo}/issues?state=open&per_page=100`, "open issues")).filter(isIssue);
    },
    async itemsUpdatedSince(since) {
      return (await list(`repos/${repo}/issues?state=all&per_page=100&since=${since.toISOString()}`, "issues in the window")).filter(isIssue);
    },
    mergedInto(branch, since) {
      return list(
        `repos/${repo}/pulls?state=closed&base=${encodeURIComponent(branch)}&sort=updated&direction=desc&per_page=100`,
        `pull requests into ${branch}`,
        { until: (p) => new Date(p.updated_at) < since },
      );
    },
    commits(branch, since) {
      return list(`repos/${repo}/commits?sha=${encodeURIComponent(branch)}&since=${since.toISOString()}&per_page=100`, `commits on ${branch}`);
    },
    milestones() {
      return list(`repos/${repo}/milestones?state=open&per_page=100`, "milestones");
    },
    async item(number) {
      const r = await api(`repos/${repo}/issues/${number}`);
      return r.ok ? { body: r.data?.body, url: r.data?.html_url } : { failed: r };
    },
    comments(number) {
      return list(`repos/${repo}/issues/${number}/comments?per_page=100`, `comments on #${number}`);
    },
    async labelled(label) {
      return (await list(`repos/${repo}/issues?state=all&labels=${encodeURIComponent(label)}&per_page=100`, `issues labelled ${label}`)).filter(isIssue);
    },
    async postComment(number, body) {
      const r = await api(`repos/${repo}/issues/${number}/comments`, { method: "POST", body: { body } });
      return { ok: r.ok, status: r.status, rateLimited: r.rateLimited };
    },
  };
}

/**
 * A pull request's facts, for the sensitive-path check (0.21.0, #66). Reads only.
 *
 *   pr(number)                    { author, headSha, base } | null
 *   prFiles(number)               [path]                       (renames: both paths)
 *   prCommits(number)             [{ sha, message }]
 *   prReviews(number)             [{ login, state, commitId }] oldest first
 *   teamMember(org, slug, login)  true | false | null (null: this token can't read team membership)
 *
 * A list that can't be read is reported through onFail and comes back short: the check treats a
 * missing approval as not given, so a failed read can only fail the check, never pass it.
 */
export function githubPrSource({ api, repo, onFail = () => {} }) {
  const list = (path, what) => paginate(api, path, onFail, what);
  return {
    name: "github",
    async pr(number) {
      const r = await api(`repos/${repo}/pulls/${number}`);
      if (!r.ok || !r.data) {
        onFail(`pull request #${number}`, r);
        return null;
      }
      return { author: r.data.user?.login ?? null, headSha: r.data.head?.sha ?? null, base: r.data.base?.ref ?? null };
    },
    async prFiles(number) {
      const files = await list(`repos/${repo}/pulls/${number}/files?per_page=100`, `files of #${number}`);
      return files.flatMap((f) => [f.filename, f.previous_filename].filter(Boolean));
    },
    async prCommits(number) {
      const commits = await list(`repos/${repo}/pulls/${number}/commits?per_page=100`, `commits of #${number}`);
      return commits.map((c) => ({ sha: c.sha, message: c.commit?.message ?? "" }));
    },
    async prReviews(number) {
      const reviews = await list(`repos/${repo}/pulls/${number}/reviews?per_page=100`, `reviews of #${number}`);
      return reviews.map((r) => ({ login: r.user?.login ?? null, state: r.state, commitId: r.commit_id ?? null }));
    },
    async teamMember(org, slug, login) {
      const r = await api(`orgs/${org}/teams/${slug}/memberships/${login}`);
      // GitHub answers 404 both for "not a member" and for "this token can't see the team" (the
      // workflow's own GITHUB_TOKEN can't read teams), so anything but 200 means "can't tell".
      return r.ok ? r.data?.state === "active" : null;
    },
  };
}

/**
 * What the audit evidence pack reads (0.23.0, #67). Reads only; never posts or changes a setting.
 *
 *   commitPrs(sha)          [number] the merged pull requests that brought the commit in | null
 *   prDetail(number)        { number, title, url, author, mergedBy, mergedAt, base, headSha, mergeCommitSha, body } | null
 *   prReviews(number)       [{ login, state, commitId }] oldest first
 *   checkRuns(sha)          [{ name, status, conclusion }] | null
 *   requiredChecks(branch)  { protected, names: [name] } | null   (the setting now, not at each merge)
 *   prComments(number)      [{ login, body, createdAt }]
 *   tagRules()              { state: "on"|"off", rules: [{ name, blocks, bypass }] } | null   (0.24.0)
 *   branchRules(branch)     { protected, names, prRequired, approvals, adminsIncluded, forcePushBlocked,
 *                             deletionBlocked, enforced, detailsRead } | null; null fields are unknown
 *   prFiles, prCommits, teamMember   as in githubPrSource (the sensitive-path results)
 *   closedIssues({ label, since, until })  [{ number, title, url, closedAt }] | null
 *
 * null and a short list mean "couldn't read": each is also reported through onFail, so the pack
 * lists it as unknown, never as a pass.
 */
export function githubEvidenceSource({ api, repo, onFail = () => {} }) {
  const list = (path, what, opts) => paginate(api, path, onFail, what, opts);
  const one = async (path, what) => {
    const r = await api(path);
    if (!r.ok || !r.data) {
      onFail(what, r);
      return null;
    }
    return r.data;
  };
  return {
    name: "github",
    async commitPrs(sha) {
      const r = await api(`repos/${repo}/commits/${sha}/pulls?per_page=100`);
      if (!r.ok || !Array.isArray(r.data)) {
        onFail(`pull requests of commit ${sha.slice(0, 9)}`, r);
        return null;
      }
      return r.data.filter((p) => p.merged_at).map((p) => p.number);
    },
    async prDetail(number) {
      const d = await one(`repos/${repo}/pulls/${number}`, `pull request #${number}`);
      if (!d) return null;
      return {
        number: d.number,
        title: d.title ?? "",
        url: d.html_url ?? null,
        author: d.user?.login ?? null,
        mergedBy: d.merged_by?.login ?? null,
        mergedAt: d.merged_at ?? null,
        base: d.base?.ref ?? null,
        headSha: d.head?.sha ?? null,
        mergeCommitSha: d.merge_commit_sha ?? null,
        body: d.body ?? "",
      };
    },
    async prReviews(number) {
      const reviews = await list(`repos/${repo}/pulls/${number}/reviews?per_page=100`, `reviews of #${number}`);
      return reviews.map((r) => ({ login: r.user?.login ?? null, state: r.state, commitId: r.commit_id ?? null }));
    },
    async checkRuns(sha) {
      let failed = false;
      const runs = await paginate(api, `repos/${repo}/commits/${sha}/check-runs?per_page=100`, (w, r) => ((failed = true), onFail(w, r)), `checks on ${sha.slice(0, 9)}`, {
        pick: (d) => d?.check_runs,
      });
      return failed ? null : runs.map((c) => ({ name: c.name, status: c.status, conclusion: c.conclusion ?? null }));
    },
    async requiredChecks(branch) {
      // Branch protection (read access is enough on this endpoint) and rulesets, together.
      const b = await one(`repos/${repo}/branches/${encodeURIComponent(branch)}`, `protection of ${branch}`);
      if (!b) return null;
      const names = new Set(b.protection?.required_status_checks?.contexts ?? []);
      const rules = await api(`repos/${repo}/rules/branches/${encodeURIComponent(branch)}?per_page=100`);
      if (!rules.ok || !Array.isArray(rules.data)) {
        onFail(`rulesets of ${branch}`, rules);
        return null;
      }
      for (const r of rules.data) {
        if (r.type !== "required_status_checks") continue;
        for (const c of r.parameters?.required_status_checks ?? []) names.add(c.context);
      }
      return { protected: Boolean(b.protected) || rules.data.length > 0, names: [...names] };
    },
    async prComments(number) {
      const comments = await list(`repos/${repo}/issues/${number}/comments?per_page=100`, `comments on #${number}`);
      return comments.map((c) => ({ login: c.user?.login ?? null, body: c.body ?? "", createdAt: c.created_at ?? null }));
    },
    async tagRules(sample = "refs/tags/v1.0.0") {
      // Active tag rulesets whose include patterns cover a release tag, and what each one blocks.
      let failed = false;
      const sets = await paginate(api, `repos/${repo}/rulesets?targets=tag&includes_parents=true&per_page=100`, (w, r) => ((failed = true), onFail(w, r)), "tag rulesets");
      if (failed) return null;
      const rules = [];
      for (const s of sets.filter((x) => x.target === "tag" && x.enforcement === "active")) {
        const d = await one(`repos/${repo}/rulesets/${s.id}`, `tag ruleset ${s.name ?? s.id}`);
        if (!d) return null;
        const inc = d.conditions?.ref_name?.include ?? [];
        const exc = d.conditions?.ref_name?.exclude ?? [];
        if (!refMatches(inc, sample) || refMatches(exc, sample)) continue;
        rules.push({ name: d.name ?? s.name ?? String(s.id), blocks: (d.rules ?? []).map((r) => r.type).filter((t) => ["update", "deletion", "non_fast_forward"].includes(t)), bypass: (d.bypass_actors ?? []).length });
      }
      const blocks = new Set(rules.flatMap((r) => r.blocks));
      return { state: blocks.has("deletion") && (blocks.has("update") || blocks.has("non_fast_forward")) ? "on" : "off", rules };
    },
    async branchRules(branch) {
      // Branch protection and rulesets together. The classic protection's details need admin
      // access; without it those fields are null (unknown), never false.
      const b = await one(`repos/${repo}/branches/${encodeURIComponent(branch)}`, `protection of ${branch}`);
      if (!b) return null;
      const rr = await api(`repos/${repo}/rules/branches/${encodeURIComponent(branch)}?per_page=100`);
      if (!rr.ok || !Array.isArray(rr.data)) {
        onFail(`rulesets of ${branch}`, rr);
        return null;
      }
      const meta = await api(`repos/${repo}`);
      const p = b.protected ? await api(`repos/${repo}/branches/${encodeURIComponent(branch)}/protection`) : null;
      const cp = p?.ok ? p.data : null;
      const names = new Set([...(b.protection?.required_status_checks?.contexts ?? []), ...(cp?.required_status_checks?.contexts ?? [])]);
      let prRequired = cp ? Boolean(cp.required_pull_request_reviews) : null;
      let approvals = cp ? (cp.required_pull_request_reviews?.required_approving_review_count ?? 0) : null;
      let forcePushBlocked = cp ? !cp.allow_force_pushes?.enabled : null;
      let deletionBlocked = cp ? !cp.allow_deletions?.enabled : null;
      for (const r of rr.data) {
        if (r.type === "required_status_checks") for (const c of r.parameters?.required_status_checks ?? []) names.add(c.context);
        if (r.type === "pull_request") {
          prRequired = true;
          approvals = Math.max(approvals ?? 0, r.parameters?.required_approving_review_count ?? 0);
        }
        if (r.type === "non_fast_forward") forcePushBlocked = true;
        if (r.type === "deletion") deletionBlocked = true;
      }
      const isProtected = Boolean(b.protected) || rr.data.length > 0;
      if (!isProtected) [prRequired, forcePushBlocked, deletionBlocked, approvals] = [false, false, false, 0];
      return {
        protected: isProtected,
        names: [...names],
        prRequired,
        approvals,
        adminsIncluded: cp ? Boolean(cp.enforce_admins?.enabled) : null,
        forcePushBlocked,
        deletionBlocked,
        // GitHub enforces protection on public repos on every plan; on a private repo it depends on
        // the plan, which this token can't read.
        enforced: meta.ok && meta.data ? (meta.data.private ? null : true) : null,
        detailsRead: Boolean(cp) || !b.protected,
      };
    },
    async prFiles(number) {
      const files = await list(`repos/${repo}/pulls/${number}/files?per_page=100`, `files of #${number}`);
      return files.flatMap((f) => [f.filename, f.previous_filename].filter(Boolean));
    },
    async prCommits(number) {
      const commits = await list(`repos/${repo}/pulls/${number}/commits?per_page=100`, `commits of #${number}`);
      return commits.map((c) => ({ sha: c.sha, message: c.commit?.message ?? "" }));
    },
    async teamMember(org, slug, login) {
      const r = await api(`orgs/${org}/teams/${slug}/memberships/${login}`);
      return r.ok ? r.data?.state === "active" : null;
    },
    async closedIssues({ label, since, until }) {
      // Issues (not pull requests) with the label, closed between since and until (ISO times).
      let failed = false;
      const all = await paginate(api, `repos/${repo}/issues?state=closed&labels=${encodeURIComponent(label)}&since=${encodeURIComponent(since)}&per_page=100`, (w, r) => ((failed = true), onFail(w, r)), `closed '${label}' issues`);
      if (failed) return null;
      return all
        .filter((i) => !i.pull_request && i.closed_at && i.closed_at >= since && (!until || i.closed_at <= until))
        .map((i) => ({ number: i.number, title: i.title ?? "", url: i.html_url ?? null, closedAt: i.closed_at }));
    },
  };
}

/** Whether a ref matches a ruleset's ref_name patterns (~ALL, or fnmatch-style * and **). */
export function refMatches(patterns, ref) {
  return patterns.some((p) => {
    if (p === "~ALL") return true;
    const re = p.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*\*/g, "\u0000").replace(/\*/g, "[^/]*").replace(/\u0000/g, ".*");
    return new RegExp(`^${re}$`).test(ref);
  });
}

/** The evidence source for the configured host. Throws, in plain words, for one not built yet. */
export function evidenceSource(cfg, deps) {
  if (cfg.host === "github") return githubEvidenceSource(deps);
  throw new Error(describeProblem({ setting: "host", value: cfg.host, kind: SETTINGS.host.known.includes(cfg.host) ? "not-built" : "unknown" }));
}

/**
 * The repo and a token from the local gh login, for a script run on a developer's machine.
 * → { repo, token } with null for what gh can't give. The token is never printed.
 */
export function localGithubIdentity({ run = ghRunner } = {}) {
  return { repo: run(["repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"]) || null, token: run(["auth", "token"]) || null };
}

/** The pull-request source for the configured host. Throws, in plain words, for one not built yet. */
export function prSource(cfg, deps) {
  if (cfg.host === "github") return githubPrSource(deps);
  throw new Error(describeProblem({ setting: "host", value: cfg.host, kind: SETTINGS.host.known.includes(cfg.host) ? "not-built" : "unknown" }));
}

/** The report's source for the configured tracker. Throws, in plain words, for one not built yet. */
export function reportSource(cfg, deps) {
  if (cfg.tracker === "github") return githubReportSource(deps);
  throw new Error(describeProblem({ setting: "tracker", value: cfg.tracker, kind: SETTINGS.tracker.known.includes(cfg.tracker) ? "not-built" : "unknown" }));
}
