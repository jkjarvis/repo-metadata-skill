#!/usr/bin/env python3
"""
repo_evidence.py

Computes, for ONE repository, the fields of the Codebase Metadata Prompt that
need git history or the hosting API, and shows the evidence behind each answer:

  Q  ci_checks_on_prs           "Yes" | "No"
  R  deployment_infrastructure  "None" | "Basic CI" | "Full CI-CD" | "Enterprise"
  S  monitoring_observability   "None" | "Basic" | "APM+Alerting" | "Full SRE"

Also: total_source_files, first_commit_date, last_commit_date, active_months,
ticket_linked_commit_ratio (all hosts), and is_fork, total_pr_count,
reviewed_pr_count, visibility_history (GitLab and Bitbucket).

It never answers null. With no evidence it gives the lowest value and says why.
Read-only: it never changes the repository or anything on GitHub. It prints
file paths and tool names only, never file contents or secret values.

Needs Python 3.8+ and git. No pip packages.
GitHub access (PR check history for Q, deployments for R): set GITHUB_TOKEN or
GH_TOKEN, or be logged in with the gh CLI. GitHub Enterprise Server: also set
GITHUB_API_URL, e.g. https://github.example.com/api/v3

Usage:
  python3 repo_evidence.py --repo OWNER/REPO --path /path/to/full/clone
  python3 repo_evidence.py --repo OWNER/REPO --path ./clone --no-api
      (--no-api: repo is not on GitHub, or there is no API access; decides
       from git history and files only)
Prints one JSON object to stdout.
"""
import argparse
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# --------------------------------------------------------------------------
# File classes
# --------------------------------------------------------------------------
SKIP_DIRS = {"node_modules", "vendor", "third_party", "third-party", "bower_components",
             "Pods", ".venv", "venv", "site-packages", "__pycache__", ".yarn", ".terraform"}
SKIP_DIRS_CODE = SKIP_DIRS | {"dist", "build", "target", "out", ".next", ".nuxt",
                              "coverage", "generated", "__generated__"}
LOCK_FILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json",
              "poetry.lock", "Pipfile.lock", "Cargo.lock", "go.sum", "Gemfile.lock",
              "composer.lock", "mix.lock", "pubspec.lock", "Podfile.lock",
              "packages.lock.json", "uv.lock"}
CODE_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".java", ".kt", ".kts",
            ".scala", ".go", ".rs", ".rb", ".php", ".cs", ".fs", ".vb", ".swift", ".m",
            ".mm", ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".ex", ".exs", ".erl",
            ".clj", ".dart", ".lua", ".pl", ".pm", ".r", ".jl", ".sh", ".bash", ".ps1",
            ".vue", ".svelte", ".groovy", ".hs", ".ml", ".elm"}
CONFIG_EXT = {".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".conf", ".tf", ".hcl",
              ".gradle", ".xml", ".properties", ".env", ".bicep"}
MANIFEST_NAMES = {"package.json", "Pipfile", "pyproject.toml", "setup.py", "setup.cfg",
                  "go.mod", "Gemfile", "Cargo.toml", "composer.json", "Podfile",
                  "pubspec.yaml", "build.gradle", "build.gradle.kts", "pom.xml", "mix.exs",
                  "Procfile"}

CI_EXACT = {
    ".gitlab-ci.yml": "GitLab CI", ".travis.yml": "Travis CI",
    "bitbucket-pipelines.yml": "Bitbucket Pipelines", ".drone.yml": "Drone",
    ".drone.yaml": "Drone", "appveyor.yml": "AppVeyor", ".appveyor.yml": "AppVeyor",
    "codemagic.yaml": "Codemagic", "bitrise.yml": "Bitrise", ".woodpecker.yml": "Woodpecker",
    "wercker.yml": "Wercker", ".cirrus.yml": "Cirrus CI",
    "cloudbuild.yaml": "Google Cloud Build", "cloudbuild.yml": "Google Cloud Build",
}
CI_PREFIX = {".circleci/": "CircleCI", ".buildkite/": "Buildkite", ".semaphore/": "Semaphore",
             ".teamcity/": "TeamCity", ".woodpecker/": "Woodpecker", ".gitlab/ci/": "GitLab CI",
             ".azure-pipelines/": "Azure Pipelines", ".tekton/": "Tekton"}
CI_PATHSPECS = [".github/workflows", ".gitlab-ci.yml", ".gitlab/ci", ".travis.yml", ".circleci",
                ":(glob)**/Jenkinsfile", ":(glob)**/azure-pipelines*.yml",
                "bitbucket-pipelines.yml", ".buildkite", ".drone.yml", "appveyor.yml",
                ".appveyor.yml", ".semaphore", ".woodpecker.yml", ".cirrus.yml"]

PLATFORM_FILES = {"vercel.json": "Vercel", "now.json": "Vercel", "netlify.toml": "Netlify",
                  "render.yaml": "Render", "fly.toml": "Fly.io", "railway.json": "Railway",
                  "railway.toml": "Railway", "amplify.yml": "AWS Amplify",
                  "appspec.yml": "AWS CodeDeploy", "appspec.yaml": "AWS CodeDeploy",
                  "Dockerrun.aws.json": "AWS Elastic Beanstalk", "zappa_settings.json": "Zappa",
                  ".platform.app.yaml": "Platform.sh", "Procfile": "Heroku-style Procfile",
                  "skaffold.yaml": "Skaffold", "app.yaml": "Google App Engine",
                  "firebase.json": "Firebase", "wrangler.toml": "Cloudflare Workers"}
GIT_INTEGRATED_PLATFORMS = {"Vercel", "Netlify", "Render", "AWS Amplify", "Railway"}

# --------------------------------------------------------------------------
# Patterns (matched on text with full-line comments removed)
# --------------------------------------------------------------------------
I, M = re.I, re.M
PR_TRIGGER_RE = re.compile(r"\b(pull_request|pull_request_target|merge_group)\b")
TEST_RE = re.compile(
    r"\b(pytest|py\.test|unittest|nose2?|tox|nox|jest|vitest|mocha|jasmine|karma|ava|cypress|"
    r"playwright|rspec|minitest|phpunit|pest|go\s+test|gotestsum|cargo\s+(test|nextest)|ctest|"
    r"mvn\b[^\n]*\b(test|verify)|gradlew?\b[^\n]*\b(test|check)|dotnet\s+test|swift\s+test|"
    r"xcodebuild\b[^\n]*\btest|flutter\s+test|mix\s+test|(npm|yarn|pnpm|bun)\s+(run\s+)?test[\w:-]*|"
    r"make\s+(test|check)\w*|terraform\s+(validate|plan)|kubeconform|kubeval|bats|run[-_]tests?)\b"
    r"|^\s*(?:[\w-]*[-_])?tests?(?:[-_][\w-]*)?:\s*$", I | M)
BUILD_RE = re.compile(
    r"\b((npm|yarn|pnpm|bun)\s+(run\s+)?build|tsc|webpack|vite\s+build|next\s+build|go\s+build|"
    r"cargo\s+build|mvn|gradlew?|dotnet\s+build|docker\s+build|docker/build-push-action|"
    r"bazel\s+build|xcodebuild|flutter\s+build|python\s+-m\s+build)\b|^\s*build[\w-]*:\s*$|"
    r"^\s*(?:-\s+)?(?:run:\s*)?make(?:\s+[\w./-]+)*\s*$|(?:&&|;)\s*make\b", I | M)
LINT_RE = re.compile(
    r"\b(lint\w*|eslint|flake8|ruff|pylint|black\s+--check|isort\s+--check|mypy|pyright|"
    r"golangci|go\s+vet|staticcheck|rubocop|standardrb|stylelint|clippy|cargo\s+fmt|ktlint|"
    r"detekt|checkstyle|spotless|phpcs|phpstan|psalm|shellcheck|hadolint|codeql|semgrep|sonar\w*|"
    r"super-linter|pre-commit|prettier\b[^\n]*--check)\b", I)
DEPLOY_RE = re.compile(
    r"(kubectl\s+(apply|set\s+image|rollout)|helm\s+(upgrade|install)|helmfile\s+(apply|sync)|"
    r"terraform\s+apply|terragrunt\s+(apply|run-all)|pulumi\s+up|cdk\s+deploy|sam\s+deploy|"
    r"serverless\s+deploy|\bsls\s+deploy|aws\s+(ecs\s+update-service|deploy\b|s3\s+sync|"
    r"lambda\s+update-function-code|cloudformation\s+(deploy|create-stack|update-stack)|"
    r"elasticbeanstalk)|\beb\s+deploy|gcloud\s+(run\s+deploy|app\s+deploy|functions\s+deploy|"
    r"deploy)|az\s+(webapp|containerapp|functionapp|deployment)\b|firebase\s+deploy|"
    r"vercel\b[^\n]*(--prod|deploy)|netlify\s+deploy|flyctl\s+deploy|\bfly\s+deploy|railway\s+up|"
    r"git\s+push\s+heroku|heroku\s+(container:release|releases)|akhileshns/heroku-deploy|"
    r"dokku|caprover|kamal\s+deploy|ansible-playbook|argocd\s+app\s+sync|docker\s+stack\s+deploy|"
    r"appleboy/ssh-action|easingthemes/ssh-deploy|aws-actions/amazon-ecs-deploy-task-definition|"
    r"aws-actions/aws-cloudformation-github-deploy|google-github-actions/deploy-\w+|"
    r"azure/webapps-deploy|azure/k8s-deploy|azure/functions-action|actions/deploy-pages|"
    r"peaceiris/actions-gh-pages|JamesIves/github-pages-deploy-action|amondnet/vercel-action|"
    r"nwtgck/actions-netlify|superfly/flyctl-actions|cloudflare/wrangler-action|"
    r"wrangler\s+(deploy|publish)|codedeploy|cap\s+\w+\s+deploy|"
    r"^\s*deploy[\w-]*:\s*$)", I | M)
