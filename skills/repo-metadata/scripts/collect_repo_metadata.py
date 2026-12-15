#!/usr/bin/env python3
"""Collect metadata about every git repository under one or more folders.

Reads git history and file names/sizes only. It never prints, copies or uploads
source code. Author names and emails are never written out: contributors are
counted, not listed.

Usage:
    python3 collect_repo_metadata.py ~/code ~/work/legacy --out ./repo-metadata
    python3 collect_repo_metadata.py ~/code --github   # adds PR stats via the gh CLI

Outputs (in --out): repos.csv, repos.json, summary.md
Standard library only. Needs git on PATH; --github needs an authenticated gh CLI.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

# ---------------------------------------------------------------- file classes
LANG = {
    # modern
    ".py": "Python", ".ipynb": "Jupyter", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript", ".java": "Java", ".kt": "Kotlin",
    ".kts": "Kotlin", ".scala": "Scala", ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".php": "PHP",
    ".cs": "C#", ".fs": "F#", ".vb": "Visual Basic", ".c": "C", ".h": "C/C++ header", ".cc": "C++",
    ".cpp": "C++", ".cxx": "C++", ".hpp": "C++ header", ".m": "Objective-C", ".mm": "Objective-C++",
    ".swift": "Swift", ".dart": "Dart", ".lua": "Lua", ".r": "R", ".jl": "Julia", ".ex": "Elixir",
    ".exs": "Elixir", ".erl": "Erlang", ".clj": "Clojure", ".hs": "Haskell", ".ml": "OCaml",
    ".sql": "SQL", ".sh": "Shell", ".bash": "Shell", ".ps1": "PowerShell", ".vue": "Vue", ".svelte": "Svelte",
    ".html": "HTML", ".css": "CSS", ".scss": "SCSS", ".less": "LESS", ".sol": "Solidity", ".tf": "Terraform",
    ".gd": "GDScript", ".uc": "UnrealScript", ".shader": "Shader", ".hlsl": "Shader", ".glsl": "Shader",
    ".astro": "Astro", ".mdx": "MDX", ".cshtml": "Razor", ".razor": "Razor", ".prisma": "Prisma",
    ".ets": "ArkTS", ".zig": "Zig", ".nim": "Nim", ".cr": "Crystal", ".v": "Verilog", ".sv": "SystemVerilog", ".vhd": "VHDL",
    ".proto": "Protobuf", ".graphql": "GraphQL", ".gql": "GraphQL", ".pl": "Perl", ".pm": "Perl",
    # legacy
    ".cbl": "COBOL", ".cob": "COBOL", ".cobol": "COBOL", ".cpy": "COBOL copybook", ".cpb": "COBOL copybook",
    ".jcl": "JCL", ".prc": "JCL proc", ".pli": "PL/I", ".pl1": "PL/I", ".asm": "Assembler", ".mac": "Assembler macro",
    ".rpg": "RPG", ".rpgle": "RPG", ".sqlrpgle": "RPG", ".clp": "CL", ".clle": "CL", ".nat": "Natural",
    ".f": "Fortran", ".for": "Fortran", ".f77": "Fortran", ".f90": "Fortran", ".f95": "Fortran",
    ".f03": "Fortran", ".f08": "Fortran", ".inc": "Include", ".pas": "Pascal", ".dpr": "Delphi",
    ".bas": "BASIC", ".frm": "Visual Basic form", ".abap": "ABAP", ".4gl": "Informix 4GL", ".prg": "Clipper/xBase",
    ".ada": "Ada", ".adb": "Ada", ".ads": "Ada", ".scr": "Screen definition", ".psf": "AcuBench design",
}
DOC_EXT = {".md", ".rst", ".txt", ".adoc", ".pdf", ".docx", ".doc"}
CONFIG_EXT = {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml", ".gradle", ".properties", ".env"}
# compiler output, listings, minified and lock files: counted separately, never as source
GENERATED_EXT = {".lst", ".lis", ".map", ".min.js", ".min.css", ".pyc", ".class", ".o", ".obj", ".exe",
                 ".dll", ".so", ".dylib", ".jar", ".war", ".acu", ".idy", ".int", ".gnt", ".lib", ".a"}
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "Pipfile.lock",
              "composer.lock", "Gemfile.lock", "Cargo.lock", "go.sum", "bun.lockb"}
VENDOR_DIRS = {"node_modules", "vendor", "third_party", "third-party", "thirdparty", "external", "deps",
               "bower_components", "Pods", "Carthage", ".venv", "venv", "site-packages", "dist", "build",
               "out", "target", "bin", "obj", ".next", ".nuxt", "coverage", "Library", "Packages"}
BUILD_FILES = {"Makefile", "CMakeLists.txt", "package.json", "pom.xml", "build.gradle", "build.gradle.kts",
               "setup.py", "pyproject.toml", "Cargo.toml", "go.mod", "Gemfile", "composer.json",
               "build.xml", "Dockerfile", "docker-compose.yml", "BUILD", "WORKSPACE", "meson.build",
               "SConstruct", "Rakefile", "mix.exs", "pubspec.yaml", ".csproj", ".sln", ".vcxproj"}
CI_PATHS = (".github/workflows/", ".gitlab-ci.yml", ".circleci/", "Jenkinsfile", "azure-pipelines.yml",
            ".travis.yml", "bitbucket-pipelines.yml", ".buildkite/")
OSS_LICENSE_HINTS = re.compile(r"\b(MIT License|Apache License|GNU (GENERAL|LESSER|AFFERO) PUBLIC LICENSE|"
                               r"BSD \d-Clause|Mozilla Public License|ISC License|Unlicense|"
                               r"Redistribution and use in source and binary forms|Permission is hereby granted, free of charge)", re.I)
AI_COAUTHOR = re.compile(r"co-authored-by:.*\b(copilot|claude|anthropic|chatgpt|openai|codex|cursor|devin|"
                         r"aider|gemini|windsurf|codeium|sweep|tabnine|amazon q|codewhisperer|replit|bolt|lovable)\b", re.I)
BOT_AUTHOR = re.compile(r"(\[bot\]|dependabot|renovate|github-actions|greenkeeper|snyk-bot|semantic-release)", re.I)
SECRET_PATTERNS = [
    re.compile(rb"AKIA[0-9A-Z]{16}"),                                  # AWS access key
    re.compile(rb"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(rb"\bghp_[A-Za-z0-9]{36}\b"),                           # GitHub token
    re.compile(rb"\bxox[abp]-[A-Za-z0-9-]{10,}"),                      # Slack token
    re.compile(rb"\bsk_live_[A-Za-z0-9]{20,}"),                        # Stripe live key
    re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b"),                         # Google API key
]
KEY_FILE_EXT = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".ppk", ".asc", ".gpg"}
EMAIL_RE = re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CHATGPT_RELEASE = dt.date(2022, 11, 30)
MAX_SCAN_BYTES = 2_000_000  # skip reading files larger than this for line counts / scans


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 600) -> str:
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                           errors="replace")
        return r.stdout if r.returncode == 0 else ""
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""


def find_repos(roots: list[Path], max_depth: int) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        root = root.expanduser().resolve()
        if (root / ".git").exists():
            found.append(root)
            continue
        for dirpath, dirnames, _ in os.walk(root):
            depth = len(Path(dirpath).relative_to(root).parts)
            if ".git" in dirnames:
                found.append(Path(dirpath))
                dirnames[:] = []          # don't descend into a repo (submodules are reported per repo)
                continue
            dirnames[:] = [d for d in dirnames if d not in VENDOR_DIRS and not d.startswith(".")]
            if depth >= max_depth:
                dirnames[:] = []
    return sorted(set(found))


def ext_of(name: str) -> str:
    low = name.lower()
    for multi in (".min.js", ".min.css"):
        if low.endswith(multi):
            return multi
    return os.path.splitext(low)[1]


def is_vendored(path: str) -> bool:
    return any(part in VENDOR_DIRS for part in path.split("/")[:-1])


def count_lines(data: bytes) -> int:
    return sum(1 for line in data.splitlines() if line.strip())


def remote_host(repo: Path) -> tuple[str, str]:
    url = run(["git", "remote", "get-url", "origin"], repo).strip()
    if not url:
        return "", ""
    m = re.search(r"(?:@|//)([^/:]+)[:/]([^/]+)/([^/]+?)(?:\.git)?$", url)
    if not m:
        return "", ""
    return m.group(1), f"{m.group(2)}/{m.group(3)}"


def git_stats(repo: Path) -> dict:
    fmt = "%H%x1f%ae%x1f%an%x1f%ad%x1f%P%x1f%B%x1e"
    log = run(["git", "log", "--all", "--date=short", f"--format={fmt}"], repo, timeout=1800)
    commits = [c for c in log.split("\x1e") if c.strip()]
    authors, human_authors = Counter(), Counter()
    dates: list[dt.date] = []
    merges = ai = bots = pre2022 = post_chatgpt = 0
    for c in commits:
        parts = c.strip("\n").split("\x1f")
        if len(parts) < 6:
            continue
        _h, email, name, date_s, parents, body = parts[:6]
        try:
            d = dt.date.fromisoformat(date_s[:10])
        except ValueError:
            continue
        if len(parents.split()) > 1:
            merges += 1
            continue
        key = hashlib.sha256((email or name).lower().encode()).hexdigest()[:12]
        authors[key] += 1
        if BOT_AUTHOR.search(name + " " + email):
            bots += 1
        else:
            human_authors[key] += 1
        if AI_COAUTHOR.search(body):
            ai += 1
        dates.append(d)
        if d < dt.date(2022, 1, 1):
            pre2022 += 1
        if d >= CHATGPT_RELEASE:
            post_chatgpt += 1
    n = len(dates)
    top_share = (max(human_authors.values()) / sum(human_authors.values())) if human_authors else 0
    first, last = (min(dates), max(dates)) if dates else (None, None)
    years = round(((last - first).days / 365.25), 1) if first else 0
    tags = len([t for t in run(["git", "tag"], repo).splitlines() if t.strip()])
    branches = len([b for b in run(["git", "branch", "-a"], repo).splitlines() if b.strip()])
    active_months = len({(d.year, d.month) for d in dates})
    return {
        "commits_non_merge": n, "merge_commits": merges, "contributors": len(human_authors),
        "bot_commits": bots, "top_contributor_share": round(top_share, 2),
        "first_commit": first.isoformat() if first else "", "last_commit": last.isoformat() if last else "",
        "years_of_history": years, "active_months": active_months,
        "commits_pre_2022": pre2022, "share_pre_2022": round(pre2022 / n, 2) if n else 0,
        "commits_after_chatgpt": post_chatgpt,
        "ai_coauthor_commits": ai, "ai_coauthor_share": round(ai / n, 3) if n else 0,
        "tags": tags, "branches": branches,
    }


def list_files(folder: Path, use_git: bool) -> list[str]:
    if use_git:
        return [f for f in run(["git", "ls-files", "-z"], folder).split("\0") if f]
    out = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for fn in filenames:
            out.append(str((Path(dirpath) / fn).relative_to(folder)).replace(os.sep, "/"))
    return out


def file_stats(repo: Path, scan_secrets: bool, use_git: bool = True) -> dict:
    files = list_files(repo, use_git)
    lang_lines, lang_files = Counter(), Counter()
    vendored_files = generated_files = lock_files = 0
    vendored_bytes = generated_bytes = 0
    test_files = test_lines = doc_files = doc_lines = config_files = 0
    build = set()
    ci = False
    oss_license = ""
    secrets = emails_in_code = env_files = key_files = 0
    other_ext = Counter()
    total_bytes = 0
    for f in files:
        p = repo / f
        try:
            size = p.stat().st_size
        except OSError:
            continue
        total_bytes += size
        base = os.path.basename(f)
        ext = ext_of(base)
        if any(f.startswith(c) or f == c.rstrip("/") for c in CI_PATHS):
            ci = True
        if base in BUILD_FILES or ext in {".csproj", ".sln", ".vcxproj"}:
            build.add(base if base in BUILD_FILES else ext)
        if base.lower() in {"license", "license.md", "license.txt", "copying"} and size < 200_000:
            try:
                m = OSS_LICENSE_HINTS.search(p.read_text(errors="ignore")[:5000])
                hit = m.group(1) if m else ""
                oss_license = ("BSD-style" if hit.lower().startswith("redistribution") else
                               "MIT-style" if hit.lower().startswith("permission is hereby") else hit) or "custom/proprietary"
            except OSError:
                pass
        if base == ".env" or base.startswith(".env."):
            env_files += 1
        if ext in KEY_FILE_EXT or base in {"id_rsa", "id_ed25519", "id_dsa"}:
            key_files += 1
        if base in LOCK_FILES:
            lock_files += 1
            continue
        if is_vendored(f):
            vendored_files += 1
            vendored_bytes += size
            continue
        if ext in GENERATED_EXT:
            generated_files += 1
            generated_bytes += size
            continue
        is_test = bool(re.search(r"(^|/)(tests?|__tests__|spec|specs)(/|$)|(_test|\.test|\.spec|_spec)\.", f, re.I))
        data = b""
        if size <= MAX_SCAN_BYTES and (ext in LANG or ext in DOC_EXT or is_test):
            try:
                data = p.read_bytes()
            except OSError:
                data = b""
            if b"\0" in data[:4096]:
                data = b""
        if ext in LANG and data and len(data) / max(data.count(b"\n"), 1) > 400:
            # one huge line (embedded wasm/base64, bundled output): treat as generated, not own code
            generated_files += 1
            generated_bytes += size
            continue
        if ext in LANG:
            n = count_lines(data)
            lang = LANG[ext]
            lang_lines[lang] += n
            lang_files[lang] += 1
            if is_test:
                test_files += 1
                test_lines += n
            if scan_secrets and data:
                secrets += sum(len(rx.findall(data)) for rx in SECRET_PATTERNS)
                emails_in_code += len(EMAIL_RE.findall(data))
        elif ext in DOC_EXT:
            doc_files += 1
            doc_lines += count_lines(data) if ext in {".md", ".rst", ".txt", ".adoc"} else 0
        elif ext in CONFIG_EXT:
            config_files += 1
        else:
            other_ext[ext or "(none)"] += 1
    code_lines = sum(lang_lines.values())
    top_langs = "; ".join(f"{l} {n}" for l, n in lang_lines.most_common(6))
    submodules = len([l for l in run(["git", "config", "--file", ".gitmodules", "--get-regexp", "path"],
                                     repo).splitlines() if l.strip()]) if use_git else 0
    return {
        "tracked_files": len(files), "size_mb": round(total_bytes / 1e6, 1),
        "code_lines": code_lines, "code_files": sum(lang_files.values()), "languages": top_langs,
        "primary_language": lang_lines.most_common(1)[0][0] if lang_lines else "",
        "test_files": test_files, "test_line_share": round(test_lines / code_lines, 2) if code_lines else 0,
        "doc_files": doc_files, "doc_lines": doc_lines, "config_files": config_files,
        "build_files": "; ".join(sorted(build)), "ci": ci,
        "vendored_files": vendored_files, "vendored_mb": round(vendored_bytes / 1e6, 1),
        "generated_or_compiled_files": generated_files, "generated_mb": round(generated_bytes / 1e6, 1),
        "lock_files": lock_files, "submodules": submodules,
        "open_source_license_file": oss_license,
        "possible_secrets": secrets if scan_secrets else "", "emails_in_code": emails_in_code if scan_secrets else "",
        "env_files_tracked": env_files, "key_or_cert_files_tracked": key_files,
        "other_file_types": "; ".join(f"{e} {n}" for e, n in other_ext.most_common(8)),
        "_lang_lines": dict(lang_lines), "_lang_files": dict(lang_files),
    }


def github_stats(slug: str) -> dict:
    """PR and issue counts via the gh CLI. Needs `gh auth login`. Returns {} on failure."""
    if not slug:
        return {}
    owner, name = slug.split("/", 1)
    q = """query($owner:String!,$name:String!){repository(owner:$owner,name:$name){
      isPrivate isFork stargazerCount
      merged:pullRequests(states:MERGED){totalCount}
      allprs:pullRequests{totalCount}
      issues{totalCount}
      releases{totalCount}}}"""
    out = run(["gh", "api", "graphql", "-f", f"query={q}", "-F", f"owner={owner}", "-F", f"name={name}"], timeout=120)
    try:
        r = json.loads(out)["data"]["repository"]
    except (ValueError, KeyError, TypeError):
        return {}
    stats = {"github_private": r["isPrivate"], "github_fork": r["isFork"], "stars": r["stargazerCount"],
             "prs_total": r["allprs"]["totalCount"], "prs_merged": r["merged"]["totalCount"],
             "issues": r["issues"]["totalCount"], "releases": r["releases"]["totalCount"]}
    # sample the latest 100 merged PRs for description and review depth
    q2 = """query($owner:String!,$name:String!){repository(owner:$owner,name:$name){
      pullRequests(states:MERGED,last:100){nodes{bodyText reviews{totalCount} reviewThreads{totalCount}}}}}"""
    out2 = run(["gh", "api", "graphql", "-f", f"query={q2}", "-F", f"owner={owner}", "-F", f"name={name}"], timeout=120)
    try:
        nodes = json.loads(out2)["data"]["repository"]["pullRequests"]["nodes"]
        if nodes:
            stats["pr_sample_with_description"] = round(sum(1 for n in nodes if len(n["bodyText"].strip()) > 20) / len(nodes), 2)
            stats["pr_sample_with_review"] = round(sum(1 for n in nodes if n["reviews"]["totalCount"] > 0) / len(nodes), 2)
            stats["pr_sample_review_threads_avg"] = round(sum(n["reviewThreads"]["totalCount"] for n in nodes) / len(nodes), 1)
    except (ValueError, KeyError, TypeError):
        pass
    return stats


def meets_bar(r: dict, bar: dict) -> bool:
    return (r.get("years_of_history", 0) >= bar["years"] and r.get("code_lines", 0) >= bar["lines"]
            and r.get("commits_non_merge", 0) >= bar["commits"] and r.get("contributors", 0) >= bar["contributors"])


def write_outputs(rows: list[dict], out: Path, bar: dict, anonymise: bool) -> None:
    out.mkdir(parents=True, exist_ok=True)
    public = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]
    if anonymise:
        for i, r in enumerate(public, 1):
            r["repo"] = f"repo-{i:03d}"
            r["remote"] = ""
            r["path"] = ""
    cols = list(dict.fromkeys(k for r in public for k in r))
    with open(out / "repos.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(public)
    (out / "repos.json").write_text(json.dumps(public, indent=2, default=str))

    n = len(rows)
    tot = lambda k: sum(r.get(k, 0) or 0 for r in rows)
    lang_total = Counter()
    for r in rows:
        lang_total.update(r.get("_lang_lines", {}))
    firsts = [r["first_commit"] for r in rows if r.get("first_commit")]
    lasts = [r["last_commit"] for r in rows if r.get("last_commit")]
    meet = [r for r in rows if r.get("meets_bar")]
    prs = [r for r in rows if "prs_merged" in r]
    lines = [
        "# Repository metadata summary", "",
        f"Generated {dt.date.today().isoformat()} by collect_repo_metadata.py. Metadata only: no source code, "
        "author names or emails are included.", "",
        "## Portfolio", "",
        "| Metric | Value |", "|---|---|",
        f"| Repositories | {n} |",
        f"| Lines of own code (non-blank, excl. vendored, generated, lock files) | {tot('code_lines'):,} |",
        f"| Non-merge commits | {tot('commits_non_merge'):,} |",
        f"| History | {min(firsts) if firsts else '-'} to {max(lasts) if lasts else '-'} |",
        f"| Commits before 2022 | {tot('commits_pre_2022'):,} |",
        f"| Commits with an AI co-author tag | {tot('ai_coauthor_commits'):,} |",
        f"| Repos meeting the bar ({bar['years']}+ yrs, {bar['lines']:,}+ lines, {bar['commits']:,}+ commits, {bar['contributors']}+ contributors) | {len(meet)} |",
    ]
    if prs:
        lines.append(f"| Merged pull requests (repos with GitHub data) | {sum(r['prs_merged'] for r in prs):,} |")
        lines.append(f"| Repos with 1,000+ merged PRs | {sum(1 for r in prs if r['prs_merged'] >= 1000)} |")
    lines += [f"| Generated or compiled files (listings, binaries, minified) | {tot('generated_or_compiled_files'):,} |",
              f"| Vendored / third-party files | {tot('vendored_files'):,} |", "",
              "Contributor counts are per repo and can overlap across repos.", "",
              "## Languages (lines of own code)", "", "| Language | Lines |", "|---|---|"]
    lines += [f"| {l} | {c:,} |" for l, c in lang_total.most_common(15)]
    lines += ["", "## Repositories", "",
              "| Repo | Primary language | Lines | Commits | Contributors | History | Years | AI co-author share | Merged PRs | Meets bar |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(public, key=lambda r: -(r.get("code_lines") or 0)):
        lines.append(f"| {r['repo']} | {r.get('primary_language','')} | {r.get('code_lines',0):,} | {r.get('commits_non_merge',0):,} | "
                     f"{r.get('contributors',0)} | {r.get('first_commit','')} to {r.get('last_commit','')} | {r.get('years_of_history',0)} | "
                     f"{r.get('ai_coauthor_share',0):.0%} | {r.get('prs_merged','-')} | {'yes' if r.get('meets_bar') else ''} |")
    flags = [r for r in public if r.get("possible_secrets") or r.get("env_files_tracked") or r.get("key_or_cert_files_tracked")
             or r.get("open_source_license_file") not in ("", "custom/proprietary")]
    if flags:
        lines += ["", "## Check before sharing anything", ""]
        for r in flags:
            bits = []
            if r.get("possible_secrets"):
                bits.append(f"{r['possible_secrets']} possible secrets (keys/tokens)")
            if r.get("env_files_tracked"):
                bits.append(f"{r['env_files_tracked']} .env file(s) tracked")
            if r.get("key_or_cert_files_tracked"):
                bits.append(f"{r['key_or_cert_files_tracked']} key or certificate file(s) tracked (.pem, .key ...)")
            if r.get("open_source_license_file") not in ("", "custom/proprietary"):
                bits.append(f"open-source licence file: {r['open_source_license_file']}")
            lines.append(f"- {r['repo']}: " + "; ".join(bits))
    (out / "summary.md").write_text("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("roots", nargs="+", type=Path, help="Folders that contain git repositories (searched recursively)")
    ap.add_argument("--out", type=Path, default=Path("repo-metadata"), help="Output folder (default ./repo-metadata)")
    ap.add_argument("--github", action="store_true", help="Add PR/issue counts via the gh CLI for GitHub remotes")
    ap.add_argument("--no-secret-scan", action="store_true", help="Skip counting possible secrets and emails in code")
    ap.add_argument("--anonymise", action="store_true", help="Replace repo names and remotes with repo-001, repo-002 ...")
    ap.add_argument("--plain", action="store_true",
                    help="Treat each root as one codebase without git (e.g. a legacy COBOL folder): file stats only, no history")
    ap.add_argument("--max-depth", type=int, default=4, help="How deep to look for repos under each root (default 4)")
    ap.add_argument("--bar-years", type=float, default=2)
    ap.add_argument("--bar-lines", type=int, default=10_000)
    ap.add_argument("--bar-commits", type=int, default=1_000)
    ap.add_argument("--bar-contributors", type=int, default=5)
    a = ap.parse_args()
    if not run(["git", "--version"]):
        print("git is not installed or not on PATH", file=sys.stderr)
        return 1
    bar = {"years": a.bar_years, "lines": a.bar_lines, "commits": a.bar_commits, "contributors": a.bar_contributors}
    if a.plain:
        rows = []
        for root in a.roots:
            root = root.expanduser().resolve()
            print(f"[plain] {root}", file=sys.stderr)
            row = {"repo": root.name, "path": str(root), "remote": "", "version_control": "none"}
            row.update(file_stats(root, scan_secrets=not a.no_secret_scan, use_git=False))
            row["meets_bar"] = False
            rows.append(row)
        write_outputs(rows, a.out, bar, a.anonymise)
        print(f"Wrote {a.out}/repos.csv, repos.json and summary.md for {len(rows)} folders.", file=sys.stderr)
        return 0
    repos = find_repos(a.roots, a.max_depth)
    if not repos:
        print("No git repositories found.", file=sys.stderr)
        return 1
    rows = []
    for i, repo in enumerate(repos, 1):
        print(f"[{i}/{len(repos)}] {repo}", file=sys.stderr)
        host, slug = remote_host(repo)
        row = {"repo": repo.name, "path": str(repo), "remote": f"{host}/{slug}" if host else "", "version_control": "git"}
        row.update(git_stats(repo))
        row.update(file_stats(repo, scan_secrets=not a.no_secret_scan))
        if a.github and host == "github.com":
            row.update(github_stats(slug))
        row["meets_bar"] = meets_bar(row, bar)
        rows.append(row)
    write_outputs(rows, a.out, bar, a.anonymise)
    print(f"Wrote {a.out}/repos.csv, repos.json and summary.md for {len(rows)} repositories.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
