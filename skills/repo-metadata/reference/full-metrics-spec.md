# Full metrics spec (32 fields)

Variables:

- REPO_HOST = {github / gitlab / bitbucket}
- ORGANIZATION_NAME = {GitHub organization, GitLab group, or Bitbucket workspace}

You are performing a read-only codebase metrics inventory. For every repository in {ORGANIZATION_NAME} on {REPO_HOST}, compute the metrics defined in this document and return the results as one JSON object in the format given under "Output format", with one entry per repository in `repos`. Do not modify any repository contents.

## Repositories in scope

All repositories in {ORGANIZATION_NAME} on {REPO_HOST}, including GitLab subgroups. List them with `python3 repo_evidence.py --list-repos {ORGANIZATION_NAME} --host {REPO_HOST}`; on GitHub, `gh repo list {ORGANIZATION_NAME} --limit 10000` also works. Include archived repositories and forks. Skip only repositories with no commits, and list them in `skipped_repos`.

## Setup

- Clone each repository locally with full history (`git clone`, no `--depth` flag). Analyze the default branch at its latest commit.
- Preferred tools: `scc` (line/language counts), `jscpd` (duplication), `git`, `gh` (GitHub API) and `python3` (3.8 or newer). Install any that are missing (e.g. `brew install scc`, `npm i -g jscpd`). If a tool cannot be installed, use the closest fallback (`cloc` for `scc`; manual sampling for `jscpd`) and record the substitution in that repo's `measurement_notes`.
- API access (read-only), set up for your host before starting:
  - **GitHub:** `gh auth login` (or set `GITHUB_TOKEN`) with read access to repositories, pull requests, Actions, checks, commit statuses and deployments. Confirm with `gh auth status`. GitHub Enterprise Server: also set `GITHUB_API_URL=https://<your-host>/api/v3`.
  - **GitLab:** set `GITLAB_TOKEN` to a personal or group access token with the `read_api` scope. Self-managed GitLab: also set `GITLAB_API_URL=https://<your-host>/api/v4`.
  - **Bitbucket Cloud:** set `BITBUCKET_TOKEN` (workspace or repository access token with read access to repositories, pull requests and pipelines), or set `BITBUCKET_USERNAME` (your Atlassian email) and `BITBUCKET_API_TOKEN`. Bitbucket Server/Data Center is not supported by the API mode: run `repo_evidence.py` with `--no-api` and use the fallbacks for fields 9, 15, 16 and 22.
- Helper scripts: `scripts/repo_evidence.py` and `scripts/check_repo_metrics.py` in this skill. Both are read-only and need only Python 3 and git. Run them from the skill folder or copy them into your working folder.
- Global exclusions unless a metric states otherwise: `.git/` contents, binary files, images/fonts/media, compiled artifacts (`.o`, `.class`, `.pyc`), OS artifacts (`.DS_Store`, `Thumbs.db`).

## Hard rules

1. **Never output `null`, an empty string, or a missing key.** When a value cannot be measured, use the field's fallback and add a note to `measurement_notes` saying why:
   - number fields: `0`
   - `ci_checks_on_prs`, `containerized`: `"No"`
   - tier fields (`deployment_infrastructure`, `monitoring_observability`, `test_suite_presence`, `readme_quality`, `issue_tracker`): `"None"`
   - `visibility_history`, `first_commit_date`, `last_commit_date`: `"Unknown"`. These are the only fields that accept "Unknown".
   - `is_fork`: `false`
2. Enum fields use exactly the strings listed for them.
3. When work is split across subagents, each subagent returns a complete object with all 32 keys. The main agent checks every object before merging.
4. Before you finish, run `python3 check_repo_metrics.py repo_metrics.json` and fix every ERROR. For each WARNING, either fix it or explain it in that repo's `measurement_notes`.

## Metrics (compute all of these per repository)

1. **`repo_name`**: Repository name as `owner/repo`.

2. **`description`**: 1–3 sentences you write after inspecting the code: domain (e.g. fintech, healthtech, e-commerce), application type (web app, API service, internal tool), and any characterizing context. Also note here any metric that could not be measured normally.