PUBLISH_RE = re.compile(
    r"\b((npm|yarn|pnpm)\s+publish|twine\s+upload|pypa/gh-action-pypi-publish|poetry\s+publish|"
    r"flit\s+publish|uv\s+publish|cargo\s+publish|gem\s+push|mvn\b[^\n]*\bdeploy|"
    r"gradlew?\b[^\n]*\bpublish|goreleaser|semantic-release|changesets/action|"
    r"dotnet\s+nuget\s+push|pod\s+trunk\s+push)\b", I)
IMAGE_PUSH_RE = re.compile(r"\bdocker\s+push\b|docker/build-push-action|buildx\b[^\n]*--push", I)
ROLLBACK_RE = re.compile(r"\brollback\b|rollout\s+undo|helm\s+rollback|^\s*kind:\s*Rollout\b|"
                         r"auto_?rollback|autoRollback|deployment_circuit_breaker|"
                         r"rollback_on_failure", I | M)
PROGRESSIVE_RE = re.compile(r"blue[-_ ]?green|\bcanary\b|BlueGreen|trafficRouting|"
                            r"traffic_shift", I)
GITOPS_RE = re.compile(r"argoproj\.io|fluxcd\.io|kind:\s*HelmRelease", I)
K8S_RE = re.compile(r"^apiVersion:\s*\S+", M)
K8S_KIND_RE = re.compile(r"^kind:\s*\S+", M)
CFN_RE = re.compile(r"AWSTemplateFormatVersion|Transform:\s*AWS::Serverless|\"AWS::\w+::", I)
ENV_NAME_RE = re.compile(r"^\s*environment:[ \t]*(?:\n\s*name:[ \t]*)?['\"]?([A-Za-z][\w.-]*)", M)
STAGING_WORD_RE = re.compile(r"(^|[^a-z])(staging|stage|stg|preprod|pre-prod|uat|qa|sandbox)"
                             r"([^a-z]|$)", I)

NONCI_CHECK_RE = re.compile(
    r"(^|[^a-z])(cla|cla-assistant|dco|license/cla|labeler|label|labels|stale|welcome|greet\w*|"
    r"pr[-_ ]?size|size[-_ ]label|triage|assign|auto[-_ ]?assign|auto[-_ ]?merge|automerge|"
    r"mergify|kodiak|semantic|conventional|pr[-_ ]?title|title|wip|do[-_ ]not[-_ ]merge|"
    r"dependabot|renovate|release[-_ ]drafter|changeset-bot|allstar|backport|first-interaction|"
    r"lock)([^a-z]|$)", I)
TEST_CHECK_RE = re.compile(r"test|spec|unit|e2e|integration|pytest|jest|vitest|mocha|rspec|"
                           r"cypress|playwright|coverage|codecov", I)

PR_SUBJECT_RE = re.compile(r"^Merge pull request #\d+|\(#\d+\)\s*$|"
                           r"^Merged in .+\(pull request #\d+\)|^Merge branch '.+' into '.+'$")

# Monitoring tools. Matched in source code, dependency manifests, config files
# and .env templates. Markdown/docs and lock files are never scanned.
APM_TOOLS = [
    ("Sentry", r"@sentry/|sentry[_-]sdk|sentry\.init|sentry_dsn|getsentry/|sentry-ruby|"
               r"sentry-rails|sentry-laravel|sentry-go|sentry-java|io\.sentry|sentry-cocoa|"
               r"sentry_flutter|sentry-raven|\braven\.config"),
    ("Datadog", r"dd-trace|\bddtrace\b|@datadog/|datadog-api-client|datadog_checks|dd_api_key|"
                r"dd_agent_host|\bdatadog\b"),
    ("New Relic", r"\bnewrelic\b|new_relic_|newrelic\.ini|@newrelic/"),
    ("OpenTelemetry", r"opentelemetry|@opentelemetry/|otel_exporter_|otlp"),
    ("Prometheus", r"prometheus_client|prom-client|prometheus/client_golang|"
                   r"micrometer-registry-prometheus|prometheus-net|prometheus_exporter|"
                   r"prometheus-fastapi-instrumentator|django-prometheus|express-prom-bundle"),
    ("Honeycomb", r"honeycombio|honeycomb\.io|libhoney|honeycomb-beeline"),
    ("Jaeger", r"\bjaeger"),
    ("Zipkin", r"\bzipkin"),
    ("Elastic APM", r"elastic-apm|elasticapm|elastic_apm|@elastic/apm"),
    ("AppDynamics", r"appdynamics"),
    ("Dynatrace", r"dynatrace|(?<![a-z])oneagent"),  # not "cloneAgent"
    ("Bugsnag", r"bugsnag"),
    ("Rollbar", r"(?<![a-z])rollbar|pyrollbar"),  # not "scrollbar"
    ("Raygun", r"raygun"),
    ("Honeybadger", r"honeybadger"),
    ("AppSignal", r"appsignal"),
    ("Scout APM", r"scout_apm|scout-apm"),
    ("Azure Application Insights", r"applicationinsights|application-insights|appinsights_|"
                                   r"azure-monitor-opentelemetry"),
    ("Google Cloud Operations", r"google-cloud-error-reporting|@google-cloud/error-reporting|"
                                r"google-cloud-trace|@google-cloud/trace-agent|"
                                r"cloud\.google\.com/go/errorreporting|google-cloud-monitoring"),
    ("AWS X-Ray / CloudWatch metrics", r"aws-xray|aws_xray|xray-sdk|aws-embedded-metrics|"
                                       r"aws-lambda-powertools|aws_lambda_powertools"),
    ("Firebase Crashlytics", r"crashlytics"),
    ("LogRocket", r"logrocket"),
    ("Instana", r"instana"),
    ("Splunk / SignalFx", r"signalfx|splunk-otel"),
    ("Grafana", r"@grafana/faro|faro-web-sdk|\bgrafana\b"),
    ("StatsD", r"\bstatsd\b|hot-shots"),
]
APM_RES = [(name, re.compile(rx, I)) for name, rx in APM_TOOLS]
TRACING_RE = re.compile(r"opentelemetry|otlp|\bjaeger|\bzipkin|dd-trace|\bddtrace\b|aws-xray|"
                        r"xray-sdk|honeycombio|libhoney|elastic-apm|elasticapm|\bnewrelic\b|instana|"
                        r"dynatrace|google-cloud-trace|trace-agent|start_as_current_span|"
                        r"startActiveSpan|sentry[^\n]{0,80}traces_sample_rate|tracesSampleRate",
                        I)
ALERT_RE = re.compile(r"alertmanager|^\s*-?\s*alert:\s*\S|aws_cloudwatch_metric_alarm|"
                      r"AWS::CloudWatch::Alarm|datadog_monitor|newrelic_alert_policy|"
                      r"newrelic_nrql_alert_condition|google_monitoring_alert_policy|"
                      r"grafana_rule_group|kind:\s*PrometheusRule|sentry_issue_alert|"
                      r"sentry_metric_alert", I | M)
SLO_RE = re.compile(r"kind:\s*SLO\b|openslo|PrometheusServiceLevel|\bsloth\b|"
                    r"datadog_service_level_objective|google_monitoring_slo|"
                    r"newrelic_service_level|service_level_objective|^\s*slos?:\s*$", I | M)
DASHBOARD_RE = re.compile(r"datadog_dashboard|grafana_dashboard|newrelic_one_dashboard|"
                          r"aws_cloudwatch_dashboard|google_monitoring_dashboard|"
                          r"kind:\s*GrafanaDashboard|AWS::CloudWatch::Dashboard", I)
ONCALL_RE = re.compile(r"pagerduty|opsgenie|victorops|splunk_oncall|incident\.io|"
                       r"firehydrant|rootly", I)
LOGGING_RE = re.compile(
    r"console\.(log|error|warn|info|debug)|\blogging\.(getLogger|basicConfig|info|error|warning|"
    r"debug|exception)|\blogger\.(info|error|warn|warning|debug|exception)|\blog\.(Print\w*|Fatal\w*|"
    r"Info\w*|Error\w*|Warn\w*|Debug\w*|info|error|warn|debug)\b|\bprint\(|fmt\.(Print|Fprint)|"
    r"System\.(out|err)\.print|println!|eprintln!|\bwinston\b|\bpino\b|\bbunyan\b|log4j|slf4j|"
    r"logback|go\.uber\.org/zap|logrus|zerolog|serilog|\bNLog\b|monolog|loguru|structlog|"
    r"Rails\.logger|\bputs\b|error_log\(|NSLog|\bLog\.[deiwv]\(|\bLogger\b", I)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def git(path, *args):
    try:
        r = subprocess.run(["git", "-C", path] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=900)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def read_text(root, rel, limit=512 * 1024):
    fp = os.path.join(root, rel)
    try:
        if os.path.islink(fp) or not os.path.isfile(fp):
            return None
        with open(fp, "rb") as f:
            data = f.read(limit)
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", "replace")


def strip_comments(text):
    keep = []
    for line in text.splitlines():
        s = line.lstrip()
        if s.startswith("#") or s.startswith("//"):
            continue
        keep.append(line)
    return "\n".join(keep)


