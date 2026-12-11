# Working standard

> govkit's default standard. govkit owns this file: `/govkit-init --upgrade` keeps it current, and replaces an edited copy only on your yes. To add your own rules, don't edit it. Put them in a house standard (see the end of this file).

These rules apply to everyone who changes this repo, people and AI agents alike. Each rule has an ID, so a house standard can name the one it makes stricter.

## Commits and changes

- **STD-01. Conventional commits.** Write each commit message as `type(scope): description`, for example `fix(auth): reject an expired token`.
- **STD-02. Never commit failing tests or checks.** Run the project's tests and checks before every commit.
- **STD-03. Tests come with the change.** A feature or a fix ships with its tests in the same change. Cover the normal case and at least one error or edge case.
- **STD-04. Small, checked changes.** Prefer a small fix you have verified over a large rewrite. Before a large change, such as a UI rework, describe it and get agreement first.

## Branches, merges and releases

- **STD-05. Never push to the release branch directly.** Every change reaches it through a pull request.
- **STD-06. Every merge needs a person's explicit approval.** Passing CI is required, but it is not approval.
- **STD-07. Production is an approval gate.** A deploy, a database migration or a store release to production needs the owner's explicit go-ahead.

## Sessions

- **STD-08. Never end a session with uncommitted work.** Commit and push it to the working branch, or discard it on purpose.
- **STD-09. When the docs and git disagree, git is right.** Fix the doc in the same session.

## Docs

- **STD-10. No numbers that go stale.** Don't copy test counts, versions or issue counts into docs. Name the command that prints them.
- **STD-11. One source of truth for each subject.** Don't create a doc that repeats another. Update the one that exists. Other rule files, such as `.cursorrules`, only point to the main one.

## A house standard

A company or a team can keep its own standard: rules only it uses, such as its stack runbooks or its review rules. Name it in `govkit.json`:

```json
"standards": { "house": "docs/HOUSE-STANDARD.md" }
```

The value is a file in this repo, or an `https://` link to a shared one.

- **A house standard adds to this one. It never replaces it.** It can add rules, and it can make a rule here stricter by naming its ID. It cannot drop a rule here.
- If a house rule and a rule here conflict, the stricter one applies.
- `/govkit-doctor` shows which standards apply.