3. **`raw_loc`**: Total lines in all text files counted by newline characters, including blanks and comments (`scc` default run, "Lines" total). Must be ≥ `logical_loc`; if they are equal, the measurement is wrong, so recheck.

4. **`logical_loc`**: Lines of code excluding blanks and comment-only lines: the **Code** column from `scc`/`cloc`, summed across all languages. Exclude dependency directories (`node_modules/`, `vendor/`, etc.). Inline comments (code + comment on the same line) count as code. Shebang lines count as code. Source-controlled config files (`.yml`, `.json`, `.toml`) ARE included, and so are lock files and other generated files. Their lines are also reported in `auto_generated_loc`, so hand-written code = `logical_loc` − `auto_generated_loc`. Make sure code in less common languages is counted: COBOL (`.cbl .cob .cpy`), ABAP (`.abap`), PL/SQL (`.pls .plb .pks .pkb .pck .prc .fnc .trg`, plus PL/SQL inside `.sql`), Verilog/SystemVerilog (`.v .sv .svh .vh`), VHDL (`.vhd .vhdl`), Fortran (`.f .for .f77 .f90 .f95 .f03 .f08`), JCL (`.jcl`), PL/I (`.pli`), RPG (`.rpgle .sqlrpgle`) and Assembly (`.asm`). These are often the most valuable code in a repository. If `scc`/`cloc` does not recognise one of these extensions, count its non-blank, non-comment lines yourself under the language's canonical name and say so in `measurement_notes`. `repo_evidence.py` reports how many files of each it found (`evidence.computed.rare_language_files`).

5. **`dependency_dirs_loc`**: Code-line count (scc Code column) inside committed dependency directories only: `node_modules/`, `vendor/`, `third_party/`, and equivalents. `0` if none are committed.

6. **`publicly_available_loc`**: The part of `logical_loc` that sits in files copied from publicly available code: vendored open-source libraries outside dependency directories, code copied from public repositories, or upstream code from a public fork. Code inside dependency directories is already reported in `dependency_dirs_loc` and is not counted here. If the repository itself is public or was ever publicly accessible, report the full `logical_loc` here. `0` if none. Must be ≤ `logical_loc`.

7. **`auto_generated_loc`**: The part of `logical_loc` (scc Code column) that is machine-generated or not hand-written, detected by:
   - Filename patterns: `*_generated.*`, `*_pb2.py`, `*.pb.go`, `*.min.js`, `*.min.css`, `*.bundle.js`
   - Directory patterns: `dist/`, `build/`, `generated/`, `migrations/`, `__generated__/`
   - Header markers: "Code generated by" or "DO NOT EDIT" within the first 5 lines
   - Lock files: `package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`, `poetry.lock`, `Cargo.lock`, `go.sum`, `Gemfile.lock`, `composer.lock`

   Rule of thumb: if re-running a build tool, code generator, or package manager would fully reproduce the file, it is auto-generated. Database migrations and Swagger/OpenAPI client code ARE auto-generated; hand-edited config files are NOT. Dependency directories (`vendor/`, `node_modules/`) are not counted here because they are reported in `dependency_dirs_loc`. Must be ≤ `logical_loc`.

8. **`duplication_ratio`**: Run `jscpd --min-tokens 50 --min-lines 5 --reporters json` on the repository after excluding auto-generated files. Report the `percentage` field from the JSON output divided by 100, as a decimal 0.00–1.00.