def in_skipped_dir(rel, skip):
    return any(part in skip for part in rel.split("/")[:-1])


def base_name(rel):
    return rel.rsplit("/", 1)[-1]


def ext_of(rel):
    b = base_name(rel)
    return os.path.splitext(b)[1].lower()


def month_key(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m")


def month_bounds(key):
    y, m = int(key[:4]), int(key[5:7])
    start = datetime(y, m, 1, tzinfo=timezone.utc).timestamp()
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    end = datetime(ny, nm, 1, tzinfo=timezone.utc).timestamp() - 1
    return start, end


def first(items, n=5):
    return sorted(items)[:n]


def ci_system(rel):
    b = base_name(rel)
    if rel.startswith(".github/workflows/") and rel.endswith((".yml", ".yaml")):
        return "GitHub Actions"
    if rel in CI_EXACT:
        return CI_EXACT[rel]
    for prefix, name in CI_PREFIX.items():
        if rel.startswith(prefix) and rel.endswith((".yml", ".yaml", ".kts", ".json")):
            return name
    if b == "Jenkinsfile" or b.startswith("Jenkinsfile.") or b.endswith(".jenkinsfile"):
        return "Jenkins"
    if b.startswith("azure-pipelines") and b.endswith((".yml", ".yaml")):
        return "Azure Pipelines"
    if b in ("buildspec.yml", "buildspec.yaml"):
        return "AWS CodeBuild"
    return None


def pr_capable(system, text):
    """Does this CI config run on pull requests?"""
    if system == "GitHub Actions":
        return bool(PR_TRIGGER_RE.search(text))
    if system == "Azure Pipelines":
        return not re.search(r"^\s*pr:\s*none\s*$", text, M)
    if system in ("AWS CodeBuild", "Google Cloud Build", "Tekton"):
        return False  # triggers live outside the repository; cannot tell from files
    return True  # Travis, CircleCI, Jenkins, GitLab, Bitbucket, Buildkite ... build PR branches by default


def ci_kinds(text):
    kinds = set()
    if TEST_RE.search(text):
        kinds.add("test")
    if BUILD_RE.search(text):
        kinds.add("build")
    if LINT_RE.search(text):
        kinds.add("lint")
    if DEPLOY_RE.search(text):
        kinds.add("deploy")
    if PUBLISH_RE.search(text):
        kinds.add("publish")
    if IMAGE_PUSH_RE.search(text):
        kinds.add("image_push")
    return kinds


def is_non_ci_check(name, app_slug):
    return bool(NONCI_CHECK_RE.search(name or "")) or bool(NONCI_CHECK_RE.search(app_slug or ""))


# --------------------------------------------------------------------------
# History fields: source files, dates, active months, ticket-linked commits
# --------------------------------------------------------------------------
# Field 10 extensions. The rare/legacy ones are listed per language so the
# output can show how much of each was found.
SOURCE_EXT = {".py", ".js", ".ts", ".java", ".go", ".rs", ".rb", ".c", ".cpp", ".h", ".cs", ".php",
              ".swift", ".kt", ".scala", ".sh", ".yml", ".yaml", ".json", ".toml", ".xml", ".html",
              ".css", ".sql", ".md", ".txt", ".cfg", ".ini",
              # common source types missing from the original list
              ".tsx", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".hpp", ".cc", ".cxx", ".kts",
              ".dart", ".ex", ".exs", ".lua", ".r", ".m", ".mm", ".pl", ".pm", ".ps1", ".groovy",
              ".tf", ".proto", ".graphql", ".scss", ".less"}
RARE_LANG_EXT = {
    "COBOL": {".cbl", ".cob", ".cpy"},
    "ABAP": {".abap"},
    "PL/SQL": {".pls", ".plb", ".pks", ".pkb", ".pck", ".prc", ".fnc", ".trg"},
    "Verilog/SystemVerilog": {".v", ".sv", ".svh", ".vh"},
    "VHDL": {".vhd", ".vhdl"},
    "Fortran": {".f", ".for", ".f77", ".f90", ".f95", ".f03", ".f08"},
    "JCL": {".jcl"},
    "PL/I": {".pli"},
    "RPG": {".rpgle", ".sqlrpgle"},
    "Assembly": {".asm"},
}
for _exts in RARE_LANG_EXT.values():
    SOURCE_EXT |= _exts
MIN_VALID_TS = 631152000  # 1990-01-01; earlier author dates come from broken clocks or imports

PR_REF_SUBJECT_RE = re.compile(r"\(#\d+\)\s*$|\(pull request #\d+\)|^Merge pull request #\d+", I)
PR_REF_BODY_RE = re.compile(r"See merge request \S+|^Merged in .*$", I | M)
TICKET_RES = [
    re.compile(r"(?<![\w&/#])#[1-9]\d{0,6}(?![\w-])"),              # #123, Fixes #123
    re.compile(r"\b[\w.-]+/[\w.-]+#[1-9]\d{0,6}\b"),                 # owner/repo#123
    re.compile(r"\bAB#[1-9]\d*\b"),                                    # Azure Boards
    re.compile(r"/issues/\d+|/work_items/\d+|/epics/\d+|/browse/[A-Z][A-Z0-9_]+-\d+|"
               r"linear\.app/\S+/issue/|/tickets?/\d+"),             # tracker URLs
]
TICKET_KEY_RE = re.compile(r"\b([A-Z][A-Z0-9_]{1,9})-([1-9]\d{0,6})\b")  # JIRA-123, ENG-42
NOT_TICKET_KEYS = {
    "UTF", "SHA", "ISO", "HTTP", "HTTPS", "TLS", "SSL", "PEP", "RFC", "CVE", "CWE", "GHSA", "GPL",
    "LGPL", "AGPL", "AES", "RSA", "ECDSA", "ECMA", "IEEE", "ANSI", "UTC", "GMT", "IPV", "CP", "WIN",
    "ARM", "X86", "AMD", "INT", "UINT", "FLOAT", "BASE", "MD", "ES", "EN", "US", "PY", "PYTHON",
    "JS", "TS", "API", "SDK", "HW", "SW", "LTS", "COVID", "PR", "MR", "IE", "PHP", "JDK", "JAVA",
    "NODE", "RHEL", "CENTOS", "IOS", "SOC", "WCAG", "OWASP", "CIS", "NIST", "PCI", "DSS", "OS",
    "H", "V", "X", "Q", "FY", "VS", "GO", "SQL", "CSS", "HTML", "JSON", "XML", "YAML", "S3", "EC2",
}


def has_ticket_ref(subject, body):
    text = PR_REF_SUBJECT_RE.sub(" ", subject) + "\n" + PR_REF_BODY_RE.sub(" ", body)
    if any(rx.search(text) for rx in TICKET_RES):
        return True
    for m in TICKET_KEY_RE.finditer(text):
        key = m.group(1)
        if key in NOT_TICKET_KEYS or re.fullmatch(r"Q[1-4]|H[12]|FY\d*|V\d+|X\d+", key):
            continue
        return True
    return False


def history_fields(root, ts_valid, ts_bad):
    notes, ev = [], {}
    # total_source_files (field 10): git-tracked text files with a source/config extension
    total_src, rare = 0, {}
    for rel in git(root, "ls-files", "-z").split("\0"):
        if not rel:
            continue
        b, e = base_name(rel), ext_of(rel)
        if e not in SOURCE_EXT and not b.endswith(".env.example"):
            continue
        fp = os.path.join(root, rel)
        try:
            if os.path.islink(fp) or not os.path.isfile(fp):
                continue
            with open(fp, "rb") as f:
                if b"\0" in f.read(8192):
                    continue  # binary
        except OSError:
            continue
        total_src += 1
        for lang, exts in RARE_LANG_EXT.items():
            if e in exts:
                rare[lang] = rare.get(lang, 0) + 1
    ev["rare_language_files"] = rare
    if rare:
        notes.append("less common languages found (files): %s; check that logical_loc and "
                     "language_distribution include them" % ", ".join(
                         "%s %d" % (k, v) for k, v in sorted(rare.items())))

    # dates and active months (fields 29-31), default branch, author dates
    if ts_valid:
        fmt = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
        first_d, last_d = fmt(min(ts_valid)), fmt(max(ts_valid))
        active = len({month_key(t) for t in ts_valid})
    else:
        first_d = last_d = "Unknown"
        active = 0
        notes.append("first/last_commit_date: no commits with a valid date")
    if ts_bad:
        notes.append("dates: ignored %d commit(s) with author dates before 1990 or in the future"
                     % ts_bad)

    # ticket_linked_commit_ratio (field 32): same commit set as non_merge_commit_count
    raw = git(root, "log", "--no-merges", "--format=%x1e%h%x1f%s%x1f%b", "HEAD")
    total = linked = 0
    linked_ex, unlinked_ex = [], []
    for rec in raw.split("\x1e")[1:]:
        parts = rec.split("\x1f", 2)
        if len(parts) < 3:
            continue
        h, subj, body = parts
        if "revert" in subj.lower():
            continue
        total += 1
        if has_ticket_ref(subj, body):
            linked += 1
            if len(linked_ex) < 5:
                linked_ex.append(h)
        elif len(unlinked_ex) < 5:
            unlinked_ex.append(h)
    ratio = round(linked / total, 2) if total else 0.0
    ev.update({"commits_considered": total, "ticket_linked_commits": linked,
               "example_linked_commits": linked_ex, "example_unlinked_commits": unlinked_ex})
    if not total:
        notes.append("ticket_linked_commit_ratio: no non-merge, non-revert commits, so 0")
    fields = {"total_source_files": total_src, "first_commit_date": first_d,
              "last_commit_date": last_d, "active_months": active,
              "ticket_linked_commit_ratio": ratio, "notes": notes}
    return fields, ev


# --------------------------------------------------------------------------
# Hosting APIs (read-only GET requests): GitHub, GitLab, Bitbucket Cloud
# --------------------------------------------------------------------------
def parse_time(s):
    """ISO-8601 from any of the three APIs -> unix seconds (UTC)."""
    if not s:
        return None
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)?", s)
    if not m:
        return None
    y, mo, d, hh, mi, ss, tz = m.groups()
    t = datetime(int(y), int(mo), int(d), int(hh), int(mi), int(ss),
                 tzinfo=timezone.utc).timestamp()
    if tz and tz != "Z":
        sign = 1 if tz[0] == "+" else -1
        tz = tz[1:].replace(":", "")
        t -= sign * (int(tz[:2]) * 3600 + int(tz[2:]) * 60)
    return t


