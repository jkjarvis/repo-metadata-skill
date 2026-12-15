---
name: repo-metadata
description: Build a metadata inventory of a company's code repositories (lines of code, languages, commit history, contributors, pull requests, AI-assisted share, generated and vendored files, secrets risk), or the detailed 32-field per-repo metrics JSON buyers request (logical LOC, duplication, PR review and CI coverage, deployment, monitoring, tests, docstrings, ticket links, token count), for licensing code as AI training data or for due diligence. Use when someone wants to describe, value or license their codebases, asks "what metadata do buyers need", needs a repo_metrics.json, or wants a repo inventory without sharing source code.
---

# Repo metadata inventory

Produce the facts AI labs and data buyers ask for before they price a codebase, without sharing any source code.

The script reads git history and file names and sizes on the user's own machine. It writes counts only. Author names and emails are never written out, and no code leaves the machine. The user decides what to share afterwards.

## Workflow

1. **Ask where the code is.** Get one or more folders that contain the repositories, or a single folder holding a codebase that is not in git (common for legacy COBOL, Fortran or RPG). Ask whether the repos are on GitHub and whether `gh` is logged in.

2. **Run the collector** from this skill's `scripts/` folder:

   ```bash
   python3 scripts/collect_repo_metadata.py <folder> [<folder> ...] --out ./repo-metadata
   ```

   Options:
   - `--github`: add pull request, review and issue counts through the `gh` CLI (GitHub remotes only).
   - `--plain`: treat each folder as one codebase without git (file and line counts only).
   - `--anonymise`: replace repo names and remotes with `repo-001`, `repo-002` ...
   - `--no-secret-scan`: skip counting possible keys, tokens and emails in code.
   - `--bar-years 2 --bar-lines 10000 --bar-commits 1000 --bar-contributors 5`: the "meets bar" thresholds.

   Large monorepos can take several minutes. Python 3.9+ and git are the only requirements.

3. **Read `repo-metadata/summary.md`** and report the portfolio totals, the repos that meet the bar, and anything under "Check before sharing anything". Don't paste file contents or paths the user hasn't chosen to share.

4. **Ask the owner questions** that no script can answer, from `reference/owner-questions.md`: legal owner and signatory, who wrote the code (employees, contractors, client work), whether it was licensed or offered before, users and industries, production status, exclusivity and restrictions.

5. **Assemble the package** the buyer sees: `summary.md` (or `--anonymise` output) plus the owner answers. Field definitions are in `reference/metadata-fields.md`. Point out gaps buyers will ask about: few pull requests, short history, a high AI co-author share, compiler listings counted as code, open-source licence files, tracked `.env` files or possible secrets.

## Detailed mode: the 32-field metrics JSON

Some buyers ask for a fixed per-repository schema rather than a summary: raw and logical LOC, dependency, public and auto-generated LOC, duplication ratio, fork status, languages, commits, contributors, merged and reviewed PRs, CI checks on PRs, deployment, monitoring, tests, containers, visibility history, docstring ratio, README quality, issue tracking, function length, token count, first and last commit dates, active months and ticket-linked commit ratio.

When the user asks for this, or for `repo_metrics.json`, follow `reference/full-metrics-spec.md` exactly. It defines all 32 fields, the hard rules and the output format. Two helper scripts ship with this skill:

- `scripts/repo_evidence.py`: per-repo evidence for CI checks, deployment and monitoring, plus source-file counts, commit dates, active months and ticket links. Read-only GET requests to the code host's own API (GitHub, GitLab or Bitbucket Cloud); `--no-api` for git-only. `--list-repos ORG --host github|gitlab|bitbucket` lists an organisation's repositories.
- `scripts/check_repo_metrics.py repo_metrics.json`: validates the finished JSON. Fix every ERROR and re-run until it reports 0 errors.

This mode needs full clones and tools such as `scc` and `jscpd`; it takes longer than the quick inventory. Use subagents per repository when available. Before the JSON leaves the company, offer to replace `repo_name` with neutral IDs and strip company, client and product names from `description` and `measurement_notes`.

## Reading the numbers honestly

- **Lines of own code** are non-blank lines in tracked source files, excluding vendored folders (`node_modules`, `vendor`, `dist` ...), lock files, minified files and compiled output. They are not a measure of quality.
- **Generated or compiled files** (`.lst` compiler listings, `.class`, `.o`, `.min.js` ...) are counted separately. Buyers reject counts that include them. In legacy code, compiler listings can outnumber the real source many times over.
- **AI co-author share** only sees commits with a `Co-authored-by:` trailer naming an AI tool. Untagged AI-assisted code is invisible to it, so treat it as a floor, not a total.
- **Contributors** are distinct commit emails (bots excluded) and can double-count one person who used two emails.
- **Pull request stats** cover GitHub only. The description and review shares come from the latest 100 merged PRs.
- **Possible secrets** are pattern matches (AWS, GitHub, Slack, Stripe, Google keys, private key blocks). A count above zero means "check before sharing", not "leaked".

## Privacy rules

- Never upload, paste or summarise source code while using this skill.
- Never write out author names or emails; contributors are hashed in memory and only counted.
- Before the user shares output externally, suggest `--anonymise` (quick inventory) or neutral `repo_name` IDs and cleaned `description` text (detailed JSON) if names reveal the company or its clients.
- The detailed mode's scripts only send read-only GET requests to the code host's API, using the user's own token. Nothing is uploaded anywhere else.