9. **`is_fork`**: `true` if the repository is a fork of another repository (GitHub: check `gh api repos/<owner>/<repo> --jq .fork`; GitLab/Bitbucket: use `host_fields.is_fork` from `repo_evidence.py`; also look for shared early commit history with a known upstream). If it is a fork but >50% of commits are original post-fork work, you may report `false`; in that case explain why in `measurement_notes`. Internal forks (of another team's repo in the same company) still count as forks.

10. **`total_source_files`**: Count of Git-tracked text files matching source/config extensions (apply the global exclusions). Use `computed_fields.total_source_files` from `repo_evidence.py`, which applies this exact list:
    - `.py .js .ts .java .go .rs .rb .c .cpp .h .cs .php .swift .kt .scala .sh .yml .yaml .json .toml .xml .html .css .sql .md .txt .cfg .ini .env.example`
    - `.tsx .jsx .mjs .cjs .vue .svelte .hpp .cc .cxx .kts .dart .ex .exs .lua .r .m .mm .pl .pm .ps1 .groovy .tf .proto .graphql .scss .less`
    - less common languages: COBOL (`.cbl .cob .cpy`), ABAP (`.abap`), PL/SQL (`.pls .plb .pks .pkb .pck .prc .fnc .trg`, plus PL/SQL inside `.sql`), Verilog/SystemVerilog (`.v .sv .svh .vh`), VHDL (`.vhd .vhdl`), Fortran (`.f .for .f77 .f90 .f95 .f03 .f08`), JCL (`.jcl`), PL/I (`.pli`), RPG (`.rpgle .sqlrpgle`) and Assembly (`.asm`)

11. **`primary_language`**: Language with the highest Code line count in `scc` output, including the less common languages listed under field 4. Use canonical language names, not frameworks (Python, not Django). Use TypeScript rather than JavaScript if the codebase uses `.ts` files, even when transpiled JS is also present.

12. **`language_distribution`**: JSON object mapping each language to its fraction of total Code lines, e.g. `{"Python": 0.72, "C++": 0.18, "Shell": 0.10}`. Include every language ≥ 1% of LOC; include markup languages (HTML, CSS, Markdown) when substantial. Fractions should sum to ~1.00.

13. **`non_merge_commit_count`**: `git log --oneline --no-merges | grep -v -i revert | wc -l` on the default branch. Squash-merged PRs count as 1 commit. Automated commits (dependabot, renovate, CI bots) SHOULD be included.

14. **`unique_contributors`**: Distinct human authors from `git shortlog -sn --no-merges`, deduplicated by identity (same person under multiple emails = 1). Exclude bot accounts (dependabot, renovate-bot, github-actions) and shared service/deploy accounts.

15. **`total_pr_count`**: Count of **merged** pull requests (GitLab: merge requests). GitHub: `gh pr list --state merged --limit 999999 --json number | jq length` (or paginate the API). GitLab/Bitbucket: use `host_fields.total_pr_count` from `repo_evidence.py`. Closed-unmerged and draft PRs are excluded. Enter `0` if PR data is unavailable and say so in `description` and `measurement_notes`.

16. **`reviewed_pr_count`**: Subset of merged PRs with at least one substantive human review: ≥1 review with state `APPROVED` or `CHANGES_REQUESTED`, or ≥1 review comment thread. Bot approvals and author self-approvals do not count. Must be ≤ `total_pr_count`. GitLab/Bitbucket: use `host_fields.reviewed_pr_count` from `repo_evidence.py` and copy its `host_fields.notes` into `measurement_notes`. If the reviewed/unreviewed distinction cannot be determined programmatically, enter the same value as `total_pr_count` and note it in `description` and `measurement_notes`.

17. **`ci_checks_on_prs`**: `"Yes"` or `"No"`, never null and never "Unknown".

    **Meaning:** `"Yes"` only if automated CI checks (tests, linters, build verification) actually ran on pull requests during more than 50% of the repository's active development months. A CI config file that never triggered counts as `"No"`.

    **How to get it:** run `python3 repo_evidence.py --repo <owner/repo> --path <clone>`. Use its `ci_checks_on_prs` value and copy its `Q ...` line into `measurement_notes`. The script answers these questions in order, and you answer the same questions yourself if the script cannot run:
    1. Were pull requests used at all? Look for merged PRs via the API, or `Merge pull request #N` / `(#N)` commits in git. If none, the answer is `"No"`.
    2. For PRs merged in the last ~400 days, did the PR get at least one CI check? GitHub: check-runs or commit statuses on the PR's head commit. GitLab: merge request pipelines or commit statuses. Bitbucket: the PR's build statuses. Ignore skipped checks and non-CI bots (CLA, labeler, stale, auto-assign, PR-title or size bots, dependabot/renovate).
    3. For older months: CI history older than about 400 days may already be deleted (GitHub deletes it), so "no checks found" on an old PR means unknown, not "No". Judge older months from git history instead. Was a CI config that runs tests, build or lint on pull requests present in the repo that month? Examples: GitHub Actions with `pull_request`, `pull_request_target` or `merge_group`; Travis; CircleCI; Jenkins; GitLab CI; Bitbucket Pipelines; Buildkite; Azure Pipelines.
    4. Active months are calendar months with at least one commit on the default branch. Answer `"Yes"` if CI ran on PRs in more than 50% of them.

    **Edge cases:**
    - Only direct pushes, no merged PRs: `"No"`.
    - CI runs only on push to the main branch, not on PRs: `"No"`. The pipeline still counts for `deployment_infrastructure`.
    - CI config exists but never ran on PRs (workflow disabled, an `if:` guard that is always false, path filters that skip most PRs): `"No"` for those months.
    - Only housekeeping workflows run on PRs (labeler, stale, CLA, auto-assign, PR-title check): these are not CI, so `"No"`.
    - External CI (Jenkins, CircleCI, Buildkite) reporting through commit statuses counts.
    - CI was added late, for example only in the last third of the repo's life: `"No"`, even if every recent PR has CI.
    - No API access, or Bitbucket Server/Data Center: run the script with `--no-api`. It decides from git history alone; note this.
    - Token lacks the Checks or Commit statuses read permission: the script falls back to git history and says so. Fix the token and re-run if you can.
    - Shallow clone: re-clone with full history first. This answer depends on history.

18. **`deployment_infrastructure`**: One of `"None"` / `"Basic CI"` / `"Full CI-CD"` / `"Enterprise"`, never null. Choose the highest tier with clear evidence.
    - **None:** no CI pipeline and no deployment automation. A Dockerfile alone is not enough for any higher tier.
    - **Basic CI:** a pipeline runs builds, tests or lint, but there is no automated deployment. Also use Basic CI when automated deployment exists but no automated tests run in the pipeline, because Full CI-CD needs build + test + deploy.
    - **Full CI-CD:** automated deployment AND automated tests in the pipeline. Automated deployment means any one of:
      - a deploy step in CI that has actually run (kubectl, helm, terraform apply, serverless, ECS, Cloud Run, App Service, Vercel, Netlify, Fly, Heroku, SSH deploy actions, GitHub Pages, ...);
      - a GitOps setup (Argo CD, Flux);
      - deployment records on the host (GitHub deployments, GitLab successful deployments, Bitbucket successful deployments);
      - automated release of a library to a package registry (npm, PyPI, Maven, crates.io, RubyGems, NuGet).
    - **Enterprise:** Full CI-CD plus at least one of these:
      - infrastructure-as-code (Terraform, Pulumi, CDK, CloudFormation/SAM, Bicep, Serverless, Ansible);
      - a staging, pre-prod or UAT environment;
      - a rollback mechanism;
      - blue-green or canary deployments.

    **How to get it:** use the `deployment_infrastructure` value from `repo_evidence.py` and copy its `R ...` line into `measurement_notes`. The script answers these questions:
    1. Is there a pipeline that builds, tests or lints?
    2. Is there automated deployment, and did it actually run? GitHub: every deploy workflow is checked for at least one successful run. GitLab: successful deployments or successful deploy/release jobs. Bitbucket: successful deployments.
    3. Are tests part of the pipeline?
    4. Is there IaC, a staging environment, a rollback mechanism, or blue-green/canary?

    **Edge cases:**
    - Dockerfile or docker-compose with no pipeline: `"None"`.
    - CI pushes container images to a registry but has no deploy step: `"Basic CI"`, with a note.
    - Deploy workflow that never ran successfully (guarded by `if:`, disabled, or always failing): not counted.
    - Manually triggered deploy pipeline (e.g. `workflow_dispatch`) that has run successfully: counts as automated deployment, because the pipeline performs the deploy.
    - Deploy scripts run by hand (`deploy.sh`, a Makefile target) that no CI job calls: not automated.
    - Platform git integration (Vercel, Netlify, Render, Amplify) with no CI step: counts only if GitHub deployment records exist. Otherwise note "operator to confirm".
    - Deployment or infrastructure defined in another repo of the same organization (e.g. an `infra` repo that deploys this service): may raise the tier, with a note naming that repo. This is an override; see "Using repo_evidence.py".
    - Bitbucket creates Test, Staging and Production environments for every repository automatically. An environment counts as staging only if something was actually deployed to it.
    - If `ci_checks_on_prs` is `"Yes"`, this cannot be `"None"`.

19. **`monitoring_observability`**: One of `"None"` / `"Basic"` / `"APM+Alerting"` / `"Full SRE"`, never null.
    - **None:** no logging, monitoring or alerting at all, e.g. a docs-only or config-only repo.
    - **Basic:** application logging only (console.log, print, logging/log libraries, log files).
    - **APM+Alerting:** at least one APM, error-tracking or metrics SDK integrated in code, dependency manifests, config or `.env` templates, or at least one alert rule. SDK examples: Sentry, Datadog, New Relic, Prometheus client, OpenTelemetry, Honeycomb, Jaeger, Zipkin, Elastic APM, Bugsnag, Rollbar, AppSignal, Azure Application Insights, Google Cloud Error Reporting/Trace, AWS X-Ray, Crashlytics, LogRocket. Alert rule examples: Prometheus alert rules, CloudWatch alarms, Datadog monitors.
    - **Full SRE:** distributed tracing PLUS at least two of: SLO definitions, dashboards-as-code, on-call integration (PagerDuty, Opsgenie).

    **How to get it:** use the `monitoring_observability` value from `repo_evidence.py` and copy its `S ...` line into `measurement_notes`. The script answers these questions:
    1. Is there logging in the source code?
    2. Is an APM or error-tracking SDK present in direct dependencies, source, config or `.env` templates (e.g. `SENTRY_DSN`)?
    3. Are there alert rules?
    4. Is there distributed tracing?
    5. Are there SLOs, dashboards-as-code or on-call integration?

    **Edge cases:**
    - Product analytics (Google Analytics, Mixpanel, Amplitude, Segment, PostHog, Hotjar) is not monitoring.
    - Mentions only in README/docs do not count. The evidence must be in code, manifests, config or `.env` templates.
    - Lock files and transitive dependencies do not count; only direct dependencies do.
    - Shell-script `echo` output is not application logging.
    - Monitoring set up outside the repo (a cluster-level Datadog agent, CloudWatch configured in an infra repo) may raise the tier, with a note naming the source.
    - If the repo IS a monitoring SDK or tool, its own name in the code does not count. Judge it like any other library and note it.

20. **`test_suite_presence`**: One of `"None"` / `"Basic"` / `"Comprehensive"`. Search for test files (`test_*.py`, `*_test.go`, `*.spec.ts`, `*.test.js`) and framework config (pytest, jest, mocha, JUnit, RSpec). Comprehensive requires test coverage across multiple modules/services; a configured framework with only 1–2 trivial tests is Basic.

21. **`containerized`**: `"Yes"` or `"No"`. Check for `Dockerfile`, `docker-compose.yml`, `.dockerignore`, Kubernetes manifests, or Helm charts at the root or in `deploy/`/`infra/`. A Docker config used only for a local dev database still counts as Yes.

22. **`visibility_history`**: One of `"Always Private"` / `"Currently Private, Previously Public"` / `"Public"` / `"Unknown"`. Report current visibility from the hosting API (GitLab/Bitbucket: `host_fields.visibility_history` from `repo_evidence.py`); if you cannot determine whether it was ever public in the past, use current visibility and flag the uncertainty in `measurement_notes` for the operator to confirm.

23. **`docstring_ratio`**: Fraction of functions/methods/classes with documentation comments (Python docstrings, JSDoc, Javadoc, Go doc comments, Rust doc comments, C# XML comments) immediately following the declaration, as a decimal 0.00–1.00. Inline comments do NOT count. For multi-language repos, weight by function count. If full automated measurement is infeasible, estimate from a sample of 10+ representative files and note the sampling in `measurement_notes`. Getters/setters and trivial 1–2 line functions may be excluded from the denominator.

24. **`readme_quality`**: One of `"None"` / `"Basic"` / `"Detailed"` / `"Comprehensive"`, assessed on the default branch at the latest commit:
    - None: no README, or empty/placeholder/framework-default content
    - Basic: project name and brief description
    - Detailed: setup instructions, usage examples, architecture overview
    - Comprehensive: Detailed plus additional docs (CONTRIBUTING.md, API docs, ADRs, docs/ directory, wiki)

25. **`issue_tracker`**: A rating; the measured share of ticket-linked commits is field 32. One of `"None"` / `"Basic"` / `"Linked to Commits"` / `"Full+Design Docs"`. Check commit messages and PR descriptions for issue references (`Fixes #123`, `JIRA-456`); check for `docs/` or `rfcs/` directories with design documents. Issue references in commit messages count as "Linked to Commits" even if the tracker platform itself is inaccessible.

26. **`avg_function_length`**: Mean lines per function/method across the codebase, via static analysis or `scc --by-file`-assisted estimation; weighted average for multi-language repos. `0` if unmeasurable (note why).

27. **`token_count`**: Approximate token count of all source text (after global exclusions). Use a standard BPE tokenizer if available (e.g. `tiktoken`); otherwise estimate as total UTF-8 bytes of source text ÷ 4 and record the method in `measurement_notes`.

28. **`measurement_notes`**: Array of strings: any tool substitutions, sampling-based estimates, unmeasurable fields, fallbacks used, or judgment calls (e.g. fork reclassification) for this repository. It must always include the three evidence lines from `repo_evidence.py`, which start with `Q ci_checks_on_prs=`, `R deployment_infrastructure=` and `S monitoring_observability=`, plus everything in its `computed_fields.notes`.

Fields 29–32 come after `measurement_notes` so that existing columns keep their positions. Take all four from `computed_fields` in the `repo_evidence.py` output. They use the default branch and commit author dates in UTC; commits dated before 1990 or in the future (broken clocks, bad imports) are ignored and noted.

29. **`first_commit_date`**: Date of the earliest commit on the default branch, as `"YYYY-MM-DD"`. Shows how long the history runs.

30. **`last_commit_date`**: Date of the latest commit on the default branch, as `"YYYY-MM-DD"`. Shows whether recent work is newer than a model's training cutoff.

31. **`active_months`**: Number of calendar months with at least one commit on the default branch. This is the same month count that field 17 uses.

32. **`ticket_linked_commit_ratio`**: Share of commits that reference a ticket, as a decimal 0.00–1.00. Uses the same commits as `non_merge_commit_count` (no merges, no reverts).
    - A commit counts as linked if its message (subject or body) references a ticket. Examples: Jira/Linear-style keys (`PAY-123`, `ENG-42`), issue references (`#123`, `Fixes #123`, `owner/repo#123`), Azure Boards (`AB#123`), or a link to an issue, work item, epic or Jira ticket.
    - These do not count:
      - pull request numbers (`(#123)` added by squash merges, `Merge pull request #123`, `(pull request #123)`, `See merge request …`);
      - standards and versions (`UTF-8`, `SHA-256`, `ISO-8601`, `CVE-…`, `PR-…`);
      - colour codes (`#fff`, `#000`).

## Using repo_evidence.py (fields 10, 17, 18, 19, 29–32; on GitLab/Bitbucket also 9, 15, 16, 22)

- Run it once per repository after cloning:
  `python3 repo_evidence.py --path <path-to-clone> > evidence_<repo>.json`
  It reads the host (GitHub, GitLab or Bitbucket) and the repo name from the clone's `origin` URL; pass `--host` and `--repo` if that URL is different. It prints JSON with the three values, three `measurement_notes` lines, and an `evidence` block listing the files, PRs and checks behind each answer. It makes about 50–200 read-only API calls per repository (more on GitLab, where MR approvals are read).
- Copy the three values into the repo's object. Append the three lines to its `measurement_notes`.
- On every host the output also has `computed_fields` (`total_source_files`, `first_commit_date`, `last_commit_date`, `active_months`, `ticket_linked_commit_ratio`, `notes`). Use these for fields 10 and 29–32, and append `computed_fields.notes` to `measurement_notes`.
- On GitLab and Bitbucket the output also has `host_fields` (`is_fork`, `total_pr_count`, `reviewed_pr_count`, `visibility_history`, `notes`). Use these for fields 9, 15, 16 and 22, and append `host_fields.notes` to `measurement_notes`.
- Change a value only when you have clear evidence the script cannot see, such as another repo or platform settings. In that case add a note: `"Q/R/S override: <field> <old> -> <new> because <evidence>"`.
- If the script cannot run at all, answer the same numbered questions by hand, apply the same tiers and fallbacks, and say so in `measurement_notes`. Never leave these fields null.

## Output format

Return one JSON object as your final answer, and also write it to `repo_metrics.json`:

```json
{
  "organizations_scanned": ["acme"],
  "total_repos_discovered": 47,
  "skipped_repos": [{"repo_name": "acme/empty-sandbox", "reason": "no commits"}],
  "repos": [ ... one object per analyzed repository ... ]
}
```

Rules:

- Each entry in `repos` contains exactly the 32 keys above, in that order (1–28, then 29–32).
- Numbers as JSON numbers (no thousands separators); ratios as decimals between 0.00 and 1.00; enum fields must use the exact strings listed.
- No extra keys, no omitted keys, no nulls. Use the fallbacks from "Hard rules" plus a note in `measurement_notes` when something cannot be measured.
- `total_repos_discovered` = number of analyzed repos + number of skipped repos.

Example object:

```json
{
  "repo_name": "acme/payments-api",
  "description": "Fintech payment-processing API service in Go with a React admin dashboard. PR review data unavailable before 2021 migration from Bitbucket.",
  "raw_loc": 412083,
  "logical_loc": 301442,
  "dependency_dirs_loc": 0,
  "publicly_available_loc": 12450,
  "auto_generated_loc": 48210,
  "duplication_ratio": 0.11,
  "is_fork": false,
  "total_source_files": 3120,
  "primary_language": "Go",
  "language_distribution": {"Go": 0.68, "TypeScript": 0.24, "Shell": 0.05, "SQL": 0.03},
  "non_merge_commit_count": 14522,
  "unique_contributors": 38,
  "total_pr_count": 4210,
  "reviewed_pr_count": 3980,
  "ci_checks_on_prs": "Yes",
  "deployment_infrastructure": "Full CI-CD",
  "monitoring_observability": "APM+Alerting",
  "test_suite_presence": "Comprehensive",
  "containerized": "Yes",
  "visibility_history": "Always Private",
  "docstring_ratio": 0.42,
  "readme_quality": "Detailed",
  "issue_tracker": "Linked to Commits",
  "avg_function_length": 14.2,
  "token_count": 4100000,
  "measurement_notes": [
    "token_count estimated as source bytes / 4",
    "docstring_ratio sampled from 25 files",
    "Q ci_checks_on_prs=Yes: 38 of 40 sampled PRs from the last ~13 months had CI checks; older months judged from CI config history because GitHub deletes check data after ~400 days (.github/workflows/ci.yml); CI on PRs covered 91% of 64 active months",
    "R deployment_infrastructure=Full CI-CD: automated deploy (deploy step in CI (.github/workflows/deploy.yml)) with tests in the pipeline (.github/workflows/ci.yml); no IaC, staging, rollback or blue-green evidence for Enterprise",
    "S monitoring_observability=APM+Alerting: found Datadog (go.mod), Sentry (web/package.json)"
  ],
  "first_commit_date": "2018-03-12",
  "last_commit_date": "2026-10-28",
  "active_months": 98,
  "ticket_linked_commit_ratio": 0.64
}
```

## How to work

Work through the repositories one at a time, or in parallel. Spin up as many subagents as you can, for example one per repository, to compute the data efficiently. If a repository fails to clone or a metric fails after reasonable retries, fill what you can using the fallbacks, record the failure in `measurement_notes`, and continue to the next repository rather than stopping.

When all repositories are done:

1. Write `repo_metrics.json`.
2. Run `python3 check_repo_metrics.py repo_metrics.json`.
3. Fix every ERROR it prints and re-run it until it reports 0 errors.
4. Return the final JSON.

Before sharing `repo_metrics.json` outside the company, replace `repo_name` with a neutral ID (`repo-001`, ...) and remove company, client and product names from `description` and `measurement_notes` if the owner wants to stay anonymous.