def commit_time(root, sha):
    if not root or not sha:
        return None
    out = git(root, "log", "-1", "--format=%ct", sha).strip()
    return int(out) if out.isdigit() else None


class Api:
    def __init__(self, base, headers):
        self.base = base.rstrip("/")
        self.headers = dict(headers)
        self.headers["User-Agent"] = "repo-evidence"
        self.calls = 0

    def get(self, path, params=None):
        data, err, _ = self.get_h(path, params)
        return data, err

    def get_h(self, path, params=None):
        url = path if path.startswith("http") else self.base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        short = url.split("?")[0].replace(self.base, "")
        last_err = "unknown error"
        for attempt in range(5):
            req = urllib.request.Request(url, headers=self.headers)
            try:
                self.calls += 1
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read().decode("utf-8")), None, r.headers
            except urllib.error.HTTPError as e:
                h = e.headers
                retry_after = h.get("Retry-After") or ""
                remaining = h.get("X-RateLimit-Remaining") or h.get("RateLimit-Remaining")
                reset = h.get("X-RateLimit-Reset") or h.get("RateLimit-Reset") or ""
                if e.code == 429 or (e.code == 403 and (retry_after or remaining == "0")):
                    if retry_after.isdigit():
                        wait = int(retry_after)
                    elif reset.isdigit():
                        wait = int(reset) - time.time() + 2
                    else:
                        wait = 60
                    if wait > 900:
                        return None, "rate limit reached (resets in %d min)" % (wait // 60), None
                    time.sleep(max(1, wait))
                    continue
                if e.code >= 500 and attempt < 4:
                    time.sleep(3 * (attempt + 1))
                    continue
                return None, "HTTP %d on %s" % (e.code, short), None
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError,
                    ValueError) as e:
                last_err = "network error on %s: %s" % (short, e)
                time.sleep(3 * (attempt + 1))
        return None, last_err, None


def empty_signals():
    return {"deployments": [], "environments": [], "verified": [], "never_ran": [],
            "unconfirmed": [], "errors": []}


class GitHubHost:
    kind, label, pr_word = "github", "GitHub", "PR"

    def __init__(self, api, repo, root):
        self.api, self.repo, self.root = api, repo, root

    def repo_info(self):
        data, err = self.api.get("/repos/%s" % self.repo)
        if err:
            return None, err
        return {"private": data.get("private"), "fork": bool(data.get("fork")),
                "archived": data.get("archived"), "default_branch": data.get("default_branch")}, None

    def merged_prs(self):
        prs, err, note = [], None, None
        for page in range(1, 101):
            data, err = self.api.get("/repos/%s/pulls" % self.repo, {
                "state": "closed", "sort": "created", "direction": "asc", "per_page": 100,
                "page": page})
            if err:
                break
            for p in data:
                if p.get("merged_at"):
                    prs.append({"ts": parse_time(p["merged_at"]), "id": p["number"],
                                "sha": (p.get("head") or {}).get("sha")})
            if len(data) < 100:
                break
        else:
            note = "PR list capped at the first 10,000 closed PRs"
        return prs, err, note

    def pr_ci(self, pr):
        names, known = [], False
        if pr.get("sha"):
            data, e1 = self.api.get("/repos/%s/commits/%s/check-runs" % (self.repo, pr["sha"]),
                                    {"per_page": 100})
            if not e1:
                known = True
                for c in data.get("check_runs", []):
                    if c.get("conclusion") == "skipped":
                        continue
                    slug = ((c.get("app") or {}).get("slug") or "")
                    if not is_non_ci_check(c.get("name", ""), slug):
                        names.append(c.get("name", ""))
            if not names:
                data, e2 = self.api.get("/repos/%s/commits/%s/status" % (self.repo, pr["sha"]))
                if not e2:
                    known = True
                    for st in data.get("statuses", []):
                        if not is_non_ci_check(st.get("context", ""), ""):
                            names.append(st.get("context", ""))
        return known, names

    def deploy_signals(self, deploy_paths):
        out = empty_signals()
        data, err = self.api.get("/repos/%s/deployments" % self.repo, {"per_page": 100})
        if err:
            out["errors"].append("deployments: " + err)
        else:
            out["deployments"] = [(d.get("environment", ""), (d.get("creator") or {}).get("login", ""))
                                  for d in data]
        data, err = self.api.get("/repos/%s/environments" % self.repo, {"per_page": 100})
        if not err:
            out["environments"] = [e.get("name", "") for e in data.get("environments", [])]
        # A deploy workflow that never ran successfully (an `if:` that is always false,
        # a disabled workflow) is not automation.
        for path in [p for p in deploy_paths if p.startswith(".github/workflows/")][:8]:
            wf = urllib.parse.quote(base_name(path))
            data, err = self.api.get("/repos/%s/actions/workflows/%s/runs" % (self.repo, wf),
                                     {"status": "success", "per_page": 1})
            if err:
                continue
            (out["verified"] if data.get("total_count", 0) > 0 else out["never_ran"]).append(path)
        return out

    def host_fields(self, info, prs, prs_err):
        return None  # GitHub: fields 9, 15, 16, 22 come from the gh commands in the prompt


class GitLabHost:
    kind, label, pr_word = "gitlab", "GitLab", "MR"

    def __init__(self, api, repo, root):
        self.api, self.repo, self.root = api, repo, root
        self.pid = urllib.parse.quote(repo, safe="")
        self.total = None

    def repo_info(self):
        data, err = self.api.get("/projects/%s" % self.pid)
        if err:
            return None, err
        return {"private": data.get("visibility") != "public", "visibility": data.get("visibility"),
                "fork": bool(data.get("forked_from_project")), "archived": data.get("archived"),
                "default_branch": data.get("default_branch")}, None

    def merged_prs(self):
        prs, err, note = [], None, None
        for page in range(1, 101):
            data, err, h = self.api.get_h("/projects/%s/merge_requests" % self.pid, {
                "state": "merged", "order_by": "created_at", "sort": "asc", "per_page": 100,
                "page": page})
            if err:
                break
            if page == 1 and h is not None and (h.get("X-Total") or "").isdigit():
                self.total = int(h.get("X-Total"))
            for m in data:
                ts = parse_time(m.get("merged_at")) or commit_time(
                    self.root, m.get("merge_commit_sha") or m.get("squash_commit_sha")) or \
                    parse_time(m.get("closed_at")) or parse_time(m.get("updated_at"))
                prs.append({"ts": ts, "id": m["iid"], "sha": m.get("sha"),
                            "author": (m.get("author") or {}).get("id"),
                            "notes": m.get("user_notes_count") or 0})
            if len(data) < 100:
                break
        else:
            note = "MR list capped at the first 10,000 merged MRs"
        return prs, err, note

    def pr_ci(self, pr):
        names, known = [], False
        data, e1 = self.api.get("/projects/%s/merge_requests/%s/pipelines" % (self.pid, pr["id"]),
                                {"per_page": 20})
        if not e1:
            known = True
            for p in data:
                if p.get("status") not in ("skipped", "created"):
                    names.append("pipeline (%s)" % (p.get("source") or "ci"))
        if not names and pr.get("sha"):
            data, e2 = self.api.get("/projects/%s/repository/commits/%s/statuses" % (
                self.pid, pr["sha"]), {"per_page": 100, "all": "true"})
            if not e2:
                known = True
                for st in data:
                    if st.get("status") != "skipped" and not is_non_ci_check(st.get("name", ""), ""):
                        names.append(st.get("name", ""))
        return known, names

    def deploy_signals(self, deploy_paths):
        out = empty_signals()
        data, err = self.api.get("/projects/%s/deployments" % self.pid, {
            "per_page": 100, "order_by": "created_at", "sort": "desc", "status": "success"})
        if err:
            out["errors"].append("deployments: " + err)
        else:
            out["deployments"] = [((d.get("environment") or {}).get("name", ""),
                                   (d.get("user") or {}).get("username", "")) for d in data]
        data, err = self.api.get("/projects/%s/environments" % self.pid, {"per_page": 100})
        if not err:
            out["environments"] = [e.get("name", "") for e in data]
        paths = [p for p in deploy_paths if ci_system(p) == "GitLab CI"]
        if paths and out["deployments"]:
            out["verified"] += paths
        elif paths:
            seen_jobs = found = False
            for page in (1, 2, 3):
                data, err = self.api.get("/projects/%s/jobs" % self.pid,
                                         {"scope[]": "success", "per_page": 100, "page": page})
                if err:
                    out["errors"].append("jobs: " + err)
                    break
                seen_jobs = True
                if any(re.search(r"deploy|release|publish|pages|rollout",
                                 "%s %s" % (j.get("name", ""), j.get("stage", "")), I)
                       for j in data):
                    found = True
                    break
                if len(data) < 100:
                    break
            if found:
                out["verified"] += paths
            elif seen_jobs:
                out["unconfirmed"] += paths
        return out

    def host_fields(self, info, prs, prs_err):
        notes = []
        total = max(len(prs), self.total or 0)
        reviewed = sum(1 for p in prs if p["notes"])
        no_notes = [p for p in prs if not p["notes"]]
        sample = no_notes if len(no_notes) <= 1500 else evenly(no_notes, 500)
        hits = checked = 0
        for p in sample:
            data, err = self.api.get("/projects/%s/merge_requests/%s/approvals" % (self.pid, p["id"]))
            if err:
                continue
            checked += 1
            users = [a.get("user") or {} for a in data.get("approved_by", [])]
            if any(u.get("id") != p["author"] and not re.search(r"bot", u.get("username", ""), I)
                   for u in users):
                hits += 1
        if no_notes and checked:
            reviewed += round(hits * len(no_notes) / checked)
            if len(sample) < len(no_notes):
                notes.append("reviewed_pr_count: approvals sampled on %d of %d MRs without comments "
                             "and scaled up" % (checked, len(no_notes)))
        elif no_notes:
            notes.append("reviewed_pr_count: MR approvals could not be read; only MRs with comments "
                         "counted")
        notes.append("reviewed_pr_count: MRs with any human comment counted as reviewed (may "
                     "include the author's own comments)")
        if prs_err:
            notes.append("total_pr_count: MR list incomplete (%s)" % prs_err)
        return self._common(total, reviewed, notes)

    def _common(self, total, reviewed, notes):
        info, err = self.repo_info()
        vis = "Unknown"
        fork = False
        if info:
            fork = info["fork"]
            if not info["private"]:
                vis = "Public"
            else:
                vis = "Always Private"
                notes.append("visibility_history: currently %s; past visibility cannot be read from "
                             "the API, operator to confirm it was never public" %
                             (info.get("visibility") or "private"))
        else:
            notes.append("is_fork/visibility_history: repository info unavailable (%s)" % err)
        return {"is_fork": fork, "total_pr_count": total, "reviewed_pr_count": min(reviewed, total),
                "visibility_history": vis, "notes": notes}


