# Metadata fields and why buyers ask for them

These are the fields AI labs, data marketplaces and brokers asked for in real codebase licensing conversations in late 2026. The script fills the first table. The owner answers the second (see `owner-questions.md`).

## Computed by `collect_repo_metadata.py`

| Field | What it is | Why buyers ask |
|---|---|---|
| `code_lines`, `languages`, `primary_language` | Non-blank lines of tracked source, by language | Price is often quoted per million lines, by language |
| `code_files` | Source files counted | "How many programs?" (COBOL, Fortran) |
| `generated_or_compiled_files`, `generated_mb` | Compiler listings, object files, minified bundles, and source files that are one huge line (embedded base64 or wasm) | Buyers re-count and reject totals that include listings or build output |
| `vendored_files`, `vendored_mb`, `lock_files` | Third-party code inside the repo | Only first-party code can be licensed |
| `commits_non_merge`, `merge_commits` | Commit counts across all branches | Size of the change history, the part models learn from |
| `first_commit`, `last_commit`, `years_of_history`, `active_months` | Span and density of development | Long, steady history is worth more than a one-off import |
| `contributors`, `top_contributor_share`, `bot_commits` | Distinct human committers and concentration | Team-built code with review is preferred; also a rights question |
| `commits_pre_2022`, `share_pre_2022`, `commits_after_chatgpt` | Timing of the work | Signals human-written code before AI coding tools were common |
| `ai_coauthor_commits`, `ai_coauthor_share` | Commits tagged as co-authored by an AI tool | Many buyers want mainly human-written code |
| `tags`, `branches`, `submodules` | Releases and structure | Saved releases help identify the production version |
| `test_files`, `test_line_share` | Test code present | Tests make code usable for evaluation tasks |
| `doc_files`, `doc_lines` | Documentation present | Specs and docs raise value |
| `build_files`, `ci` | Build scripts and CI | Shows the code builds; buyers ask for build scripts |
| `open_source_license_file` | An OSS licence file was found | Open-source code is not exclusive or proprietary data |
| `possible_secrets`, `emails_in_code`, `env_files_tracked`, `key_or_cert_files_tracked` | Pattern counts for keys, tokens and emails in code; tracked `.env`, `.pem`, `.key` and similar files | Must be cleaned before any sample goes out |
| `prs_total`, `prs_merged` (`--github`) | Pull request counts | Some buyers pay per repo with 1,000+ merged PRs |
| `pr_sample_with_description`, `pr_sample_with_review`, `pr_sample_review_threads_avg` (`--github`) | Share of recent merged PRs with a description and with reviews | PR descriptions and review comments are valuable training signal |
| `issues`, `releases`, `github_private`, `github_fork` (`--github`) | Issue tracker and repo status | Forks and public repos are worth less |
| `meets_bar` | Meets all four thresholds (default 2 years, 10,000 lines, 1,000 commits, 5 contributors) | A common first screen |
| `version_control` | `git` or `none` (`--plain` mode) | "Is there version control or change history?" |

## Answered by the owner

| Question | Why buyers ask |
|---|---|
| Legal owner of the code, and who signs a licence | Contract party; must hold the rights |
| Who wrote it: employees, contractors, client projects | Client work usually belongs to the client |
| Third-party, purchased or generated code included | Can't license what you don't own |
| Licensed or offered to anyone else in the last 12 months | Exclusivity and value |
| Exclusive or non-exclusive; any restrictions | Some buyers only take exclusive licences |
| Current production version; is it still live | "Which version is in production?" |
| Users or customers, and industries | Domain value |
| Compiler, dialect and version (legacy code) | Needed to build and evaluate |
| Original source for anything that only exists as listings | Listings are not source |
| Personal or customer data in the repos | Cleaning scope and privacy law |
| A manifest per codebase | Some buyers QC a manifest before any call |
