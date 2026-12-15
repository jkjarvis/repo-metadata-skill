# repo-metadata: describe your codebases without sharing code

An agent skill (Claude Code, Codex and other agents that read `SKILL.md`) and a standalone Python script that build the metadata inventory AI labs and data buyers ask for before they price a codebase: lines of code by language, commit history, contributors, pull requests and reviews, AI-assisted share, generated and vendored files, and secrets risk.

It runs on your machine, reads only git history and file names and sizes, and writes counts. No source code, author names or emails leave your computer.

## Why

If you are licensing private code as AI training data, or answering due-diligence questions, buyers ask the same things every time:

- How many lines of **your own** code, in which languages? (Not vendored libraries, lock files or compiler listings.)
- How long is the history, how many commits and contributors?
- How many merged pull requests, and do they have descriptions and review comments?
- How much was written before AI coding tools, and how much is tagged as AI co-authored?
- Is there version control, tests, build scripts, documentation?
- Who owns it, who wrote it, and has it been licensed before?

This skill answers the first five from the repos themselves and gives you a checklist for the rest. The full field list, with the reason buyers ask for each, is in [`skills/repo-metadata/reference/metadata-fields.md`](skills/repo-metadata/reference/metadata-fields.md).

## Two modes

- **Quick inventory** (`collect_repo_metadata.py`): one command over a folder of repos, producing a readable `summary.md` plus CSV and JSON. Good for a first conversation with a buyer.
- **Detailed metrics** (`reference/full-metrics-spec.md`): the 32-field per-repository `repo_metrics.json` some buyers require: logical and raw LOC, dependency, public and auto-generated LOC, duplication, PR review and CI coverage, deployment, monitoring, tests, docstrings, README quality, ticket links, token count and activity dates. Run by an agent with the helper scripts `repo_evidence.py` and `check_repo_metrics.py`. Ask your agent: *"Use the repo-metadata skill to produce repo_metrics.json for the acme org on GitHub."*

## Use it as a script

Requires Python 3.9+ and git. `--github` also needs the [GitHub CLI](https://cli.github.com/) logged in.

```bash
git clone https://github.com/jkjarvis/repo-metadata-skill
python3 repo-metadata-skill/skills/repo-metadata/scripts/collect_repo_metadata.py ~/code --out ./repo-metadata
```

| Option | What it does |
|---|---|
| `--github` | Adds pull request, review, issue and release counts for GitHub remotes |
| `--plain` | Treats each folder as one codebase without git (legacy COBOL, Fortran, RPG): file and line counts only |
| `--anonymise` | Replaces repo names and remotes with `repo-001`, `repo-002` ... |
| `--no-secret-scan` | Skips counting possible keys, tokens and emails in code |
| `--bar-years`, `--bar-lines`, `--bar-commits`, `--bar-contributors` | Thresholds for the "meets bar" flag (defaults 2, 10,000, 1,000, 5) |

It writes three files to `--out`:

- `summary.md`: portfolio totals, languages, one row per repo, and anything to check before sharing
- `repos.csv` and `repos.json`: every field for every repo

See [`examples/summary.md`](examples/summary.md) for a sample.

## Use it as an agent skill

Copy the skill folder into your agent's skills directory, for example for Claude Code:

```bash
cp -r repo-metadata-skill/skills/repo-metadata ~/.claude/skills/
```

Then ask: *"Build a metadata inventory of the repos in ~/code for a licensing conversation."* The agent runs the script, reads the summary, asks you the owner questions in [`owner-questions.md`](skills/repo-metadata/reference/owner-questions.md), and flags the gaps buyers will ask about.

## What it counts, and what it doesn't

- **Lines of own code:** non-blank lines in tracked source files. Vendored folders (`node_modules`, `vendor`, `dist`, `build` ...), lock files, minified files and compiled output are excluded and counted separately.
- **Generated or compiled files:** compiler listings (`.lst`), object files, minified bundles. In legacy code, listings can outnumber real source many times over, and buyers reject totals that include them.
- **AI co-author share:** commits whose message has a `Co-authored-by:` trailer naming an AI tool. Untagged AI-assisted code is invisible, so this is a floor, not a total.
- **Contributors:** distinct commit emails, bots excluded. They are hashed in memory and never written out.
- **Possible secrets:** pattern matches for common keys and tokens in code, plus tracked `.env`, `.pem` and `.key` files. A non-zero count means "check before sharing".

## About

Built by [Datadhara](https://datadhara.in/?utm_source=github&utm_medium=referral&utm_campaign=repo-metadata), which licenses private codebases and business records to AI labs on behalf of the companies that own them. The field list comes from what buyers actually asked for in those deals. If you want to know what your code could be worth, see [license your codebase](https://datadhara.in/license-your-codebase?utm_source=github&utm_medium=referral&utm_campaign=repo-metadata).

MIT licensed.