class BitbucketHost(GitLabHost):
    kind, label, pr_word = "bitbucket", "Bitbucket", "PR"
    FIELDS = ("next,size,values.id,values.created_on,values.updated_on,values.source.commit.hash,"
              "values.merge_commit.hash,values.author.uuid,values.comment_count,"
              "values.participants.approved,values.participants.user.uuid,"
              "values.participants.user.type")

    def __init__(self, api, repo, root):
        self.api, self.repo, self.root = api, repo, root
        self.total = None

    def repo_info(self):
        data, err = self.api.get("/repositories/%s" % self.repo)
        if err:
            return None, err
        return {"private": data.get("is_private"),
                "visibility": "private" if data.get("is_private") else "public",
                "fork": bool(data.get("parent")), "archived": None,
                "default_branch": (data.get("mainbranch") or {}).get("name")}, None

    def merged_prs(self):
        prs, err, note = [], None, None
        url, params = "/repositories/%s/pullrequests" % self.repo, {
            "state": "MERGED", "pagelen": 50, "fields": self.FIELDS}
        for _ in range(200):
            data, err = self.api.get(url, params)
            if err:
                break
            if isinstance(data.get("size"), int):
                self.total = data["size"]
            for p in data.get("values", []):
                author = (p.get("author") or {}).get("uuid")
                ts = commit_time(self.root, (p.get("merge_commit") or {}).get("hash")) or \
                    parse_time(p.get("updated_on"))
                approved = any(x.get("approved") and (x.get("user") or {}).get("uuid") != author and
                               (x.get("user") or {}).get("type") != "app_user"
                               for x in p.get("participants") or [])
                prs.append({"ts": ts, "id": p["id"],
                            "sha": ((p.get("source") or {}).get("commit") or {}).get("hash"),
                            "notes": p.get("comment_count") or 0, "approved_other": approved})
            url, params = data.get("next"), None
            if not url:
                break
        else:
            note = "PR list capped at the first 10,000 merged PRs"
        return prs, err, note

    def pr_ci(self, pr):
        data, err = self.api.get("/repositories/%s/pullrequests/%s/statuses" % (self.repo, pr["id"]),
                                 {"pagelen": 50})
        if err:
            return False, []
        names = []
        for s in data.get("values", []):
            nm = s.get("name") or s.get("key") or ""
            if not is_non_ci_check(nm, ""):
                names.append(nm)
        return True, names

    def deploy_signals(self, deploy_paths):
        out = empty_signals()
        envs = {}
        data, err = self.api.get("/repositories/%s/environments/" % self.repo, {"pagelen": 100})
        if not err:
            for e in data.get("values", []):
                envs[e.get("uuid")] = e.get("name", "")
            out["environments"] = sorted(envs.values())
        data, err = self.api.get("/repositories/%s/deployments/" % self.repo, {"pagelen": 100})
        if err:
            out["errors"].append("deployments: " + err)
        else:
            for d in data.get("values", []):
                st = d.get("state") or {}
                status = ((st.get("status") or {}).get("name") or st.get("name") or "").upper()
                if status in ("SUCCESSFUL", "COMPLETED"):
                    env = envs.get((d.get("environment") or {}).get("uuid"), "deployment")
                    out["deployments"].append((env, ""))
        paths = [p for p in deploy_paths if ci_system(p) == "Bitbucket Pipelines"]
        if paths and not err:
            (out["verified"] if out["deployments"] else out["unconfirmed"]).extend(paths)
        return out

    def host_fields(self, info, prs, prs_err):
        notes = ["reviewed_pr_count: PRs approved by someone other than the author, or with any "
                 "comment, counted as reviewed (comments may include the author's own)"]
        total = max(len(prs), self.total or 0)
        reviewed = sum(1 for p in prs if p.get("approved_other") or p["notes"])
        if prs_err:
            notes.append("total_pr_count: PR list incomplete (%s)" % prs_err)
        return self._common(total, reviewed, notes)


def find_github_token():
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(var):
            return os.environ[var].strip(), var
    if shutil.which("gh"):
        try:
            r = subprocess.run(["gh", "auth", "token"], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=15)
            tok = r.stdout.decode().strip()
            if r.returncode == 0 and tok:
                return tok, "gh auth token"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None, None


def remote_info(root):
    """(host_kind, web_host, repo_path) from the clone's origin URL."""
    url = git(root, "remote", "get-url", "origin").strip() if root else ""
    m = re.match(r"^(?:\w+://)?(?:[^@/]+@)?([^/:]+)(?::\d+)?[/:](.+?)(?:\.git)?/?$", url)
    if not m:
        return None, None, None
    web_host, path = m.group(1).lower(), m.group(2)
    kind = "bitbucket" if "bitbucket" in web_host else "gitlab" if "gitlab" in web_host else "github"
    return kind, web_host, path


def make_host(kind, repo, root, web_host=None):
    """Returns (host object, auth description, problem or None)."""
    if kind == "github":
        token, src = find_github_token()
        hdr = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            hdr["Authorization"] = "Bearer " + token
        base = os.environ.get("GITHUB_API_URL") or (
            "https://%s/api/v3" % web_host if web_host and web_host != "github.com"
            else "https://api.github.com")
        return GitHubHost(Api(base, hdr), repo, root), src, None
    if kind == "gitlab":
        token = os.environ.get("GITLAB_TOKEN") or os.environ.get("GL_TOKEN")
        hdr = {"PRIVATE-TOKEN": token} if token else {}
        base = os.environ.get("GITLAB_API_URL") or (
            "https://%s/api/v4" % web_host if web_host else "https://gitlab.com/api/v4")
        return GitLabHost(Api(base, hdr), repo, root), \
            ("GITLAB_TOKEN" if token else None), None
    if kind == "bitbucket":
        if web_host and web_host != "bitbucket.org" and not os.environ.get("BITBUCKET_API_URL"):
            return None, None, ("Bitbucket Server/Data Center (%s) is not supported by the API "
                                "mode; run with --no-api" % web_host)
        tok = os.environ.get("BITBUCKET_TOKEN")
        user = os.environ.get("BITBUCKET_USERNAME") or os.environ.get("BITBUCKET_EMAIL")
        pw = os.environ.get("BITBUCKET_API_TOKEN") or os.environ.get("BITBUCKET_APP_PASSWORD")
        hdr, src = {}, None
        if tok:
            hdr["Authorization"], src = "Bearer " + tok, "BITBUCKET_TOKEN"
        elif user and pw:
            raw = ("%s:%s" % (user, pw)).encode()
            hdr["Authorization"], src = "Basic " + base64.b64encode(raw).decode(), "BITBUCKET_USERNAME"
        base = os.environ.get("BITBUCKET_API_URL", "https://api.bitbucket.org/2.0")
        return BitbucketHost(Api(base, hdr), repo, root), src, None
    return None, None, "unknown host %r" % kind


def list_repos(kind, org):
    host, src, problem = make_host(kind, org, None)
    if problem:
        return {"host": kind, "org": org, "error": problem, "repos": []}
    api, repos, err = host.api, [], None
    if kind == "github":
        path = "/orgs/%s/repos" % org
        for page in range(1, 101):
            data, err = api.get(path, {"type": "all", "per_page": 100, "page": page})
            if err and page == 1 and path.startswith("/orgs/"):
                path = "/users/%s/repos" % org
                data, err = api.get(path, {"type": "all", "per_page": 100, "page": page})
            if err:
                break
            for r in data:
                repos.append({"repo": r["full_name"], "clone_url": r.get("clone_url"),
                              "private": r.get("private"), "fork": r.get("fork"),
                              "archived": r.get("archived"), "empty": r.get("size") == 0})
            if len(data) < 100:
                break
    elif kind == "gitlab":
        path = "/groups/%s/projects" % urllib.parse.quote(org, safe="")
        for page in range(1, 101):
            params = {"include_subgroups": "true", "per_page": 100, "page": page}
            data, err = api.get(path, params)
            if err and page == 1 and path.startswith("/groups/"):
                path = "/users/%s/projects" % urllib.parse.quote(org, safe="")
                data, err = api.get(path, {"per_page": 100, "page": page})
            if err:
                break
            for r in data:
                repos.append({"repo": r["path_with_namespace"], "clone_url": r.get("http_url_to_repo"),
                              "private": r.get("visibility") != "public",
                              "fork": bool(r.get("forked_from_project")),
                              "archived": r.get("archived"), "empty": r.get("empty_repo")})
            if len(data) < 100:
                break
    else:
        url, params = "/repositories/%s" % org, {"pagelen": 100}
        for _ in range(100):
            data, err = api.get(url, params)
            if err:
                break
            for r in data.get("values", []):
                clone = [c.get("href") for c in (r.get("links") or {}).get("clone", [])
                         if c.get("name") == "https"]
                repos.append({"repo": r["full_name"], "clone_url": clone[0] if clone else None,
                              "private": r.get("is_private"), "fork": bool(r.get("parent")),
                              "archived": None, "empty": not r.get("mainbranch")})
            url, params = data.get("next"), None
            if not url:
                break
    out = {"host": kind, "org": org, "auth": src or "none (public repos only)",
           "repo_count": len(repos), "repos": repos}
    if err:
        out["error"] = err
    return out


# --------------------------------------------------------------------------
# Repository scan
# --------------------------------------------------------------------------
def scan_repo(root):
    files = [f for f in git(root, "ls-files", "-z").split("\0") if f]
    info = {"files": files, "ci": [], "iac": set(), "k8s": set(), "gitops": set(),
            "platforms": {}, "deploy_scripts": set(), "staging_paths": set(),
            "env_names": set(), "rollback": set(), "progressive": set(), "dockerfiles": set()}
    for rel in files:
        if in_skipped_dir(rel, SKIP_DIRS):
            continue
        b, e = base_name(rel), ext_of(rel)
        system = ci_system(rel)
        if system:
            text = read_text(root, rel)
            if text is None:
                continue
            t = strip_comments(text)
            kinds = ci_kinds(t)
            info["ci"].append({"path": rel, "system": system, "kinds": sorted(kinds),
                               "pr_trigger": pr_capable(system, t)})
            for m in ENV_NAME_RE.finditer(t):
                info["env_names"].add(m.group(1))
            if ROLLBACK_RE.search(t):
                info["rollback"].add(rel)
            if PROGRESSIVE_RE.search(t):
                info["progressive"].add(rel)
            continue
        if b.startswith("Dockerfile") or b.endswith(".dockerfile"):
            info["dockerfiles"].add(rel)
        if b in PLATFORM_FILES:
            text = read_text(root, rel) or ""
            if b == "app.yaml" and not re.search(r"^runtime:", text, M):
                pass
            elif b == "firebase.json" and '"hosting"' not in text and '"functions"' not in text:
                pass
            else:
                info["platforms"].setdefault(PLATFORM_FILES[b], []).append(rel)
        is_cfg = e in CONFIG_EXT or b.startswith(".env") or b == "Chart.yaml"
        deploy_path = re.search(r"(^|/)(deploy|deployment|deployments|infra|infrastructure|"
                                r"k8s|kubernetes|helm|charts|manifests|terraform|ops|"
                                r"environments|overlays|kustomize|ansible|\.github)(/|$)", rel, I)
        if e in (".tf", ".bicep") or b.endswith(".tf.json") or b in (
                "Pulumi.yaml", "cdk.json", "serverless.yml", "serverless.yaml",
                "terragrunt.hcl", "samconfig.toml"):
            info["iac"].add(rel)
        if re.search(r"(^|/)(deploy[\w.-]*\.(sh|py|js|ts|rb|ps1)|Makefile)$", rel, I) and \
                "deploy" in b.lower():
            info["deploy_scripts"].add(rel)
        if is_cfg and (STAGING_WORD_RE.search(b) or (deploy_path and STAGING_WORD_RE.search(rel))):
            info["staging_paths"].add(rel)
        if re.search(r"(^|/)config/environments/(staging|stage|uat|preprod)\.rb$", rel, I):
            info["staging_paths"].add(rel)
        if e in (".yml", ".yaml", ".json", ".tf", ".hcl", ".bicep", ".sh") or b == "Chart.yaml":
            if not (is_cfg or e == ".sh"):
                continue
            if not (deploy_path or e in (".tf", ".hcl", ".bicep") or b in (
                    "Chart.yaml", "kustomization.yaml", "serverless.yml", "template.yaml",
                    "template.yml") or "deploy" in b.lower()):
                continue
            text = read_text(root, rel)
            if not text:
                continue
            t = strip_comments(text) if e != ".json" else text
            if b == "Chart.yaml" or b == "kustomization.yaml" or (
                    K8S_RE.search(t) and K8S_KIND_RE.search(t)):
                info["k8s"].add(rel)
            if GITOPS_RE.search(t):
                info["gitops"].add(rel)
            if CFN_RE.search(t) or re.search(r"^\s*(hosts|tasks):", t, M) and "ansible" in rel.lower():
                info["iac"].add(rel)
            if ROLLBACK_RE.search(t):
                info["rollback"].add(rel)
            if PROGRESSIVE_RE.search(t):
                info["progressive"].add(rel)
    return info


def ci_config_history(root, info, last_ts, first_ts):
    """Time intervals in which a PR-triggered CI config (tests/build/lint) existed."""
    out = git(root, "log", "--no-renames", "--diff-filter=AD", "--name-status",
              "--format=@@%H %at", "HEAD", "--", *CI_PATHSPECS)
    events, sha, ts = {}, None, None
    for line in out.splitlines():
        if line.startswith("@@"):
            sha, ts = line[2:].split()
            ts = int(ts)
        elif "\t" in line and sha:
            status, rel = line.split("\t", 1)
            events.setdefault(rel, []).append((ts, status[0], sha))
    current = {c["path"]: c for c in info["ci"]}
    intervals, used, shows = [], [], 0
    for rel, evs in events.items():
        system = ci_system(rel)
        if not system:
            continue
        if rel in current:
            c = current[rel]
            qualifies = c["pr_trigger"] and bool({"test", "build", "lint"} & set(c["kinds"]))
        else:
            deleted = [e for e in evs if e[1] == "D"]
            text = ""
            if deleted and shows < 60:
                shows += 1
                text = git(root, "show", "%s^:%s" % (deleted[0][2], rel))
            t = strip_comments(text)
            qualifies = pr_capable(system, t) and bool({"test", "build", "lint"} & ci_kinds(t)) \
                if t else system != "GitHub Actions"
        if not qualifies:
            continue
        start = None
        for ets, kind, _ in sorted(evs):
            if kind == "A":
                start = ets
            elif kind == "D":
                intervals.append((start if start is not None else first_ts, ets))
                start = None
        if start is not None:
            intervals.append((start, last_ts))
        used.append(rel)
    return intervals, sorted(used)


# --------------------------------------------------------------------------
# Q: ci_checks_on_prs
# --------------------------------------------------------------------------
CHECK_RETENTION_DAYS = 400  # GitHub deletes PR check data (Actions runs, statuses) after ~400 days


def evenly(items, n):
    if n <= 0 or not items:
        return []
    if n >= len(items):
        return list(items)
    if n == 1:
        return [items[-1]]
    return [items[i] for i in sorted({round(k * (len(items) - 1) / (n - 1)) for k in range(n)})]


def decide_q(root, host, pr_pack, info, months, first_ts, last_ts, sample_size):
    ev = {"active_months": len(months)}
    log = git(root, "log", "--format=%at%x09%s", "HEAD")
    pr_ts = []
    for line in log.splitlines():
        if "\t" in line:
            ts, subj = line.split("\t", 1)
            if PR_SUBJECT_RE.search(subj):
                pr_ts.append(int(ts))
    ev["pr_merge_traces_in_git"] = len(pr_ts)
    intervals, cfg_used = ci_config_history(root, info, last_ts, first_ts)
    ev["pr_ci_configs_in_history"] = cfg_used[:10]
    state = {"first_pr": min(pr_ts) if pr_ts else None}

    def config_covers(mk):
        ms, me = month_bounds(mk)
        fp = state["first_pr"]
        return fp is not None and me >= fp and any(a <= me and b >= ms for a, b in intervals)

    def offline():
        if not months:
            return "No", "repository has no commits"
        if state["first_pr"] is None:
            return "No", ("no evidence that pull requests were used (no merged PRs and no "
                          "'Merge pull request #N' / '(#N)' commits)")
        if not cfg_used:
            return "No", "no CI config that runs tests/build/lint on pull requests was ever committed"
        cov = sum(1 for mk in months if config_covers(mk)) / len(months)
        ev["config_coverage"] = round(cov, 2)
        return ("Yes" if cov > 0.5 else "No",
                "judged from git history: a PR-triggered CI config (%s) was present in %d%% of %d "
                "active months while PRs were in use" % (", ".join(cfg_used[:3]), round(cov * 100),
                                                          len(months)))

    if host is None:
        v, why = offline()
        return v, "no hosting API access; " + why, "git_history", ev

    prs, err, note = pr_pack
    word = host.pr_word
    if err and not prs:
        ev["api_error"] = err
        v, why = offline()
        return v, "could not list %ss (%s); %s" % (word, err, why), "git_history", ev
    if err:
        ev["note"] = "%s list stopped early (%s); used %d merged %ss" % (word, err, len(prs), word)
    if note:
        ev["note"] = note
    prs = sorted([p for p in prs if p.get("ts")], key=lambda p: p["ts"])
    ev["merged_prs_listed"] = len(prs)
    if not prs:
        return "No", "repository has no merged %ss (changes were pushed directly)" % word, \
            "pr_checks_api", ev
    state["first_pr"] = min(prs[0]["ts"], state["first_pr"] or prs[0]["ts"])

    cutoff = time.time() - CHECK_RETENTION_DAYS * 86400
    recent = [p for p in prs if p["ts"] >= cutoff]
    older = [p for p in prs if p["ts"] < cutoff]
    picks = evenly(recent, sample_size) + evenly(older, min(5, sample_size))
    results, names_seen, errors = [], {}, 0
    for pr in sorted(picks, key=lambda p: p["ts"]):
        known, names = host.pr_ci(pr)
        ts = pr["ts"]
        if not known:
            errors += 1
            value = None
        elif names:
            value = True
        else:
            value = False if ts >= cutoff else None  # old PR: check data may have been deleted
        for nm in names:
            names_seen[nm] = 1
        results.append((ts, pr["id"], value))
    ev["sampled_prs"] = [{"pr": n, "merged": month_key(t),
                          "ci": {True: "yes", False: "no", None: "unknown"}[v]}
                         for t, n, v in results][:60]
    ev["sample_errors"] = errors
    ev["ci_check_names"] = first(names_seen.keys(), 12)
    recent_known = [r for r in results if r[0] >= cutoff and r[2] is not None]
    old_found = [r for r in results if r[0] < cutoff and r[2]]
    if errors and not recent_known and not old_found:
        v, why = offline()
        ev["api_error"] = "CI status calls failed for the sampled %ss" % word
        return v, ("%s CI status API failed (token may lack read access to checks, statuses or "
                   "pipelines); " % word) + why, "git_history", ev

    covered = api_months = cfg_months = 0
    for mk in months:
        ms, me = month_bounds(mk)
        rep = [r for r in recent_known if r[0] <= me]
        if me >= cutoff and rep:
            api_months += 1
            covered += 1 if rep[-1][2] else 0
        else:
            cfg_months += 1
            if config_covers(mk) or any(ms <= r[0] <= me for r in old_found):
                covered += 1
    cov = covered / len(months) if months else 0.0
    ev["coverage"] = round(cov, 2)
    ev["months_judged_by_api"] = api_months
    ev["months_judged_by_config_history"] = cfg_months
    value = "Yes" if cov > 0.5 else "No"
    parts = []
    if recent_known:
        parts.append("%d of %d sampled %ss from the last ~13 months had CI checks" % (
            sum(1 for r in recent_known if r[2]), len(recent_known), word))
    else:
        parts.append("no merged %ss in the last ~13 months to verify through the API" % word)
    if cfg_months:
        parts.append("older months judged from CI config history because check data older than "
                     "~400 days may already be deleted by the host (%s)" % (", ".join(cfg_used[:2]) or
                                               "no PR-triggered CI config ever committed"))
    parts.append("CI on PRs covered %d%% of %d active months" % (round(cov * 100), len(months)))
    if names_seen:
        parts.append("checks seen: " + ", ".join(first(names_seen.keys(), 4)))
    if recent_known and not any(r[2] for r in recent_known) and cfg_used:
        parts.append("CI config exists but did not run on recent %ss (disabled, path filters or "
                     "an if: guard?)" % word)
    return value, "; ".join(parts), "%s_api+git_history" % host.kind, ev


# --------------------------------------------------------------------------
# R: deployment_infrastructure
# --------------------------------------------------------------------------
def decide_r(host, info, q_value, q_ev):
    ev = {}
    ci = info["ci"]
    rank = lambda c: (0 if "test" in c["kinds"] else 1 if "build" in c["kinds"] else 2, c["path"])
    ci_real = sorted([c for c in ci if {"test", "build", "lint", "deploy", "publish"} &
                      set(c["kinds"])], key=rank)
    housekeeping = [c["path"] for c in ci if c not in ci_real]
    ev["ci_pipelines"] = [c["path"] for c in ci_real][:10]
    if housekeeping:
        ev["ci_files_ignored_no_build_test_lint"] = housekeeping[:10]
    tests = [c["path"] for c in ci if "test" in c["kinds"]]
    if not tests and any(TEST_CHECK_RE.search(n) for n in q_ev.get("ci_check_names", [])):
        tests = ["(PR checks named like tests: %s)" % ", ".join(
            n for n in q_ev["ci_check_names"] if TEST_CHECK_RE.search(n))[:120]]
    deploy = [c["path"] for c in ci if "deploy" in c["kinds"]]
    publish = [c["path"] for c in ci if "publish" in c["kinds"]]
    image_push = [c["path"] for c in ci if "image_push" in c["kinds"]]
    ev.update({"tests_in_pipeline": tests[:5], "deploy_steps_in": deploy[:5],
               "package_publish_in": publish[:5], "image_push_in": image_push[:5],
               "gitops_manifests": first(info["gitops"]), "platform_configs": info["platforms"],
               "iac_files": first(info["iac"]), "k8s_or_helm_files": first(info["k8s"]),
               "deploy_scripts": first(info["deploy_scripts"]),
               "dockerfiles": first(info["dockerfiles"], 3)})

    sig = host.deploy_signals(deploy + publish) if host is not None else empty_signals()
    deployments, env_api = sig["deployments"], sig["environments"]
    label = host.label if host is not None else "host"
    dep_envs = sorted({d[0] for d in deployments if d[0]})
    dep_by = sorted({d[1] for d in deployments if d[1]})
    ev["host_deployments"] = {"count_last_100": len(deployments), "environments": dep_envs[:10],
                              "created_by": dep_by[:10]}
    ev["host_environments"] = env_api[:10]
    if sig["errors"]:
        ev["host_api_errors"] = sig["errors"]

    env_list = env_api if (host is None or host.kind != "bitbucket") else []  # Bitbucket auto-creates Test/Staging/Production
    env_names = set(info["env_names"]) | set(dep_envs) | set(env_list)
    staging = sorted(n for n in env_names if STAGING_WORD_RE.search(n))
    staging_paths = first(info["staging_paths"])
    ev["staging_environments"] = staging + staging_paths

    never_ran, verified, unconfirmed_runs = sig["never_ran"], sig["verified"], sig["unconfirmed"]
    ev["deploy_pipelines_with_successful_runs"] = verified
    ev["deploy_pipelines_never_succeeded"] = never_ran
    ev["deploy_pipelines_run_not_confirmed"] = unconfirmed_runs
    deploy = [p for p in deploy if p not in never_ran]
    publish = [p for p in publish if p not in never_ran]

    auto_deploy = []
    if deploy:
        auto_deploy.append("deploy step in CI (%s)" % ", ".join(deploy[:2]))
    if publish:
        auto_deploy.append("package publish in CI (%s)" % ", ".join(publish[:2]))
    if info["gitops"]:
        auto_deploy.append("GitOps manifests (%s)" % ", ".join(first(info["gitops"], 2)))
    if deployments:
        auto_deploy.append("%s deployments to %s" % (label, ", ".join(dep_envs[:3]) or "an environment"))
    has_pipeline = bool(ci_real) or q_value == "Yes" or bool(deployments)
    has_tests = bool(tests)

    extras = []
    if info["iac"]:
        extras.append("infrastructure-as-code (%s)" % ", ".join(first(info["iac"], 2)))
    if staging or staging_paths:
        extras.append("staging environment (%s)" % ", ".join((staging + staging_paths)[:2]))
    if info["rollback"]:
        extras.append("rollback mechanism (%s)" % ", ".join(first(info["rollback"], 2)))
    if info["progressive"]:
        extras.append("blue-green/canary (%s)" % ", ".join(first(info["progressive"], 2)))

    hints = []
    if never_ran:
        hints.append("deploy workflow(s) %s exist but never ran successfully, so not counted" %
                     ", ".join(never_ran[:3]))
    if unconfirmed_runs:
        hints.append("no successful deploy run found in recent %s history for %s; operator to "
                     "confirm" % (label, ", ".join(unconfirmed_runs[:2])))
    unconfirmed = [p for p in info["platforms"] if p in GIT_INTEGRATED_PLATFORMS]
    if unconfirmed and not deployments:
        hints.append("%s config present: it may auto-deploy through the platform's git "
                     "integration, which the repo cannot prove; operator to confirm" %
                     "/".join(unconfirmed))
    if image_push and not auto_deploy:
        hints.append("CI pushes container images but no deploy step was found")
    if info["dockerfiles"] and not has_pipeline:
        hints.append("Dockerfile alone does not count as deployment automation")

    if auto_deploy and has_tests and extras:
        value = "Enterprise"
        reason = "automated deploy (%s) with tests in the pipeline, plus %s" % (
            auto_deploy[0], "; ".join(extras[:2]))
    elif auto_deploy and has_tests:
        value = "Full CI-CD"
        reason = "automated deploy (%s) with tests in the pipeline (%s); no IaC, staging, " \
                 "rollback or blue-green evidence for Enterprise" % (auto_deploy[0], tests[0])
    elif auto_deploy:
        value = "Basic CI"
        reason = "automated deploy found (%s) but no automated tests in the pipeline, so not " \
                 "Full CI-CD (rule needs build + test + deploy)" % auto_deploy[0]
    elif has_pipeline:
        value = "Basic CI"
        src = ", ".join(ev["ci_pipelines"][:2]) or "CI checks on PRs"
        reason = "CI pipeline runs build/test/lint (%s) but no automated deployment found" % src
    else:
        value = "None"
        reason = "no CI pipeline and no deployment automation found"
    if hints:
        reason += "; " + "; ".join(hints)
    return value, reason, ev


# --------------------------------------------------------------------------
# S: monitoring_observability
# --------------------------------------------------------------------------
def decide_s(root, info):
    tools, tracing, alert, slo, dash, oncall, logging_files = {}, set(), set(), set(), set(), \
        set(), set()
    code_files = 0
    for rel in info["files"]:
        if in_skipped_dir(rel, SKIP_DIRS_CODE):
            continue
        b, e = base_name(rel), ext_of(rel)
        if b in LOCK_FILES or b.endswith((".min.js", ".bundle.js", ".map", ".lock")):
            continue
        is_code = e in CODE_EXT
        is_manifest = b in MANIFEST_NAMES or b.endswith((".csproj", ".fsproj", ".gemspec")) or \
            (b.startswith("requirements") and e in (".txt", ".in")) or \
            b.startswith("Dockerfile") or b.startswith("docker-compose") or b.startswith("compose.")
        is_env = b.startswith(".env") or b.endswith((".env.example", ".env.sample"))
        is_cfg = e in CONFIG_EXT
        if not (is_code or is_manifest or is_env or is_cfg):
            continue
        text = read_text(root, rel)
        if not text:
            continue
        if b == "go.mod":
            text = "\n".join(l for l in text.splitlines() if "// indirect" not in l)
        if is_code:
            code_files += 1
        apm_scope = is_code or is_manifest or is_env or (is_cfg and e not in (".json", ".xml"))
        for name, rx in APM_RES:
            if apm_scope and len(tools.get(name, [])) < 3 and rx.search(text):
                tools.setdefault(name, []).append(rel)
        if apm_scope and len(tracing) < 3 and TRACING_RE.search(text):
            tracing.add(rel)
        if len(oncall) < 3 and ONCALL_RE.search(text):
            oncall.add(rel)
        if is_cfg:
            if len(alert) < 3 and ALERT_RE.search(text):
                alert.add(rel)
            if len(slo) < 3 and SLO_RE.search(text):
                slo.add(rel)
            if len(dash) < 3 and (DASHBOARD_RE.search(text) or (
                    e == ".json" and '"panels"' in text and
                    ('"datasource"' in text or "grafana" in text.lower()))):
                dash.add(rel)
        if is_code and e not in (".sh", ".bash", ".ps1") and len(logging_files) < 3 and \
                LOGGING_RE.search(text):
            logging_files.add(rel)
    ev = {"apm_or_error_tracking": tools, "tracing": sorted(tracing), "alerting_rules": sorted(alert),
          "slo_definitions": sorted(slo), "dashboards_as_code": sorted(dash),
          "on_call": sorted(oncall), "logging": sorted(logging_files), "code_files": code_files}
    sre_parts = [n for n, s in (("SLOs", slo), ("dashboards", dash), ("on-call", oncall)) if s]
    if tracing and len(sre_parts) >= 2:
        value = "Full SRE"
        reason = "distributed tracing (%s) plus %s" % (sorted(tracing)[0], " and ".join(sre_parts))
    elif tools or alert:
        value = "APM+Alerting"
        names = sorted(tools)
        reason = "found %s" % ", ".join("%s (%s)" % (n, tools[n][0]) for n in names[:3])
        if alert:
            reason += ("; " if names else "") + "alert rules (%s)" % sorted(alert)[0]
        if tracing and sre_parts:
            reason += "; tracing + %s only, Full SRE needs tracing plus two of SLOs, dashboards, " \
                      "on-call" % sre_parts[0]
    elif logging_files:
        value = "Basic"
        reason = "logging only (e.g. %s); no APM, error-tracking SDK or alert rules found" % \
                 sorted(logging_files)[0]
    else:
        value = "None"
        reason = "no logging, APM or alerting found" + \
                 (" (no source code files)" if code_files == 0 else "")
    if value in ("None", "Basic"):
        reason += "; monitoring set up outside this repo (e.g. a cluster-level agent) is not visible"
    return value, reason, ev


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Decide Q/R/S (CI on PRs, deployment, monitoring) for "
                                             "one repository on GitHub, GitLab or Bitbucket.")
    ap.add_argument("--repo", help="owner/repo (GitHub), group/project (GitLab) or "
                                   "workspace/repo (Bitbucket); default: from the clone's origin")
    ap.add_argument("--path", help="path to a full (non-shallow) local clone")
    ap.add_argument("--host", choices=["auto", "github", "gitlab", "bitbucket"], default="auto",
                    help="hosting service (default: detect from the clone's origin URL)")
    ap.add_argument("--sample", type=int, default=40, help="merged PRs/MRs to check (default 40)")
    ap.add_argument("--no-api", action="store_true", help="do not call any hosting API")
    ap.add_argument("--list-repos", metavar="ORG",
                    help="only list the repositories of this GitHub org / GitLab group / "
                         "Bitbucket workspace (needs --host) and exit")
    args = ap.parse_args()

    if args.list_repos:
        if args.host == "auto":
            sys.exit("error: --list-repos needs --host github|gitlab|bitbucket")
        print(json.dumps(list_repos(args.host, args.list_repos), indent=2))
        return
    if not args.path:
        sys.exit("error: --path is required")
    root = os.path.abspath(args.path)
    if not git(root, "rev-parse", "--git-dir"):
        sys.exit("error: %s is not a git clone" % root)
    r_kind, web_host, r_path = remote_info(root)
    kind = r_kind or "github" if args.host == "auto" else args.host
    repo = args.repo or r_path
    if not repo:
        sys.exit("error: could not read the repo name from origin; pass --repo")

    out = {"repo": repo, "host": kind}
    if git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        out["warning"] = "shallow clone: history-based answers are unreliable; re-clone without --depth"

    host, api_status = None, "disabled (--no-api)"
    if not args.no_api:
        same_host = web_host if (r_kind == kind) else None
        host, src, problem = make_host(kind, repo, root, same_host)
        if problem:
            api_status, host = "unavailable: " + problem, None
        else:
            info_, err = host.repo_info()
            if err:
                api_status = "unavailable: %s%s" % (err, "" if src else " (no token found)")
                host = None
            else:
                api_status = "ok (auth: %s)" % src if src else "ok (no token, public repo only)"
                out["repo_info"] = info_
    out["api"] = api_status

    ts_raw = [int(x) for x in git(root, "log", "--format=%at", "HEAD").split()]
    ts_all = [t for t in ts_raw if MIN_VALID_TS <= t <= time.time() + 86400]
    first_ts, last_ts = (min(ts_all), max(ts_all)) if ts_all else (0, 0)
    months = sorted({month_key(t) for t in ts_all})
    info = scan_repo(root)
    pr_pack = host.merged_prs() if host is not None else ([], None, None)

    q, q_reason, q_method, q_ev = decide_q(root, host, pr_pack, info, months, first_ts, last_ts,
                                           max(1, args.sample))
    r, r_reason, r_ev = decide_r(host, info, q, q_ev)
    s, s_reason, s_ev = decide_s(root, info)
    if q == "Yes" and r == "None":
        r, r_reason = "Basic CI", "CI checks ran on PRs, so a CI pipeline exists; " + r_reason

    out["ci_checks_on_prs"] = q
    out["deployment_infrastructure"] = r
    out["monitoring_observability"] = s
    out["measurement_notes"] = ["Q ci_checks_on_prs=%s: %s" % (q, q_reason),
                                "R deployment_infrastructure=%s: %s" % (r, r_reason),
                                "S monitoring_observability=%s: %s" % (s, s_reason)]
    hist, hist_ev = history_fields(root, ts_all, len(ts_raw) - len(ts_all))
    if "warning" in out:
        hist["notes"].insert(0, "shallow clone: first_commit_date, active_months and "
                                "ticket_linked_commit_ratio cover only the fetched history; re-clone "
                                "with full history")
    out["computed_fields"] = hist
    if host is not None and kind != "github":
        out["host_fields"] = host.host_fields(info, pr_pack[0], pr_pack[1])
    elif kind != "github":
        out["host_fields"] = {"note": "no API access: is_fork, total_pr_count, reviewed_pr_count "
                                      "and visibility_history need the hosting API; use fallbacks"}
    out["evidence"] = {"q_method": q_method, "q": q_ev, "r": r_ev, "s": s_ev, "computed": hist_ev,
                       "ci_files": info["ci"][:20], "api_calls": host.api.calls if host else 0}
    print(json.dumps(out, indent=2, default=list))


if __name__ == "__main__":
    main()
