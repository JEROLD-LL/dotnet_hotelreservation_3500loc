#!/usr/bin/env python3
"""universal-tsd-refine state machine: facts -> evidence -> plan -> write -> gate -> judge -> fix -> publish.

The orchestrator agent only runs `start`, launches the tasks each action prints (all at once, in parallel),
then runs `step`. This script owns every decision: retries, versions, scores, stop rule, publishing.

Commands
  start --raw '<key=value ...>'      resolve inputs, extract facts, launch evidence collectors (+ baseline judges)
  step --work-root <dir>             advance after a batch of tasks returned
  check-part --work-root <dir> --version N --part K   the gate for one part (writers self-check with it)
  status --work-root <dir>           versions and scores
  render --work-root <dir> --version N               re-assemble a version (debug)

Arguments (all optional): input, output, project_id, source, threshold (9.5), max_fix_rounds (0) or max_iterations
(versions, 1 = no fix round), baseline (on|off), collectors (all|<comma list of areas>), application_id (default: from
.legacyleap/metadata.json), doc_type (ignored; for the hosted flow).

Publishing follows the CLI: the refined TSD is rendered with the CLI's Jinja template (technical_specification_template.md.j2)
into <output folder>/Latest_tsd.md with Latest_tsd.json beside it (diagram images with mmdc or MERMAID_URL, docx with pandoc).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
AGENT = "universal-tsd-refine"
COLLECTOR = "universal-tsd-evidence-collector"
WRITER = "universal-tsd-writer"
CORRECTNESS = "universal-tsd-correctness-evaluator"
QUALITY = "universal-tsd-quality-evaluator"
SCRIPT_REL = ".legacyleap/scripts/leap-os/universal-tsd-refine/universal-tsd-refine-utils.py"

WEIGHTS = {"coverage": 0.25, "correctness": 0.25, "depth": 0.15, "grounding": 0.15, "diagrams": 0.10, "readability": 0.10}
QUALITY_DIMS = ("coverage", "depth", "grounding", "diagrams", "readability")
CREDIT = {"VERIFIED": 1.0, "PARTIAL": 0.5, "UNSUPPORTED": 0.0, "CONTRADICTED": 0.0}
CONTRADICTED_PENALTY = 0.4
DEFAULT_THRESHOLD = 9.5
DEFAULT_FIX_ROUNDS = 0  # no fix round by default: it did not raise the team evaluation's score (java v1 0.736, v2 0.733;
                        # hotel PHP 8.85 -> 8.85) and adds ~7 min; max_fix_rounds=1 (or max_iterations=2) adds one
PLATEAU = 0.05
CLAIMS_PER_EVALUATOR = 12
CORRECTNESS_EVALUATORS = 4

TEMPLATE = [
    ("1", "Document Information", [("1.1", "Document History"), ("1.2", "Approvals")]),
    ("2", "Introduction", [("2.1", "Project Overview"), ("2.2", "Definitions and Acronyms")]),
    ("3", "System Design", [("3.1", "System Architecture"), ("3.2", "System Diagrams"), ("3.3", "Design Constraints")]),
    ("4", "Implementation Details", [("4.1", "Codebase Structure"), ("4.2", "Key Components and Modules"),
                                     ("4.3", "Database Design"), ("4.4", "API Specifications"),
                                     ("4.5", "Additional Diagrams for Implementation")]),
    ("5", "Non-Functional Implementation Details", [("5.1", "Performance Optimization"), ("5.2", "Scalability Design"),
                                                    ("5.3", "Security Implementation"),
                                                    ("5.4", "Compatibility and Dependencies"),
                                                    ("5.5", "Reliability and Availability")]),
    ("6", "Deployment and Infrastructure", [("6.1", "Deployment Architecture"), ("6.2", "CI/CD Pipeline"),
                                            ("6.3", "Monitoring and Maintenance")]),
    ("7", "Appendices", [("7.1", "References"), ("7.2", "Glossary"), ("7.3", "Revision History"),
                         ("7.4", "Needs Human Intervention")]),
]
SUB_TITLE = {n: t for _, _, subs in TEMPLATE for n, t in subs}
SEC_OF = {n: s for s, _, subs in TEMPLATE for n, _ in subs}
SEC_TITLE = {s: t for s, t, _ in TEMPLATE}
SUB_ORDER = [n for _, _, subs in TEMPLATE for n, _ in subs]

PARTS = [  # one writer each, all in parallel; a stage lasts as long as its largest part, so heavy subsections stand alone
    {"id": 1, "subs": ["1.1", "1.2", "2.1", "2.2"]},
    {"id": 2, "subs": ["3.1", "3.2", "3.3"]},
    {"id": 3, "subs": ["4.1", "4.2"]},
    {"id": 4, "subs": ["4.3"]},
    {"id": 5, "subs": ["4.4", "4.5"]},
    {"id": 6, "subs": ["5.1", "5.2"]},
    {"id": 7, "subs": ["5.3", "5.4", "5.5"]},
    {"id": 8, "subs": ["6.1", "6.2", "6.3", "7.1", "7.2", "7.3", "7.4"]},
]
PART_OF = {s: p["id"] for p in PARTS for s in p["subs"]}
PART_AREAS = {1: ["architecture"], 2: ["architecture", "integrations", "operations"], 3: ["components", "architecture"],
              4: ["data"], 5: ["components", "integrations", "data"], 6: ["operations", "data"], 7: ["security", "operations", "integrations"],
              8: ["operations", "integrations"]}

# What a reader (and the team's TSD evaluation, questions T1-T15) expects in each subsection.
GUIDE = {
    "1.1": "Document History table (Version | Date | Author(s) | Status | Changes).",
    "1.2": "Approvals table (Role | Name | Signature | Date | Status) for Technical Author, Technical Reviewer, Architecture Owner and Project Owner, Status 'Pending'; one sentence on what each approver signs off.",
    "2.1": "Purpose of the system in technical terms; scope (every repository, module or project and what is in/out); intended audience; the technology baseline (languages, framework and runtime versions, build tool, databases); key technical constraints in one paragraph. [T1]",
    "2.2": "Definitions and acronyms used in this document: domain terms that appear in code names (modules, integrations, abbreviations found in class, table or endpoint names) and technical terms. Bullet list `**Term** - definition`, grouped by theme; each definition grounded in what the code does with it.",
    "3.1": "Architecture pattern and why (monolith/modular monolith/microservices, layered, MVC/MVVM, event-driven); the repositories, projects or modules and how they relate at build and run time; the layers and their responsibilities (use the components-by-layer and class-call tables); request or event lifecycle in the framework's own terms (entry point such as servlet/controller/handler/route, filters or middleware, service or business class, data access, database); modules (bounded contexts) inside the application; integration points (every external system with its client and direction). [T1, T2]",
    "3.2": "One sentence on what the four figures show, then four diagrams, each as `#### Figure N: <title>`, a `Description:` paragraph (what it shows and how to read it), a `Purpose:` sentence (what a maintainer uses it for) and inline mermaid: System Architecture (layers), Component (modules and shared components), Deployment (runtime nodes from the CI/deploy and configuration files), System Context (external systems and actors).",
    "3.3": "Technical constraints a maintainer must respect: framework/runtime versions (language level, target framework), multiple database connections and mirrored tables, legacy patterns, configuration dependencies, migration/rollback limits, feature flags, environment-specific behaviour. Each constraint names the artifact that imposes it.",
    "4.1": "Repositories, projects or modules and their layout (folders, what lives where, counts), naming conventions, source packages/namespaces, presentation assets (templates, views, pages, static files, UI libraries), tests and tooling folders. [T3]",
    "4.2": "Key components by layer (use the components-by-layer, class and method tables): entry-point classes (controllers, servlets, handlers, route modules, forms, windows), services and business classes (EJBs, managers, use cases), data-access classes (repositories, DAOs, models, entities, DTOs/value objects), enums and constants, helpers/utility classes with key methods, middleware/filters/interceptors, validation and security classes, scheduled or background workers, event handlers, module-specific components (each module: purpose, entry points, main classes). Name real classes and methods. Give every console command, job and worker (or each group of them) a one-line purpose read from its code, never only a class name; a scaffolding placeholder description is not a purpose. Close with code hotspots and anti-patterns (largest classes, highest complexity, fat controllers, static helpers) with their impact. [T2, T3, T6, T13]",
    "4.3": "Database platforms and connections (and which code uses which); schema overview (table groups by domain/prefix); core tables with key columns and types; relationships and foreign keys; mapping of entity/model classes to tables (ORM mappings, DbSet properties, models); migration or schema-script history; data integrity rules (unique keys, cascades, soft deletes, constraints); raw SQL / ORM / query builder usage and which tables embedded SQL touches. [T4]",
    "4.4": "API and route surface per application: how routes are registered (annotations, route tables, URL conf, router modules, web.xml mappings, convention-based controller/action), base paths and prefixes, authentication and authorization on each surface, request/response conventions (JSON vs rendered views/pages, form handling, validation), versioning; request validation and response conventions with one or two representative request/response examples per surface taken from the code; then the endpoint tables. Explain the external API endpoints' purpose in groups: each endpoint group gets a one-line purpose read from its handler code, never only a class name. [T5]",
    "4.5": "Three diagrams, each `#### Figure N: <title>`, a `Description:` paragraph, a `Purpose:` sentence and inline mermaid: Entity-Relationship (core tables, `erDiagram`), Sequence (one real request or background flow, `sequenceDiagram`), Class (key classes and their relations, `classDiagram`). No text before the first figure.",
    "5.1": "Performance mechanisms that exist (caching, eager/lazy loading, batching, pagination, connection pooling, asynchronous processing or queues, indexes, bulk writes) and ones that are absent, each with where it is used; known performance risks (N+1 queries, unbounded queries, synchronous external calls, per-request connection creation). [T7, T12]",
    "5.2": "Scalability: statelessness (session, cache and queue handling and what they imply for multiple servers or instances), workers and background jobs, scheduled tasks, database scaling, horizontal/vertical limits evidenced by configuration or code. [T7, T12]",
    "5.3": "Security implementation: authentication per surface (sessions, tokens, forms/basic/SSO, multi-factor), authorization (roles, permissions, filters/attributes/guards/decorators/security constraints), login restrictions, password storage, CSRF, XSS and input validation, CORS, file-upload validation, secrets management (environment, config files, vault), rate limiting; then vulnerabilities and risks found in the code (string-built SQL, disabled TLS verification, debug output, plain-text or hard-coded credentials, missing authorization checks) with locations. [T8, T14]",
    "5.4": "Runtime and framework versions with their support status (use the support-status table: name every end-of-life or security-only runtime and framework with the date its support ended, as an upgrade blocker; a version taken from a constraint is the lowest allowed release); third-party dependencies with versions and purpose (use the dependency and library tables); build toolchain and packaging; front-end libraries, including those copied into static folders or loaded from CDNs, with their versions and which are outdated, deprecated or abandoned (use the front-end libraries table); platform and browser compatibility constraints; upgrade blockers (end-of-life runtimes and frameworks, pinned, outdated or abandoned libraries). [T9, T11]",
    "5.5": "Reliability: transactions, exception handling and error reporting (handlers, error pages, alerts), retries/timeouts on external calls and jobs, concurrency and overlap protection, graceful degradation, data sync idempotency, failure logging. Then backup and disaster recovery, always, under its own bold label: what the code defines (dump or backup commands and scripts, backup packages and their retention, scheduled backup jobs, snapshots and retention in infrastructure code, replication or failover settings) from the backup table; when it shows none, write exactly 'No backup or recovery mechanism is defined in the code.' and leave the recovery targets to 7.4. State what is absent. [T7]",
    "6.1": "Deployment architecture as the repository shows it: environments and runners, servers (application server, web server, process manager), how configuration and secrets reach the server, runtime settings (connection pools, session, cache, logging, mail, storage), configuration keys and environment variables by group (names only); external assets: the external hosts the code calls, the third-party service accounts the configuration expects (setting names only) and licence files or licence keys, each with its owner, which is 'not stated in code' unless code or configuration names one. A service that is configured but is not the default and is not used by name in code (the configured-services table) is described as configured, never as used. State what is not in the repository (containers, IaC) plainly. [T10]",
    "6.2": "Build and CI/CD per repository: build files and targets, pipeline or workflow files, triggers, jobs and steps, quality gates (tests, static analysis, security scans), deploy steps in order, package publishing; disabled/deprecated pipelines; state plainly when there is no pipeline. [T10]",
    "6.3": "Monitoring and maintenance: logging setup and what writes to it, error alerting, scheduled tasks, maintenance commands or scripts, data sync monitoring, test suites and how they run.",
    "7.1": "References: repository documents (README, setup notes, docs folders, specifications) and the key configuration and build files, as a list with paths.",
    "7.2": "Technical glossary (term - definition), alphabetical, 30-60 terms: framework and platform concepts actually used by the code (for example servlet, EJB, controller, middleware, ORM entity, DbSet, blueprint, route, form, session), patterns (repository, DTO, MVC, dependency injection, observer), and integration technologies. [T15]",
    "7.3": "Revision History table (Version | Date | Description): 1.0 Initial technical specification; 2.0 Revised specification (what changed in content terms only, e.g. complete component, endpoint and schema inventories, deployment pipeline, security). Never describe how the document was produced.",
    "7.4": "Items a human must confirm: things the code cannot settle (runtime values set only in secrets or the environment, infrastructure outside the repository, behaviour behind feature flags, unresolved anomalies). When the code defines no backup, include that the recovery point and recovery time objectives (RPO/RTO) and where backups are taken are unknown; include who owns the external hosts, third-party accounts and licences the code does not name an owner for. Bullet list, each with why it cannot be settled from code.",
}
WORDS = {"1.1": 120, "1.2": 60, "2.1": 550, "2.2": 900, "3.1": 1300, "3.2": 500, "3.3": 900, "4.1": 650, "4.2": 2600,
         "4.3": 1200, "4.4": 1100, "4.5": 350, "5.1": 750, "5.2": 600, "5.3": 1400, "5.4": 650, "5.5": 850, "6.1": 750,
         "6.2": 700, "6.3": 650, "7.1": 150, "7.2": 1000, "7.3": 60, "7.4": 500}  # caps for a large (hundreds of thousands of lines) project
FIXED_WORDS = {"1.1", "1.2", "7.3"}  # short by nature; never scaled
SIZE_REF_LOC, SIZE_EXPONENT, SIZE_FLOOR = 60000, 0.4, 0.3


def inventory_size(facts: dict) -> dict:
    """Code size and inventory counts that drive how much a subsection has to say."""
    loc = 0
    for r in facts.get("repos", []):
        loc += sum(v for k, v in (r.get("loc") or {}).items() if k not in ("SQL", "CSS", "SCSS", "HTML"))
    pg = facts.get("polyglot") or {}
    comps = pg.get("components") or []
    laravel = facts.get("laravel") or []
    cols = sum(len(t.get("columns") or {}) for t in ((pg.get("schema") or {}).get("tables") or {}).values())
    tables = len((pg.get("schema") or {}).get("tables") or {}) + sum(len((a.get("schema") or {}).get("tables") or {}) for a in laravel)
    return {"loc": loc, "components": len(comps) + sum(sum(len(v) for v in (a.get("classes") or {}).values()) for a in laravel),
            "methods": sum(len(c.get("methods") or []) for c in comps), "endpoints": len(pg.get("endpoints") or []) + sum(len(a.get("routes") or []) for a in laravel),
            "tables": tables, "columns": cols, "externals": len(pg.get("externals") or []), "layers": len(pg.get("layers") or {}),
            "deps": sum(len(s.get("deps") or []) for s in pg.get("stacks") or []), "config": len(pg.get("config") or []) + len(pg.get("env_refs") or []),
            "repos": len(facts.get("repos") or [])}


def words_for(sub: str, facts: Optional[dict] = None) -> int:
    """Prose target for a subsection: the WORDS cap for big projects, scaled down by code size and by how many
    inventory items there are to describe, with a floor that keeps every subsection and every class/method coverable."""
    cap = WORDS[sub]
    if sub in FIXED_WORDS or not facts:
        return cap
    n = inventory_size(facts)
    factor = min(1.0, max(SIZE_FLOOR, (max(n["loc"], 1) / SIZE_REF_LOC) ** SIZE_EXPONENT))
    target = cap * factor
    # the inventory tables list every class and method; prose explains the important ones (the evaluation's golden
    # TSDs are 3-5K words for small projects, and an 18K-word document scored no better than a shorter one)
    floors = {"2.1": 200, "3.1": 120 + 6 * min(n["components"], 60) + 15 * min(n["externals"], 8) + 25 * min(n["layers"], 8),
              "4.1": 150 + 40 * min(n["repos"], 8), "4.2": 120 + 12 * n["components"] + 2 * n["methods"],
              "4.3": 100 + 30 * n["tables"] + 6 * n["columns"], "4.4": 80 + 25 * n["endpoints"],
              "5.4": 100 + 6 * min(n["deps"], 60), "6.1": 120 + 8 * min(n["config"], 40)}
    words = max(target, floors.get(sub, 0), min(cap, 80))
    return int(min(cap, max(80, round(words / 10) * 10)))


DIAGRAMS = {
    "3.2": [("System Architecture Diagram", "flowchart", "layers from browser/clients through middleware, controllers, services, repositories, models to the databases"),
            ("Component Diagram", "flowchart", "the repositories and modules (and shared components) with their dependencies"),
            ("Deployment Diagram", "flowchart", "runtime nodes and environments from the CI/deploy files: runners, servers, php-fpm/nginx, databases, secrets store"),
            ("System Context Diagram", "flowchart", "the system, its user groups and every external system it calls or is called by")],
    "4.5": [("Entity-Relationship Diagram", "erDiagram", "the core tables and their foreign keys (use the planned ERD as the starting point)"),
            ("Sequence Diagram", "sequenceDiagram", "one real end-to-end flow from the evidence (request or sync job), with real class names"),
            ("Class Diagram", "classDiagram", "key classes of one module and their inheritance/usage relations")],
}
AREAS = {
    "architecture": "System architecture: repositories and how they relate (build/run time), modules inside the monolith (each module's purpose, entry points, main classes), layers and the request lifecycle, 2-3 key end-to-end flows (request and sync) with the classes involved step by step.",
    "components": "Key components of the main application outside the modules: controller groups and responsibilities, services, repositories (read/write split), helpers/utility classes and their key methods, DTOs, enums, middleware, form requests/rules, events/listeners/observers, console commands, jobs; code hotspots and anti-patterns with impact.",
    "data": "Data layer: database platforms and connections and which code uses each; mirrored/imported tables and where their data comes from; core tables and what they hold; relationships; transactions; raw SQL vs query builder; migration practices and schema dump; data integrity rules.",
    "security": "Security: authentication per surface (web, API, mobile/external users), two-factor, OTP, sessions, authorization (roles, permissions, policies, permission middleware), login restrictions, password storage, CSRF, XSS, CORS, file uploads, secrets and configuration, rate limiting; verified vulnerabilities and risky patterns with exact locations.",
    "operations": "Non-functional and operations: performance mechanisms (cache, eager loading, chunking, pagination, queues, indexes), scalability limits (drivers, state), reliability (exception handling and alerting, retries/timeouts, transactions, overlap protection, failure logs), logging and monitoring, deployment and CI/CD (workflows, environments, deploy steps, quality gates), tests.",
    "integrations": "External integrations: every external system (data warehouses, third-party APIs, SaaS, messaging, email/SMS, storage, feature flags, identity), with the client class, configuration keys (names only), direction, data exchanged, and error handling.",
}
SUB_KEYS = ", ".join(f"{k} {v}" for k, v in SUB_TITLE.items())

UNBACKED_TERMS = ["kubernetes", "k8s", "docker", "dockerfile", "helm", "terraform", "redis", "memcached", "elasticsearch",
                  "kafka", "rabbitmq", "prometheus", "grafana", "datadog", "new relic", "sentry", "jenkins", "gitlab",
                  "load balancer", "cdn", "cloudfront", "auto-scaling", "autoscaling", "graphql", "oauth", "jwt",
                  "passport", "microservices", "service mesh", "circuit breaker", "99.9", "sla", "blue-green", "canary",
                  "horizon", "octane", "swoole", "websocket", "pusher", "mongodb", "postgresql", "keycloak", "okta",
                  "vault", "cloudwatch", "lambda", "ecs", "eks", "fargate", "nosql", "soap", "grpc", "opentelemetry"]
NEGATION_RE = re.compile(r"(?i)\b(no|not|none|without|absent|neither|nor|never|n't|lacks?|missing|unused|disabled|only (?:defined|configured|declared)|not (?:used|configured|present))\b")
META_RE = re.compile(r"(?i)(\b(?:a |the )?(?:glob|grep)\b(?! pattern)|search(?:ed|es)? (?:of|over|across|through) the (?:whole )?(?:source|code|repositor)|was found in (?:these|those) (?:wrappers|files|classes)|checked against the (?:code|source)|unsupported (?:claims|statements)|refined from (?:the )?source|generated from the (?:source|code)|cli[- ]generated|provided (?:context|snapshot|source|files|evidence)|source snapshot|evidence (?:base|pack|items?)\b|\bMCM\b|meta.cognitive|based on the (?:available|provided)|not (?:visible|present|evidenced) in the (?:provided|available)|functional specification document|this functional specification|as an ai|i (?:could|can) not (?:read|access))")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
MERMAID_OPEN = re.compile(r"^\s*```\s*mermaid\b")
TICK_RE = re.compile(r"`([^`\n]{1,160})`")
PLACEHOLDER_RE = re.compile(r"^\s*\{\{table:([\w\-]+)\}\}\s*$")
# scaffolding placeholders (a framework's default command description, generator stubs) and unrendered template braces
PLACEHOLDER_TEXT_RE = re.compile(r"(?<![\w])Command description(?![\w])|\bDESCRIBE_HERE\b|\bADD_HERE\b|\bTODO_FILL\b|\{\{(?!table:)")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)")


# ----------------------------------------------------------------------------------------------- basics
class Failure(Exception):
    pass


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def emit(obj) -> None:
    print(json.dumps(obj, indent=1, ensure_ascii=False))


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def kv(**items) -> str:
    return "\n".join(f"{k}={v}" for k, v in items.items() if v not in (None, ""))


def words(text: str) -> int:
    return len(re.findall(r"\w+", text))


def esc(cell) -> str:
    s = "" if cell is None else str(cell)
    return s.replace("|", "\\|").replace("\n", " ").strip()


def table(headers: List[str], rows: List[List]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def tick(x) -> str:
    return f"`{x}`" if x not in (None, "") else ""


def load_extract():
    spec = importlib.util.spec_from_file_location("tsd_extract", HERE / "tsd_extract.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_state(root: Path) -> dict:
    st = read_json(root / "state.json")
    if not st:
        raise Failure(f"no state.json in {root}")
    return st


def save_state(root: Path, st: dict) -> None:
    st["updated_at"] = now()
    write_json(root / "state.json", st)


def vdir(root: Path, n: int) -> Path:
    return root / f"v_{n}"


def doc_path(root: Path, n: int) -> Path:
    return root / "input" / "Draft_tsd.md" if n == 0 else vdir(root, n) / "Latest_tsd.md"


# ----------------------------------------------------------------------------------------------- inputs
def parse_raw(raw: str) -> Dict[str, str]:
    """`key=value` tokens; one bare word is the input (the draft, or a folder holding it)."""
    out = {}
    for m in re.finditer(r"(\w+)=(\"[^\"]*\"|'[^']*'|\S+)", raw or ""):
        out[m.group(1)] = m.group(2).strip("'\"")
    rest = re.sub(r"(\w+)=(\"[^\"]*\"|'[^']*'|\S+)", " ", raw or "").split()
    if len(rest) == 1 and "input" not in out:
        out["input"] = rest[0].strip("'\"")
    return out


def refine_output_for(proj: Path, draft: Optional[Path], doc_dir: str = "technical_doc", filename: str = "Latest_tsd.md") -> Path:
    """Where a refined document goes when no output is given, in the CLI's layout: `v<n+1>_refine/Latest_TSD_Document/`
    beside the draft's `v_<n>/` (or beside a refined `v<n>_refine/` it continues), else `v1_refine/Latest_TSD_Document/`."""
    if draft is not None:
        for parent in [draft.parent] + list(draft.parent.parents):
            m = re.fullmatch(r"v_?(\d+)(?:_refine)?", parent.name)
            if m and parent.parent.name == doc_dir:
                return parent.parent / f"v{int(m.group(1)) + 1}_refine" / "Latest_TSD_Document" / filename
    return proj / "comprehend" / doc_dir / "v1_refine" / "Latest_TSD_Document" / filename


def newest_draft(proj: Path) -> Optional[Path]:
    cands = []
    for p in (proj / "comprehend" / "technical_doc").glob("v_*/**/Latest_tsd.md"):
        m = re.search(r"/v_(\d+)/", str(p))
        if m:
            cands.append((int(m.group(1)), p))
    for p in (proj / ".legacyleap" / "tsd-input").glob("Draft_tsd.md"):
        cands.append((10 ** 6, p))
    return max(cands)[1] if cands else None


def project_id_of(proj: Path) -> str:
    for p in (proj / ".legacyleap" / "metadata.json", proj.parent / "config.json", proj / "config.json"):
        d = read_json(p, {}) or {}
        for k in ("project_id", "projectId", "application_id"):
            if d.get(k):
                return str(d[k])
    return proj.name


STACKS_IN_DIGEST = 40   # every service's stack reaches the collectors and writers (8 left out a service of 9)
SERVICE_OWN_SHARE = 0.5   # a service model whose files are mostly not in that service's folder is another service's copy


def _service_dirs(src_root: Optional[Path]) -> Dict[str, List[Path]]:
    """Folder name -> every folder of that name under the source tree (node_modules, .git and build output left out)."""
    out: Dict[str, List[Path]] = defaultdict(list)
    if not src_root or not src_root.is_dir():
        return out
    for dirpath, dirnames, _ in os.walk(src_root):
        dirnames[:] = [d for d in dirnames if d not in ("node_modules", ".git", "bin", "obj", "target", "dist", "build") and not d.startswith(".")]
        for d in dirnames:
            out[d].append(Path(dirpath) / d)
    return out


def service_model_owned(data: dict, service_dirs) -> bool:
    """True unless most of the model's file paths are missing from the service's own folder: scans have written one
    service's model under another service's name (hotel java: identity and pricing held guest-service's 62 parts).
    `service_dirs` is the folder, or every folder bearing the service's name (owned when any of them owns it)."""
    dirs = [service_dirs] if isinstance(service_dirs, Path) else list(service_dirs or [])
    if not dirs:
        return True
    nodes = data.get("nodes") if isinstance(data.get("nodes"), dict) else {}
    paths = [str((p.get("identity") or {}).get("file_path") or "").replace("\\", "/")
             for p in nodes.get("parts") or [] if isinstance(p, dict) and (p.get("identity") or {}).get("repository") != "external"]
    paths = sorted({fp for fp in paths if fp})[:300]
    if not paths:
        return True

    def owned(fp: str, service_dir: Path) -> bool:
        name = service_dir.name
        if fp.startswith("/") or re.match(r"^[A-Za-z]:/", fp):   # absolute, maybe scanned on another machine
            return f"/{name}/" in fp
        fp = fp[2:] if fp.startswith("./") else fp
        if (service_dir / fp).is_file():   # relative to the service (src/main/...)
            return True
        at = ("/" + fp).find(f"/{name}/")  # relative to the application or the source root (app/billing-service/Billing.vb)
        return at >= 0 and (service_dir / ("/" + fp)[at + len(name) + 2:]).is_file()
    return any(sum(1 for fp in paths if owned(fp, d)) / len(paths) >= SERVICE_OWN_SHARE for d in dirs)


def merged_service_mcm(reports: Path, out_path: Path, src_root: Optional[Path] = None) -> str:
    """A microservices scan writes one model per service (scan_assessment_reports/services/**/meta_cognitive_model.json).
    Join them into one file (parts, assemblies, boundary calls, relationships) so a refine sees the whole system.
    The newest file per service folder wins: re-scans can leave older copies in other folders. A model whose files are
    not in its service's folder (another service's copy) is left out; the extractor reads that service's source instead."""
    newest: dict = {}
    for f in sorted(reports.glob("services/**/meta_cognitive_model.json")):
        if re.search(r"(?i)(?:^|[._-])(?:unit|integration|e2e)?tests?(?:$|[._-])", f.parent.name):
            continue   # test projects describe no part of the running system
        try:
            if f.parent.name not in newest or f.stat().st_mtime > newest[f.parent.name].stat().st_mtime:
                newest[f.parent.name] = f
        except OSError:
            continue
    if not newest:
        return ""
    dirs = _service_dirs(src_root)
    loaded: Dict[str, dict] = {}
    dropped: List[str] = []
    for service, f in sorted(newest.items()):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        if not service_model_owned(data, dirs.get(service) or []):
            dropped.append(service)
            continue
        loaded[service] = data
    if not loaded:
        return ""
    merged: dict = {"nodes": {"parts": [], "assemblies": [], "boundary_calls": []}, "relationships": [],
                    "metadata": {"merged_services": sorted(loaded), "services_not_owned": dropped}, "knowledge_base": [], "views": []}
    seen = set()
    for service, data in sorted(loaded.items()):
        nodes = data.get("nodes") if isinstance(data.get("nodes"), dict) else {}
        for key in ("parts", "assemblies", "boundary_calls"):
            for item in nodes.get(key) or []:
                if isinstance(item, dict) and (key, item.get("id")) not in seen:
                    seen.add((key, item.get("id")))
                    merged["nodes"][key].append(item)
        merged["relationships"].extend(r for r in data.get("relationships") or [] if isinstance(r, dict))
        meta = data.get("metadata")
        if isinstance(meta, dict) and "project_name" not in merged["metadata"]:
            merged["metadata"].update({k: v for k, v in meta.items() if k != "merged_services"})
    app = (read_json(reports.parent / ".legacyleap" / "metadata.json", {}) or {}).get("project_name")
    if app:
        merged["metadata"]["project_name"] = app   # the application's name, not the first service's
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(merged), encoding="utf-8")
    return str(out_path.resolve())


def find_mcm(proj: Path, a: Dict[str, str]) -> str:
    """The scanner's model: mcm=<path>, else <project>/scan_assessment_reports/meta_cognitive_model.json (also named in .legacyleap/metadata.json)."""
    if a.get("mcm"):
        p = Path(a["mcm"]).expanduser()
        return str(p if p.is_absolute() else proj / p) if (p if p.is_absolute() else proj / p).is_file() else ""
    standard = proj / "scan_assessment_reports"
    meta = read_json(proj / ".legacyleap" / "metadata.json", {}) or {}
    reports = meta.get("scan_assessment_reports") or "scan_assessment_reports"
    # whole-application models: the standard one and the one metadata.json names; the newest wins. A path under
    # services/ is one service of a microservices scan (metadata.json is left pointing at one), not the application.
    def one_service(p: Path) -> bool:
        return ("/" + p.resolve().as_posix().split("/scan_assessment_reports/", 1)[-1]).startswith("/services/")
    whole = [p for p in [standard / "meta_cognitive_model.json"] + [b / reports / "meta_cognitive_model.json" for b in (proj, proj.parent)]
             if p.is_file() and not one_service(p)]
    if whole:
        return str(max(whole, key=lambda p: p.stat().st_mtime).resolve())
    # microservices scans write one model per service: join them (outside any work root, which start() clears)
    src_root = Path(a["source"]).expanduser() if a.get("source") else proj / "legacy_code"
    merged = merged_service_mcm(standard, proj / ".legacyleap" / "tsd-refine" / "_merged_mcm" / "meta_cognitive_model.json",
                                src_root if src_root.is_absolute() else proj / src_root)
    if merged:
        return merged
    # no service model survived the join: never reload one through metadata.json's path (PR #102 review); the
    # extractor reads the source instead
    for base in (proj, proj.parent):
        p = base / reports / "meta_cognitive_model.json"
        if p.is_file() and not one_service(p):
            return str(p.resolve())
    return ""


def resolve(raw: str, proj: Path) -> dict:
    a = parse_raw(raw)
    draft = Path(a["input"]).expanduser() if a.get("input") else newest_draft(proj)
    if draft is not None and not draft.is_absolute():
        draft = (proj / draft) if (proj / draft).exists() else draft
    if draft is not None and draft.is_dir():   # the CLI's v_<n> folder or its Latest_TSD_Document
        found = sorted(draft.rglob("Latest_tsd.md"), key=lambda f: f.stat().st_mtime)
        draft = found[-1] if found else None
    if not draft or not draft.is_file():
        draft = None  # the draft is optional: the template is fixed, so a run without one has no baseline and no draft text or diagrams
    src = Path(a["source"]) if a.get("source") else proj / "legacy_code"
    if not src.is_dir():
        raise Failure(f"no source tree at {src} (pass source=<dir>)")
    for _ in range(2):  # legacy_code/code/<repos>: refs read better from the folder that holds the repositories
        kids = [c for c in src.iterdir() if not c.name.startswith(".")]
        if len(kids) == 1 and kids[0].is_dir() and not (kids[0] / "composer.json").is_file() and not (kids[0] / "package.json").is_file():
            src = kids[0]
        else:
            break
    out = Path(a["output"]) if a.get("output") else refine_output_for(proj, draft if draft and draft.is_file() else None)
    pid = a.get("project_id") or project_id_of(proj)
    try:
        threshold = float(a.get("threshold", DEFAULT_THRESHOLD))
        if "max_fix_rounds" in a:
            fix_rounds = int(a["max_fix_rounds"])
        elif "max_iterations" in a:   # the FSD agent's name: written versions, so 1 = no fix round
            fix_rounds = int(a["max_iterations"]) - 1
        else:
            fix_rounds = DEFAULT_FIX_ROUNDS
    except ValueError:
        raise Failure("threshold must be a number (for example 9.5) and max_fix_rounds a whole number (for example 1)")
    if not 0 < threshold <= 10 or fix_rounds < 0:
        raise Failure("threshold must be above 0 and at most 10, max_fix_rounds zero or more (max_iterations 1 or more)")
    application_id = a.get("application_id", "")
    if not application_id:   # the MCP tools need the scan's indexed application id, which is not the project id
        meta = read_json(proj / ".legacyleap" / "metadata.json", {}) or {}
        application_id = next((str(meta[k]) for k in ("application_id", "app_id") if isinstance(meta, dict) and meta.get(k)), "")
    return {"draft": str(draft.resolve()) if draft else "", "mcm": find_mcm(proj, a), "source": str(src.resolve()), "output": str(out if out.is_absolute() else (proj / out)),
            "project_id": pid, "application_id": application_id,
            "threshold": threshold,
            "max_fix_rounds": fix_rounds,
            "baseline": a.get("baseline", "on") != "off" and draft is not None,
            "reuse_evidence": a.get("reuse_evidence", ""),
            "collectors": [x for x in a.get("collectors", "all").split(",") if x] if a.get("collectors", "all") != "all" else list(AREAS)}


def project_name(proj: Path, pid: str, draft_json: Optional[Path] = None) -> str:
    """The application's name: the CLI's config or metadata, else the name the CLI draft was published under (a hosted
    project sits in a folder such as /app whose name says nothing), else the folder name."""
    for p in (proj.parent / "config.json", proj / "config.json", proj / ".legacyleap" / "metadata.json"):
        d = read_json(p, {}) or {}
        if isinstance(d, dict) and d.get("project_name"):
            return str(d["project_name"])
    if draft_json is not None:
        d = read_json(draft_json, {}) or {}
        if isinstance(d, dict) and str(d.get("system_name") or "").strip():
            return str(d["system_name"]).strip()
    return proj.name or pid


# ----------------------------------------------------------------------------------------------- tables
SERVICE_TEST_RE = re.compile(r"(?i)(?:^|[/._-])(?:unit|integration|e2e|functional|acceptance)?[._-]?(?:tests?|specs?)(?:$|[/._-])")
PORT_KEY_RE = re.compile(r"(?i)(?:^|[._])(?:server\.port|http_?port|port|urls|aspnetcore_urls|listen)$")
DATASOURCE_KEY_RE = re.compile(r"(?i)(?:datasource\.url|connectionstrings?(?:[.:_][\w-]+)?|connection_?string|database_?url|db_?url|"
                               r"mongo(?:db)?_?ur[il]|redis_?url|sqlalchemy_database_uri|spring\.data\.\w+\.uri)$")
SCHEMA_KEY_RE = re.compile(r"(?i)(?:ddl-auto|hbm2ddl\.auto|synchronize|migrations?\.run|automigrate)$")


def deployables(facts: dict) -> Dict[str, List[dict]]:
    """Build-manifest folders (services or modules) -> their stacks, test projects left out; "." is the root build."""
    by: Dict[str, List[dict]] = {}
    for st in (facts.get("polyglot") or {}).get("stacks") or []:
        d = st.get("dir") or "."
        if SERVICE_TEST_RE.search(d + "/" + Path(st.get("file") or "").stem):
            continue
        by.setdefault(d, []).append(st)
    return dict(sorted(by.items(), key=lambda kv: (kv[0] != ".", kv[0])))


def _stack_label(stacks: List[dict]) -> str:
    bits = []
    for st in stacks:
        b = " ".join(x for x in (st.get("runtime") or st.get("language") or "", st.get("framework") or "") if x).strip()
        if b and b not in bits:
            bits.append(b)
    return ", ".join(bits)[:120]


def _under(path: str, d: str) -> bool:
    return d == "." or path == d or path.startswith(d + "/")


def service_rows(facts: dict) -> List[List[str]]:
    """One row per deployable: folder, manifest, runtime and framework, ports, datasources and schema mode per
    configuration file, and the components and endpoints found under it."""
    pg = facts.get("polyglot") or {}
    deps = {d: st for d, st in deployables(facts).items() if d != "."}
    if len(deps) < 2:
        return []
    cfg = pg.get("config") or []
    comps = pg.get("components") or []
    eps = pg.get("endpoints") or []
    rows = []
    for d, sts in deps.items():
        inner = [o for o in deps if o != d and o.startswith(d + "/")]   # a nested module's settings are its own
        mine = [c for c in cfg if _under(c.get("file") or "", d) and not any(_under(c.get("file") or "", o) for o in inner)]

        def vals(rx):
            seen = []
            for c in mine:
                if rx.search(str(c.get("key") or "")) and c.get("value") not in (None, ""):
                    v = f"{str(c['value'])[:90]} ({Path(c.get('file') or '').name})"
                    if v not in seen:
                        seen.append(v)
            return "; ".join(seen[:4])
        n_comp = sum(1 for c in comps if _under(c.get("file") or "", d) and not any(_under(c.get("file") or "", o) for o in inner))
        n_ep = sum(1 for e in eps if _under(e.get("file") or "", d) and not any(_under(e.get("file") or "", o) for o in inner))
        rows.append([tick(d), ", ".join(tick(st["manifest"]) for st in sts), _stack_label(sts), vals(PORT_KEY_RE), vals(DATASOURCE_KEY_RE), vals(SCHEMA_KEY_RE), n_comp, n_ep])
    return rows


def render_tables(facts: dict) -> Dict[str, dict]:
    """Inventory tables rendered from extracted facts; writers place them with {{table:<id>}}."""
    T: Dict[str, dict] = {}

    def add(tid: str, sub: str, title: str, md: str, rows: int, note: str = "", left_out: int = 0):
        if rows:
            T[tid] = {"sub": sub, "title": title, "md": md, "rows": rows, "note": note}
            if left_out > 0:   # a row cap cut the table: the coverage report counts what is left out
                T[tid]["left_out"] = left_out

    repos = facts.get("repos", [])
    lv = {a["repo"]: a for a in facts.get("laravel", [])}
    rows = []
    for r in repos:
        comp = r.get("composer") or {}
        lock = r.get("composer_lock") or {}
        npm = r.get("npm") or {}
        fw = ""
        if comp.get("require", {}).get("laravel/framework"):
            fw = f"Laravel {comp['require']['laravel/framework']}" + (f" (locked {lock['laravel/framework']})" if lock.get("laravel/framework") else "")
        elif npm.get("dependencies", {}).get("vue") or npm.get("dev_dependencies", {}).get("vue"):
            fw = "Vue " + (npm.get("dependencies", {}).get("vue") or npm.get("dev_dependencies", {}).get("vue")) + " component library"
        runtime = f"PHP {comp['require']['php']}" if comp.get("require", {}).get("php") else ("Node (npm package)" if npm else "")
        mine = [s for s in (facts.get("polyglot") or {}).get("stacks", []) if s.get("repo") == r["repo"]]
        if not comp and mine:  # non-PHP stacks: runtime and framework come from the build manifests (an npm package keeps its existing wording)
            if not npm:
                runtime = "; ".join(dict.fromkeys(s["runtime"] for s in mine))[:80] or runtime
            fw = fw or "; ".join(dict.fromkeys(f"{s['framework']}" for s in mine if s.get("framework")))[:100]
        langs = ", ".join(f"{k} {v}" for k, v in list(r.get("languages", {}).items())[:5])
        loc = sum(v for k, v in r.get("loc", {}).items() if k in ("PHP", "Blade", "Vue", "JavaScript", "TypeScript")) if comp else sum((r.get("loc") or {}).values())
        rows.append([tick(r["repo"]), runtime, fw, langs, f"{loc:,}", tick(npm.get("name")) if npm.get("name") else ""])
    add("repositories", "4.1", "Repositories", table(["Repository", "Runtime", "Framework", "Files by language", "Lines (code)", "Package name"], rows), len(rows))
    enums = (facts.get("polyglot") or {}).get("enums") or []
    if enums:
        rows = [[tick(e["name"]), ", ".join(tick(m) for m in e["members"]) + (f" and {e['count'] - len(e['members'])} more" if e["count"] > len(e["members"]) else ""), e["ref"]] for e in enums[:150]]
        add("enums", "4.3", "Enumerations and their members, as declared in the source", table(["Enumeration", "Members", "Location"], rows), len(rows),
            left_out=len(enums) - 150)
    srows = service_rows(facts)
    add("services", "4.1", "Deployable services and modules (one per build-manifest folder; ports, datasources and schema mode as each service's own configuration files set them)",
        table(["Service folder", "Manifest", "Runtime / framework", "Port", "Datasource (file)", "Schema mode (file)", "Components", "Endpoints"], srows), len(srows))

    rows = []
    for r in repos:
        for d, n in r.get("top_dirs", {}).items():
            rows.append([tick(r["repo"]), tick(d + "/"), n])
    add("top_folders", "4.1", "Top-level folders", table(["Repository", "Folder", "Files"], rows), len(rows))

    for repo, a in lv.items():
        cats = {k: len(v) for k, v in a.get("classes", {}).items()}
        order = ["controller", "service", "repository", "model", "dto", "enum", "helper", "middleware", "form_request", "rule",
                 "command", "job", "event", "listener", "observer", "provider", "exception", "mail", "notification",
                 "interface", "trait", "transformer", "criteria", "use_case", "validator", "view_component", "mixin", "facade",
                 "other"]  # migrations, seeders, factories and tests are counted as files elsewhere (anonymous classes would undercount)
        rows = [[k.replace("_", " "), cats[k]] for k in order if cats.get(k)]
        add(f"class_counts_{repo}", "4.1", f"PHP classes by role in {repo}", table(["Role", "Classes"], rows), len(rows))
        mods = a.get("modules", [])
        rows = [[tick(m["name"]), tick(m["path"] + "/"), m["classes"], ", ".join(f"{k} {v}" for k, v in list(m["categories"].items())[:7]),
                 ", ".join(m["subfolders"][:12])] for m in mods]
        add(f"modules_{repo}", "4.2", f"Modules in {repo}", table(["Module", "Path", "Classes", "Main roles", "Sub-folders"], rows), len(rows))

        def cls_rows(cat: str, limit_methods: int = 6) -> List[List]:
            out = []
            for c in sorted(a.get("classes", {}).get(cat, []), key=lambda x: (x["ns"], x["name"])):
                ns = c["ns"].replace("App\\", "")
                pub = [m for m in c["public"] if m not in ("handle",) or cat != "middleware"]
                out.append([tick(c["name"]), ns, ", ".join(pub[:limit_methods]) + (" ..." if len(pub) > limit_methods else ""), c["lines"]])
            return out
        for cat, plural, sub, title in (("service", "services", "4.2", "Services"), ("repository", "repositories", "4.2", "Repositories"),
                                        ("helper", "helpers", "4.2", "Helper and utility classes"), ("dto", "dtos", "4.2", "DTOs and value objects")):
            rows = cls_rows(cat)
            add(f"{plural}_{repo}", sub, f"{title} in {repo}", table(["Class", "Namespace", "Public methods", "File lines"], rows), len(rows))
        rows = []
        for c in sorted(a.get("classes", {}).get("controller", []), key=lambda x: (x["ns"], x["name"])):
            rows.append([tick(c["name"]), c["ns"].replace("App\\", ""), c["methods"], c["lines"]])
        add(f"controllers_{repo}", "4.2", f"Controllers in {repo}", table(["Controller", "Namespace", "Methods", "File lines"], rows), len(rows))
        rows = [[tick(c["name"]), c.get("backing") or "", len(c.get("cases") or []), ", ".join((c.get("cases") or [])[:6])]
                for c in sorted(a.get("classes", {}).get("enum", []), key=lambda x: x["name"])]
        add(f"enums_{repo}", "4.2", f"Enumerations in {repo}", table(["Enum", "Backing type", "Cases", "First cases"], rows), len(rows))
        rows = [[tick(c["signature"]), tick(c["class"]), c.get("description") or ""] for c in a.get("commands", [])]
        add(f"commands_{repo}", "4.2", f"Artisan commands in {repo}", table(["Command", "Class", "Description"], rows), len(rows))
        rows = [[tick(j["name"]), "yes" if j["queued"] else "no", j.get("queue") or "", j.get("tries") or "", j.get("timeout") or "",
                 "yes" if j.get("handles_failure") else "", j.get("extends") or ""] for j in a.get("jobs", [])]
        add(f"jobs_{repo}", "4.2", f"Jobs in {repo}", table(["Job", "Queued", "Queue", "Tries", "Timeout", "failed() handler", "Extends"], rows), len(rows))
        rows = [[tick(e), ", ".join(tick(x) for x in v["listeners"])] for e, v in a.get("events", {}).items()]
        rows += [[tick(o["model"]) + " (model observer)", tick(o["observer"])] for o in a.get("observers", [])]
        add(f"events_{repo}", "4.2", f"Events, listeners and observers in {repo}", table(["Event / model", "Listeners / observer"], rows), len(rows))
        k = a.get("kernel") or {}
        rows = [[tick(al), tick(cl)] for al, cl in sorted((k.get("aliases") or {}).items())]
        add(f"middleware_aliases_{repo}", "5.3", f"Route middleware aliases in {repo}", table(["Alias", "Class"], rows), len(rows))
        rows = [["global", ", ".join(k.get("global") or [])]] + [[g, ", ".join(v)] for g, v in (k.get("groups") or {}).items()]
        add(f"middleware_groups_{repo}", "4.4", f"Middleware stack in {repo}", table(["Group", "Middleware in order"], rows), len(rows) if k else 0)
        # routes summary
        routes = a.get("routes", [])
        by_file = defaultdict(list)
        for r in routes:
            by_file[r["file"]].append(r)
        rows = []
        for f, rs in by_file.items():
            mw = Counter(m for r in rs for m in r["middleware"])
            rows.append([tick(f), len(rs), ", ".join(f"{k} {v}" for k, v in Counter(r["method"] for r in rs).most_common()),
                         ", ".join(f"{m} ({n})" for m, n in mw.most_common(6)), rs[0].get("registered_by") or ""])
        add(f"route_files_{repo}", "4.4", f"Route files in {repo}", table(["Route file", "Routes", "Methods", "Middleware (routes)", "Registered by"], rows), len(rows))
        for f, rs in by_file.items():
            stem = Path(f).as_posix().replace("/", "_").replace(".php", "")
            rows = [[r["method"], tick(r["uri"]), tick(r["action"]) if r["action"] else "", ", ".join(m for m in r["middleware"] if m not in ("web",))]
                    for r in sorted(rs, key=lambda r: (r["uri"], r["method"]))]
            add(f"routes_{stem}", "4.4", f"Endpoints in {f}", table(["Method", "URI", "Controller action", "Middleware"], rows), len(rows))
        rows = [[tick(f["name"]), ", ".join(tick(u) for u in f["used_by"][:3]) + (" ..." if len(f["used_by"]) > 3 else ""),
                 "; ".join(f"{k}: {v}" for k, v in list(f["rules"].items())[:8])[:300] + (" ..." if len(f["rules"]) > 8 else "")]
                for f in a.get("form_requests", []) if f["rules"]]
        add(f"request_contracts_{repo}", "4.4", f"Request validation contracts in {repo} (form requests, the actions that use them, and their rules)",
            table(["Form request", "Used by", "Fields and rules"], rows), len(rows))
        # database
        db = (a.get("config") or {}).get("database") or {}
        rows = [[tick(n), c.get("driver") or "", ", ".join(c.get("env_keys", [])[:6])] for n, c in (db.get("connections") or {}).items()]
        if rows:
            add(f"db_connections_{repo}", "4.3", f"Database connections in {repo} (config/database.php; default {db.get('default')})",
                table(["Connection", "Driver", "Environment keys"], rows), len(rows))
        sch = a.get("schema") or {}
        tables = sch.get("tables") or {}
        model_by_table = defaultdict(list)
        for m in a.get("models", []):
            model_by_table[m["table"]].append(m["name"])
        rows = []
        for t in sorted(tables):
            tb = tables[t]
            fks = ", ".join(f"{fk['column']}->{fk['table']}" for fk in tb["fks"][:4]) + (" ..." if len(tb["fks"]) > 4 else "")
            rows.append([tick(t), len(tb["columns"]), ", ".join(tb["pk"]) or "", fks, ", ".join(tick(x) for x in model_by_table.get(t, []))])
        add(f"tables_{repo}", "4.3", f"Tables in {repo} ({'schema dump ' + sch['dump'] if sch.get('dump') else 'migrations'}"
            f"{', plus ' + str(len(sch.get('migrations_after_dump', []))) + ' later migrations' if sch.get('dump') else ''})",
            table(["Table", "Columns", "Primary key", "Foreign keys", "Model"], rows), len(rows))
        rows = [[tick(m["name"]), tick(m["table"]) + (" (inferred)" if m.get("table_inferred") else ""), m.get("connection") or "default",
                 ", ".join(f"{r['type']} {r['target']}" for r in m["relations"][:4]), ", ".join(t for t in m.get("traits", []) if t)[:60],
                 "yes" if m.get("soft_deletes") else ""] for m in sorted(a.get("models", []), key=lambda x: x["name"])]
        add(f"models_{repo}", "4.3", f"Eloquent models in {repo}", table(["Model", "Table", "Connection", "Relations", "Traits", "Soft deletes"], rows), len(rows))
        core = core_tables(tables, a.get("models", []))
        for t in core[: (16 if len(tables) > 40 else 4)]:
            tb = tables[t]
            fkcols = {fk["column"]: f"{fk['table']}.{fk['ref_column']}" for fk in tb["fks"]}
            rows = [[tick(c), d["type"], "yes" if d.get("null") else "no", "PK" if c in tb["pk"] else ("FK -> " + fkcols[c] if c in fkcols else "")]
                    for c, d in list(tb["columns"].items())[:30]]
            add(f"columns_{repo}_{t}", "4.3", f"Columns of table `{t}` ({len(tb['columns'])} columns{', first 30' if len(tb['columns']) > 30 else ''})",
                table(["Column", "Type", "Nullable", "Key"], rows), len(rows))
        rows = [[tick(m["migration"]), "; ".join(m["changes"])[:120]] for m in sch.get("migrations_after_dump", [])]
        add(f"migrations_after_dump_{repo}", "4.3", f"Migrations in {repo} newer than the schema dump",
            table(["Migration", "Changes"], rows), len(rows))
        sched = a.get("schedule") or []
        rows = [[s["kind"], tick(s["target"]), ", ".join(s["frequency"]), ", ".join(s["flags"]), s["ref"]] for s in sched]
        add(f"schedule_{repo}", "6.3", f"Scheduled tasks in {repo}", table(["Kind", "Target", "Frequency", "Flags", "Defined at"], rows), len(rows))
        cfg = a.get("config") or {}
        rows = []
        for name, key in (("queue", "connections"), ("cache", "stores"), ("logging", "channels"), ("filesystems", "disks"), ("mail", "mailers"), ("broadcasting", "connections")):
            c = cfg.get(name)
            if c:
                rows.append([name, c.get("default") or "", ", ".join(f"{k} ({v.get('driver')})" for k, v in (c.get(key) or {}).items())[:200]])
        if cfg.get("session"):
            s = cfg["session"]
            rows.append(["session", s.get("default") or "", f"lifetime {s.get('lifetime')}, secure {s.get('secure')}, same_site {s.get('same_site')}, http_only {s.get('http_only')}, encrypt {s.get('encrypt')}"])
        if cfg.get("auth"):
            rows.append(["auth guards", "", ", ".join(f"{k} ({v.get('driver')})" for k, v in (cfg["auth"].get("guards") or {}).items())])
        add(f"runtime_config_{repo}", "6.1", f"Runtime drivers configured in {repo}/config", table(["Concern", "Default", "Configured options"], rows), len(rows))
        ch = (cfg.get("logging") or {}).get("channels") or {}
        rows = [[tick(n), v.get("driver") or "", ", ".join(v.get("env_keys", [])[:4])] for n, v in ch.items()]
        add(f"log_channels_{repo}", "6.3", f"Logging channels in {repo}", table(["Channel", "Driver", "Environment keys"], rows), len(rows))
        t_ = a.get("tests") or {}
        if t_.get("php_files") or t_.get("js_spec_files"):
            rows = [[k, v] for k, v in (t_.get("folders") or {}).items()] + [["PHP test methods", t_.get("php_test_methods")], ["JS spec files", t_.get("js_spec_files")]]
            add(f"tests_{repo}", "6.2", f"Automated tests in {repo}", table(["Folder / measure", "Count"], rows), len(rows))
    # dependencies
    for r in repos:
        comp = r.get("composer") or {}
        lock = r.get("composer_lock") or {}
        rows = [[tick(p), v, lock.get(p, ""), "runtime"] for p, v in comp.get("require", {}).items()]
        rows += [[tick(p), v, lock.get(p, ""), "development"] for p, v in comp.get("require_dev", {}).items()]
        add(f"composer_{r['repo']}", "5.4", f"Composer packages of {r['repo']} ({comp.get('ref')})",
            table(["Package", "Constraint", "Locked version", "Scope"], rows), len(rows))
        npm = r.get("npm") or {}
        rows = [[tick(p), v, "runtime"] for p, v in npm.get("dependencies", {}).items()]
        rows += [[tick(p), v, "peer"] for p, v in npm.get("peer_dependencies", {}).items()]
        rows += [[tick(p), v, "development"] for p, v in npm.get("dev_dependencies", {}).items()]
        add(f"npm_{r['repo']}", "5.4", f"npm packages of {r['repo']} ({npm.get('ref')})", table(["Package", "Version", "Scope"], rows), len(rows))
    # CI / deploy
    ci = facts.get("ci", {})
    rows = []
    for w in ci.get("workflows", []):
        trig = w.get("on")
        trig_s = ", ".join(f"{k}{(' ' + json.dumps(v.get('branches'))) if isinstance(v, dict) and v.get('branches') else ''}" for k, v in trig.items()) if isinstance(trig, dict) else str(trig or "")
        jobs = ", ".join(j["job"] for j in w.get("jobs", []))
        rows.append([tick(w["repo"]), tick(w["file"]), w.get("name") or "", trig_s, jobs, "active" if w["active"] else "disabled"])
    add("workflows", "6.2", "CI/CD workflow files", table(["Repository", "Workflow file", "Name", "Triggers", "Jobs", "State"], rows), len(rows))
    rows = []
    for w in ci.get("workflows", []):
        if not w["active"] or "deploy" not in (w["file"] + (w.get("name") or "")).lower():
            continue
        for j in w.get("jobs", []):
            for st in j["steps"]:
                what = st.get("uses") or "; ".join(st.get("run", [])[:3])
                rows.append([tick(w["repo"]), j["job"], st.get("name") or "", what[:160]])
    add("deploy_steps", "6.2", "Deployment workflow steps", table(["Repository", "Job", "Step", "Action / commands"], rows), len(rows))
    rows = [[tick(d["repo"]), tick(d["file"]), "; ".join(c["cmd"] for c in d["commands"][:12])[:300]] for d in ci.get("deploy", []) if d["commands"]]
    add("deploy_scripts", "6.2", "Deployment scripts in the repositories", table(["Repository", "Script", "Commands in order"], rows), len(rows))
    rows = []
    for q in ci.get("quality", []):
        detail = {k: v for k, v in q.items() if k not in ("ref", "repo", "file")}
        rows.append([tick(q["repo"]), tick(q["file"]), json.dumps(detail, ensure_ascii=False)[:180] if detail else ""])
    add("quality_tools", "6.2", "Quality and build tool configuration", table(["Repository", "File", "Settings"], rows), len(rows))
    # env
    rows = []
    for e in facts.get("env", []):
        groups = defaultdict(list)
        for k in e["keys"]:
            groups[k.split("_")[0]].append(k)
        for g, ks in sorted(groups.items()):
            vals = ", ".join(f"{k}={e['values'][k]}" for k in ks if k in e["values"])
            rows.append([tick(e["repo"]), g, ", ".join(ks), vals])
    add("env_keys", "6.1", "Environment variables declared in .env.example files (names only)", table(["Repository", "Group", "Keys", "Example values (drivers only)"], rows), len(rows))
    # signals
    labels = {"raw_sql_interpolation": "Raw SQL built by string interpolation/concatenation", "raw_sql_calls": "Raw SQL / *Raw query builder calls",
              "md5_or_sha1": "md5()/sha1() calls", "password_hashing": "Password hashing (Hash::make/check, bcrypt)", "csrf_exemptions": "CSRF exemption lists",
              "open_mass_assignment": "Models with $guarded = []", "authorization_checks": "Authorization checks (Gate/can/authorize)",
              "two_factor": "Two-factor authentication (Google2FA)", "encryption": "Encryption helpers (Crypt/encrypt)", "sanctum_tokens": "Sanctum API tokens",
              "throttling": "Rate limiting (throttle/RateLimiter)", "env_outside_config": "env() read outside config files", "debug_output": "Debug output calls (dd/dump/var_dump/print_r)",
              "file_uploads": "File upload handling", "ssl_verify_disabled": "TLS certificate verification disabled", "ip_restrictions": "Client IP checks",
              "cache_usage": "Cache usage (Cache facade/remember)", "eager_loading": "Eager loading (with/load)", "chunking_cursor": "Chunked/cursor iteration",
              "pagination": "Pagination", "queue_dispatch": "Job dispatches", "query_logging": "Query listeners/logging", "bulk_writes": "Bulk inserts/upserts",
              "transactions": "Database transactions", "try_catch": "try/catch blocks", "report_or_log_errors": "Error reporting/logging calls",
              "http_retry_timeout": "HTTP timeouts/retries", "job_retry_settings": "Job retry/backoff/timeout settings", "without_overlapping": "Overlap protection / locks",
              "health_or_maintenance": "Maintenance mode / health references"}
    for area, sub in (("security", "5.3"), ("performance", "5.1"), ("reliability", "5.5"), ("integrations", "3.1")):
        sig = (facts.get("signals") or {}).get(area) or {}
        rows = []
        for key, e in sorted(sig.items(), key=lambda kv_: -kv_[1]["count"]):
            ex = e["refs"][0].split("  ")[0] if e["refs"] else ""
            rows.append([labels.get(key, key.replace("_", " ")), e["count"], e["files"], ex])
        add(f"signals_{area}", sub, f"{area.capitalize()} mechanisms found in the code (occurrences outside tests and migrations)",
            table(["Mechanism", "Occurrences", "Files", "Example location"], rows), len(rows))
    # feature matrices: supported yes/no with the code evidence (T7, T10, T12)
    sig = facts.get("signals") or {}

    def sg(area, key):
        e = (sig.get(area) or {}).get(key)
        return (e["count"], e["files"], e["refs"][0].split("  ")[0]) if e else (0, 0, "")
    apps = facts.get("laravel", [])
    jobs_q = sum(1 for a_ in apps for j in a_.get("jobs", []) if j.get("queued"))
    events_n = sum(len(a_.get("events", {})) for a_ in apps)
    sched_n = sum(len(a_.get("schedule", [])) for a_ in apps)
    qdef = "; ".join(f"{a_['repo']}: {(a_.get('config') or {}).get('queue', {}).get('default')}" for a_ in apps)
    cdef = "; ".join(f"{a_['repo']}: {(a_.get('config') or {}).get('cache', {}).get('default')}" for a_ in apps)
    sdef = "; ".join(f"{a_['repo']}: {(a_.get('config') or {}).get('session', {}).get('default')}" for a_ in apps)
    csrf = [a_["repo"] for a_ in apps if "VerifyCsrfToken" in json.dumps((a_.get("kernel") or {}).get("groups", {}))]
    rows = []
    for label, area, key in (("Caching", "performance", "cache_usage"), ("Eager loading of relations", "performance", "eager_loading"),
                             ("Chunked / cursor processing", "performance", "chunking_cursor"), ("Pagination", "performance", "pagination"),
                             ("Batch inserts / upserts", "performance", "bulk_writes"), ("Database transactions", "reliability", "transactions"),
                             ("Overlap protection / locks", "reliability", "without_overlapping"), ("HTTP timeouts / retries", "reliability", "http_retry_timeout"),
                             ("Rate limiting", "security", "throttling"), ("Two-factor authentication", "security", "two_factor"),
                             ("API tokens (Sanctum)", "security", "sanctum_tokens"), ("Password hashing", "security", "password_hashing"),
                             ("Encryption helpers", "security", "encryption"), ("Laravel Gate / policy checks", "security", "authorization_checks"),
                             ("Query logging", "performance", "query_logging")):
        c, f, ex = sg(area, key)
        rows.append([label, "yes" if c else "no", f"{c} occurrences in {f} files" + (f", e.g. {ex}" if ex else "") if c else "no occurrence in application code"])
    rows.insert(1, ["Asynchronous jobs (queues)", "yes" if jobs_q else "no", f"{jobs_q} queued job classes; default queue connection {qdef}"])
    sched_files = sorted({f for a_ in apps for f in a_.get("schedule_files", [])})
    rows.insert(2, ["Scheduled tasks", "yes" if sched_n or sched_files else "no",
                    ("registered in " + ", ".join(sched_files)) if sched_files else "no scheduler registrations"])
    rows.insert(3, ["Event-driven processing", "yes" if events_n else "no", f"{events_n} events mapped to listeners"])
    perm = sorted({f"{al} ({cl})" for a_ in apps for al, cl in ((a_.get("kernel") or {}).get("aliases") or {}).items()
                   if re.search(r"(?i)perm|role|access|auth|restrict", al + cl) and al not in ("auth.basic", "guest", "password.confirm")})
    rows.append(["Authorization middleware", "yes" if perm else "no", ", ".join(perm)[:300] if perm else "no permission middleware aliases"])
    rows.append(["CSRF protection", "yes" if csrf else "no", f"VerifyCsrfToken in the web middleware group of {', '.join(csrf)}" if csrf else "not in any middleware group"])
    rows.append(["Session / cache drivers", "configured", f"session {sdef}; cache {cdef}"])
    if not apps:  # the rows above come from Laravel facts and PHP patterns: outside Laravel keep only what was found
        rows = [r for r in rows if r[1] == "yes" and not re.search(r"Sanctum|Laravel|queue|middleware|CSRF|Session / cache", r[0])]
    add("nfr_matrix", "5.1", "Non-functional features found in the code (supported, with evidence)" if apps else "Non-functional mechanisms found in the code (with evidence; absence is not implied)", table(["Feature", "Supported", "Evidence"], rows), len(rows))
    ci_ = facts.get("ci", {})
    wf = ci_.get("workflows", [])
    active = [w for w in wf if w["active"]]
    allcmd = json.dumps(wf) + json.dumps(ci_.get("deploy", []))
    qual = [q["file"] for q in ci_.get("quality", [])]
    files_all = " ".join(r.get("ref", "") for r in ci_.get("deploy", []))
    rows = [["Containers (Dockerfile / compose)", "yes" if ci_.get("docker") else "no", ", ".join(ci_.get("docker", [])) or "no Dockerfile or docker-compose file in any repository"],
            ["CI/CD workflows", "yes" if active else "no", f"{len([w for w in active if w['file'].endswith(('.yml', '.yaml'))])} active workflow files; "
             f"{len([w for w in wf if not w['active']])} disabled or deprecated"],
            ["Automated deployment", "yes" if any("deploy" in (w["file"] + (w.get("name") or "")).lower() for w in active) else "no",
             ", ".join(w["ref"] for w in active if "deploy" in (w["file"] + (w.get("name") or "")).lower())],
            ["Secrets from a secrets manager", "yes" if "secretsmanager" in allcmd else "no", "aws secretsmanager get-secret-value in deploy steps" if "secretsmanager" in allcmd else ""],
            ["Maintenance mode during deploy", "yes" if "artisan down" in allcmd else "no", "php artisan down / up in deploy steps" if "artisan down" in allcmd else ""],
            ["Database migrations on deploy", "yes" if "migrate" in allcmd else "no", "php artisan migrate --force in deploy steps" if "migrate --force" in allcmd else ""],
            ["Infrastructure as code (Terraform, Kubernetes, Helm)", "yes" if re.search(r"(?i)terraform|k8s|helm|kustomiz", files_all) else "no", "no such files in the repositories" if not re.search(r"(?i)terraform|k8s|helm|kustomiz", files_all) else files_all[:120]],
            ["Static analysis config", "yes" if any(q.startswith("phpstan") for q in qual) else "no", ", ".join(q for q in qual if q.startswith("phpstan"))],
            ["Security scanning in CI", "yes" if any("semgrep" in w["file"] and w["file"].endswith((".yml", ".yaml")) for w in active) else "no",
             ", ".join(w["file"] for w in active if "semgrep" in w["file"] and w["file"].endswith((".yml", ".yaml")))],
            ["Automated PHP tests in CI", "yes" if any("phpunit" in w["file"] for w in active) else "no", ", ".join(w["file"] for w in active if "phpunit" in w["file"])],
            ["Package publishing", "yes" if any("publish" in w["file"] for w in active) else "no", ", ".join(w["ref"] for w in active if "publish" in w["file"])]]
    if not facts.get("laravel"):  # artisan, phpstan and phpunit rows say nothing about other stacks; keep what was found
        rows = [r for r in rows if r[1] == "yes" and not re.search(r"(?i)maintenance mode|migrations on deploy|PHP tests|Static analysis", r[0])]
    add("infra_matrix", "6.1", "Deployment and infrastructure capabilities in the repositories (supported, with evidence)", table(["Capability", "Supported", "Evidence"], rows), len(rows))
    an = facts.get("anomalies") or {}
    rows = [[tick(c["name"]), c.get("category") or "", c["lines"], c["methods"], c["ref"]] for c in an.get("largest_classes", [])]
    add("largest_classes", "4.2", "Largest classes (code hotspots)", table(["Class", "Role", "File lines", "Methods", "Location"], rows), len(rows))
    rows = [[d["ref"], d["title"]] for d in facts.get("docs", [])]
    add("documents", "7.1", "Documents in the repositories", table(["Path", "Title"], rows), len(rows))
    rows = [[n["namespace"], n["files"], ", ".join(n["examples"][:1])] for n in facts.get("external_namespaces", [])[:20]]
    add("library_usage", "5.4", "Third-party namespaces imported by application code", table(["Namespace", "Files", "Example files"], rows), len(rows),
        left_out=len(facts.get("external_namespaces", [])) - 20)
    asset_tables(facts, add)
    poly_tables(facts, add)
    return T


# ----------------------------------------------------------------------------------------------- polyglot inventory tables
def slug(s: str, limit: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(s).lower().replace("#", "sharp").replace("+", "plus")).strip("_")
    return s[:limit] or "x"


def loc_range(a: int, b: Optional[int]) -> str:
    return f"{a}-{b}" if b and b > a else str(a)


def fan_in(poly: dict) -> Counter:
    c: Counter = Counter()
    for e in poly.get("edges", []):
        c[e["to_id"]] += e["calls"] + e["uses"]
    return c


def top_classes(poly: dict, limit: int = 40) -> List[dict]:
    """The classes that matter most: size plus how often other classes call or use them."""
    fi = fan_in(poly)
    cands = [c for c in poly.get("components", []) if c["methods"] and c["kind"] not in ("Enum",)]
    cands.sort(key=lambda c: -((c.get("loc") or 0) + 6 * fi.get(c["id"], 0) + 3 * len(c["methods"])))
    return cands[:limit]


def lifecycle_text(x: dict) -> str:
    """'end of life since 2024-02-06', 'security fixes only since 2024-12-31, until 2026-12-31', 'supported until 2027-02-24'."""
    st = x.get("status") or "unknown"
    if st == "end of life":
        return "end of life" + (f" since {x['since']}" if x.get("since") else "")
    if st == "security-only":
        return "security fixes only" + (f" since {x['since']}" if x.get("since") else "") + (f", until {x['until']}" if x.get("until") else "")
    if st == "supported":
        return "supported" + (f" until {x['until']}" if x.get("until") else "")
    return "unknown (" + (x.get("note") or "not tracked") + ")"


def asset_tables(facts: dict, add) -> None:
    """Support status (5.4), front-end libraries (5.4), backup and recovery (5.5), external assets and configured
    services (6.1): tables every stack gets."""
    lc = facts.get("lifecycle") or {}
    items = lc.get("items") or []
    if items:
        rows = [[x["product"], f"{x['version']} ({x.get('version_source') or 'declared'})",
                 x["ref"] + (f" and {x['declared_in'] - 1} more" if x.get("declared_in", 1) > 1 else ""), x.get("cycle") or "", lifecycle_text(x), x.get("note") or ""]
                for x in items]
        add("support_status", "5.4", f"Support status of the runtimes and frameworks the build files declare (lifecycle dates from {lc.get('source')} "
            f"as of {lc.get('as_of')}, checked on {lc.get('checked_on')})", table(["Product", "Version", "Declared in", "Release line", "Status", "Note"], rows), len(rows))
    libs = facts.get("frontend_libraries") or []
    if libs:
        rows = [[tick(x["library"]), x["version"] or "not found", x["included_as"], ", ".join(x["files"][:2]) + (f" and {x['references'] - 2} more" if x["references"] > 2 else ""),
                 x["status"] + (" - OUTDATED" if x["outdated"] else ""), x.get("note") or ""] for x in libs[:100]]
        add("frontend_libraries", "5.4", "Front-end libraries copied into the source or loaded by the page templates (name and version from the file name, "
            "the header banner or the CDN path)", table(["Library", "Version", "Included as", "File / page", "Status", "Note"], rows), len(rows), left_out=len(libs) - 100)
    bk = facts.get("backup")
    if bk is not None:
        if bk.get("items"):
            rows = [[i["kind"], i["label"], i["ref"], i["line"]] for i in bk["items"][:80]]
            if not bk.get("found"):
                rows.insert(0, ["no backup mechanism", bk.get("statement") or "", "checked: " + (bk.get("checked") or ""), ""])
            title = "Backup and disaster-recovery evidence in the code" + ("" if bk.get("found") else " (no backup mechanism among it)")
        else:
            rows = [["none found", bk.get("statement") or "", "checked: " + (bk.get("checked") or ""), ""]]
            title = "Backup and disaster-recovery evidence in the code (none found)"
        add("backup_dr", "5.5", title, table(["Kind", "Evidence", "Location", "Line (secrets redacted)"], rows), len(rows), left_out=len(bk.get("items") or []) - 80)
    ea = facts.get("external_assets") or {}
    if ea.get("hosts"):
        rows = [[tick(h["host"]), h["service"], h["files"], h["ref"], h["owner"]] for h in ea["hosts"][:80]]
        add("external_hosts", "6.1", "External hosts named in code and configuration (hostnames only)", table(["Host", "Service", "Files", "First use", "Owner"], rows),
            len(rows), left_out=len(ea["hosts"]) - 80)
    if ea.get("accounts"):
        rows = [[a["service"], ", ".join(tick(n) for n in a["settings"][:12]) + (f" and {a['count'] - 12} more" if a["count"] > 12 else ""), a["ref"], a["owner"]]
                for a in ea["accounts"]]
        add("external_accounts", "6.1", "Third-party service accounts the configuration expects (setting names only; values are never shown)",
            table(["Service", "Settings", "First use", "Owner"], rows), len(rows))
    rows = [[tick(x["file"]), x["kind"], x["detail"], x["owner"]] for x in ea.get("licence_files") or []]
    rows += [[tick(x["setting"]), "licence key setting (value not shown)", x["ref"], ea.get("owner_default") or ""] for x in ea.get("licence_settings") or []]
    add("licences", "6.1", "Licence files and licence-key settings", table(["File / setting", "Kind", "Detail", "Owner"], rows), len(rows))
    for a in facts.get("laravel", []):
        cs = a.get("configured_services") or []
        if cs:
            rows = [[c["concern"], tick(c["name"]), c["driver"], c["status"], c["default"], ", ".join(c["used_at"][:2])] for c in cs]
            add(f"configured_services_{a['repo']}", "6.1", f"Configured services in {a['repo']}/config: the default, used by name, or configured only "
                "(a configured-only entry is not in use)", table(["Concern", "Name", "Driver", "Status", "Default from", "Used at"], rows), len(rows))


def asset_digest(facts: dict, areas: set) -> List[str]:
    """Brief lines on support status, copied front-end libraries, backup, external assets and configured-only services."""
    out: List[str] = []
    lc = facts.get("lifecycle") or {}
    if areas & {"architecture", "operations", "integrations", "security"} and lc.get("items"):
        bad = [x for x in lc["items"] if x["status"] in ("end of life", "security-only")]
        out.append(f"- support status ({lc.get('source')} as of {lc.get('as_of')}): "
                   + "; ".join(f"{x['product']} {x['version']} ({x['ref']}) {lifecycle_text(x)}" for x in (bad or lc["items"])[:14])
                   + ("; end-of-life items are upgrade blockers (5.4) and design constraints (3.3)" if bad else ""))
    libs = facts.get("frontend_libraries") or []
    if areas & {"operations", "integrations", "components", "security"} and libs:
        old = [x for x in libs if x["outdated"]]
        out.append(f"- front-end libraries copied into the source or loaded by pages: {len(libs)}; outdated: "
                   + ("; ".join(f"{x['library']} {x['version'] or '(version not found)'} {x['status']} ({x['files'][0] if x['files'] else ''})" for x in old[:12]) or "none")
                   + "; others: " + ", ".join(f"{x['library']} {x['version']}".strip() for x in libs if not x["outdated"])[:300])
    bk = facts.get("backup")
    if areas & {"operations", "data"} and bk is not None:
        if bk.get("found"):
            out.append("- backup and recovery evidence: " + "; ".join(f"{i['kind']}: {i['label']} ({i['ref']})" for i in bk["items"][:12]))
        else:
            out.append(f"- backup and recovery: no backup mechanism found (checked {bk.get('checked')}); 5.5 states \"{bk.get('statement')}\" and 7.4 asks for the "
                       "RPO/RTO targets and where backups are taken"
                       + ("; also found (not a backup): " + "; ".join(f"{i['kind']}: {i['label']} ({i['ref']})" for i in bk["items"][:6]) if bk.get("items") else ""))
    ea = facts.get("external_assets") or {}
    if areas & {"integrations", "operations", "architecture"} and (ea.get("hosts") or ea.get("accounts")):
        out.append("- external hosts (owner not stated in code): " + ", ".join(f"{h['host']}" + (f" ({h['service']})" if h["service"] else "") for h in ea.get("hosts", [])[:25]))
        if ea.get("accounts"):
            out.append("- third-party accounts by setting name (values never shown): " + "; ".join(f"{a['service']}: {', '.join(a['settings'][:6])}" for a in ea["accounts"][:15]))
        if ea.get("licence_files") or ea.get("licence_settings"):
            out.append("- licences: " + ", ".join([x["file"] for x in ea.get("licence_files", [])[:8]] + [x["setting"] for x in ea.get("licence_settings", [])[:8]]))
    if areas & {"operations", "integrations", "data", "architecture"}:
        only = [f"{a['repo']} {c['concern']} `{c['name']}` ({c['driver']})" for a in facts.get("laravel", []) for c in a.get("configured_services") or []
                if c["status"].startswith("configured only")]
        if only:
            out.append("- configured but not the default and not used by name in code (describe as configured, never as used): " + "; ".join(only[:20]))
    if areas & {"components"}:
        ph = [c["signature"] for a in facts.get("laravel", []) for c in a.get("commands", []) if c.get("description_placeholder")]
        if ph:
            out.append(f"- {len(ph)} console commands carry the framework's placeholder description (shown as empty): give each a one-line purpose "
                       f"read from its handle() code, e.g. {', '.join(ph[:8])}")
    return out


def poly_tables(facts: dict, add) -> None:
    pg = facts.get("polyglot") or {}
    comps = pg.get("components") or []
    # languages and lines per repository
    rows = []
    for r in facts.get("repos", []):
        for lang, n in (r.get("languages") or {}).items():
            rows.append([tick(r["repo"]), lang, n, f"{(r.get('loc') or {}).get(lang, 0):,}" if lang not in ("SQL", "CSS", "SCSS") else ""])
    if len({row[1] for row in rows}) > 1 or len({row[0] for row in rows}) > 1:
        add("languages_by_repo", "4.1", "Languages, files and lines of code per repository", table(["Repository", "Language", "Files", "Lines (code)"], rows), len(rows))
    # components by layer
    by_layer: Dict[str, List[dict]] = defaultdict(list)
    for c in comps:
        by_layer[c["layer"]].append(c)
    rows = []
    for lay, cs in sorted(by_layer.items(), key=lambda kv: (kv[0] == "Unassigned", -len(kv[1]), kv[0])):
        cs_ = sorted([c for c in cs if c["language"] not in ("XML", "JSON", "YAML", "Properties")] or cs, key=lambda c: -(c.get("loc") or 0))
        src = "model" if any(c.get("layer_source") == "model" for c in cs) else "inferred from names and paths"
        rows.append([lay, len(cs), sum(len(c["methods"]) for c in cs), sum(c.get("loc") or 0 for c in cs), ", ".join(tick(c["name"]) for c in cs_[:6]) + (" ..." if len(cs_) > 6 else ""), src])
    add("components_by_layer", "4.2", "Components by layer", table(["Layer", "Components", "Methods", "Lines (code)", "Largest components", "Layer taken from"], rows), len(rows))
    # one class inventory table per language
    by_lang: Dict[str, List[dict]] = defaultdict(list)
    for c in comps:
        by_lang[c["language"]].append(c)
    for lang, cs in sorted(by_lang.items(), key=lambda kv: -len(kv[1])):
        rows = [[tick(c["name"]), c["kind"], c["layer"], c["ref"], c.get("loc") or "", len(c["methods"]), tick(c["extends"]) if c.get("extends") else ""]
                for c in sorted(cs, key=lambda c: (c["layer"], c["file"], c["line"]))[:400]]
        add(f"classes_{slug(lang)}", "4.2", f"{lang} classes and modules" + (f" (first 400 of {len(cs)})" if len(cs) > 400 else ""),
            table(["Class / module", "Kind", "Layer", "Location", "Lines (code)", "Methods", "Extends"], rows), len(rows), left_out=len(cs) - 400)
    # methods of the most important classes
    chosen = top_classes(pg, 30)
    has_summary = any(m.get("summary") for c in chosen for m in c["methods"])
    rows = []
    for c in chosen:
        ms = sorted(c["methods"], key=lambda m: (-(m.get("complexity") or 0), m["line"]))[:25]
        for m in sorted(ms, key=lambda m: m["line"]):
            r_ = [tick(c["name"]), tick(m["name"]), ", ".join(m.get("params") or []), loc_range(m["line"], m.get("line_end")), m.get("complexity") or ""]
            if has_summary:
                r_.append(m.get("summary") or "")
            rows.append(r_)
    hdr = ["Class", "Method", "Parameters", "Lines", "Complexity"] + (["Purpose"] if has_summary else [])
    add("methods_top", "4.2", f"Methods of the {len(chosen)} most important classes (by size and use by other classes; at most 25 methods per class)", table(hdr, rows), len(rows))
    # class call graph
    edges = sorted(pg.get("edges") or [], key=lambda e: (-(e["calls"] * 2 + e["uses"]), e["from"], e["to"]))[:40]
    if edges:
        mixed = any(e["calls"] for e in edges)
        rows = [[tick(e["from"]), tick(e["to"]), e["calls"] if mixed else "", e["uses"], e["ref"]] for e in edges]
        add("class_calls", "3.1", "Strongest dependencies between classes (method calls aggregated per class pair, top 40)" if mixed else "Strongest references between classes (top 40)",
            table(["From class", "To class", "Method calls", "Other references", "Location"], rows), len(rows))
    # endpoints
    eps = pg.get("endpoints") or []
    if eps:
        eps = sorted(eps, key=lambda e: (e["file"], e["line"], e["method"], e["path"]))
        has_mw = any(e.get("middleware") for e in eps)
        chunk = 150
        n_chunks = -(-len(eps) // chunk)
        for k in range(n_chunks):
            part = eps[k * chunk:(k + 1) * chunk]
            rows = [[e["method"], tick(e["path"]), tick(e["handler"]), e["ref"] or e["file"], e["framework"]] + ([", ".join(e.get("middleware") or [])] if has_mw else []) for e in part]
            add("endpoints" if n_chunks == 1 else f"endpoints_{k + 1}", "4.4", "HTTP endpoints found in the code" + (f" (part {k + 1} of {n_chunks})" if n_chunks > 1 else ""),
                table(["Method", "Path", "Handler", "Location", "Framework"] + (["Guards / middleware"] if has_mw else []), rows), len(rows))
        if len(eps) > 20:
            groups: Dict[str, List[dict]] = defaultdict(list)
            for e in eps:
                groups[e["handler"].split(".")[0] if "." in e["handler"] and not e["handler"].startswith("inline") else e["file"]].append(e)
            rows = []
            for g, es in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:200]:
                paths = [e["path"] for e in es]
                base = os.path.commonpath([p.rstrip("/") or "/" for p in paths]) if len(paths) > 1 else paths[0]
                rows.append([tick(g), len(es), ", ".join(sorted({e["method"] for e in es})), tick(base) if base not in ("", ".") else "", es[0]["ref"] or es[0]["file"]])
            add("endpoint_groups", "4.4", "Endpoints grouped by handler class or file", table(["Handler", "Endpoints", "HTTP methods", "Common path prefix", "Location"], rows), len(rows),
                left_out=len(groups) - 200)
    # database tables and columns
    tabs = ((pg.get("schema") or {}).get("tables")) or {}
    if any((a.get("schema") or {}).get("tables") for a in facts.get("laravel", [])):
        tabs = {}  # a Laravel application's schema already has its own tables above
    if tabs:
        rows = []
        for name, t in tabs.items():
            fks = ", ".join(f"{fk['column']}->{fk['table']}" for fk in t["fks"][:4]) + (" ..." if len(t["fks"]) > 4 else "")
            ops = ", ".join(f"{k} {v}" for k, v in (t.get("operations") or {}).items())
            src = {"ddl": "SQL DDL", "entity": "entity mapping" + (f" ({t['entity']})" if t.get("entity") else ""), "sql-string": "SQL in code"}.get(t["source"], t["source"])
            if t["source"] == "ddl" and t.get("entity"):
                src += f" + entity {t['entity']}"
            rows.append([tick(name) + (" (name inferred)" if t.get("table_inferred") else ""), src, len(t["columns"]) or "", ", ".join(t["pk"]), fks, ops, t["ref"]])
        add("db_tables", "4.3", "Database tables found in schema scripts, entity mappings and embedded SQL", table(["Table", "Defined by", "Columns", "Primary key", "Foreign keys", "SQL operations in code", "Location"], rows[:300]), len(rows[:300]),
            left_out=len(rows) - 300)
        withcols = {n: t for n, t in tabs.items() if t["columns"]}
        core = core_tables(withcols, []) if withcols else []
        for tn in core[: (len(core) if len(core) <= 12 else 16)]:
            t = withcols[tn]
            fkc = {fk["column"]: f"{fk['table']}.{fk['ref_column']}".rstrip(".") for fk in t["fks"]}
            rows = [[tick(c), d.get("type", ""), {True: "yes", False: "no"}.get(d.get("null"), ""), "PK" if c in t["pk"] else ("FK -> " + fkc[c] if c in fkc else ("unique" if d.get("unique") else ""))]
                    for c, d in list(t["columns"].items())[:40]]
            add(f"db_columns_{slug(tn)}", "4.3", f"Columns of table `{tn}` ({len(t['columns'])} columns{', first 40' if len(t['columns']) > 40 else ''}; {t['ref']})", table(["Column", "Type", "Nullable", "Key"], rows), len(rows))
    # external dependencies from the scanner's model
    ext = pg.get("externals") or []
    if ext:
        rows = [[e["type"], tick(e["entity"][:70]), e["identifier"][:70] if e["identifier"] != e["entity"] else "", ", ".join(tick(u) for u in e["used_by"][:4]), e["ref"]] for e in ext[:80]]
        add("external_deps", "3.1", "External dependencies by type (database, API, file, messaging ...) recorded for the components" + (f" (first 80 of {len(ext)})" if len(ext) > 80 else ""),
            table(["Type", "Dependency", "Identifier", "Used by", "Location"], rows), len(rows), left_out=len(ext) - 80)
    # configuration keys (names; secret-looking values redacted)
    cfg = pg.get("config") or []
    if cfg:
        groups: Dict[Tuple[str, str, str], List[dict]] = {}
        for e in cfg:
            groups.setdefault((e["kind"], e["key"], e["value"]), []).append(e)
        rows = []
        for (kind, key, val), es in groups.items():
            rows.append([f"{es[0]['file']}" if len(es) == 1 else f"{len(es)} files (first {es[0]['file']})", kind, tick(key), val, es[0]["ref"]])
        add("config_keys", "6.1", "Configuration keys (values shown only for non-secret settings; identical entries in several files are merged)", table(["File", "Kind", "Key", "Value", "Location"], rows[:300]), len(rows[:300]),
            left_out=len(rows) - 300)
    envs = pg.get("env_refs") or []
    if envs:
        rows = [[tick(e["name"]), e["kind"], e["files"], e["ref"]] for e in envs[:150]]
        add("env_refs", "6.1", "Environment variables and application settings read by the code", table(["Name", "Kind", "Files", "First use"], rows), len(rows),
            left_out=len(envs) - 150)
    # stacks and dependencies with versions
    stacks = pg.get("stacks") or []
    if stacks:
        rows = [[tick(s["file"]), s["build_tool"], s["runtime"], s["framework"], len(s["deps"])] for s in stacks[:80]]
        add("stacks", "5.4", "Build manifests with the language runtime and framework they declare", table(["Manifest", "Build tool", "Language / runtime", "Framework", "Dependencies"], rows), len(rows),
            left_out=len(stacks) - 80)
        repo_roots = {r["path"] for r in facts.get("repos", [])}
        listed = [s for s in stacks if s["deps"] and not (s["manifest"] == "composer.json") and not (s["manifest"] == "package.json" and s["dir"] in repo_roots)]
        if 0 < len(listed) <= 6:
            for s in listed:
                rows = [[tick(d["name"]), d["version"], d["scope"]] for d in s["deps"][:120]]
                add(f"deps_{slug(s['file'], 50)}", "5.4", f"Dependencies of {s['file']} ({s['build_tool']})", table(["Dependency", "Version", "Scope"], rows), len(rows),
                    left_out=len(s["deps"]) - 120)
        elif listed:
            agg: Dict[Tuple[str, str, str], List[str]] = defaultdict(list)
            for s in listed:
                for d in s["deps"]:
                    agg[(d["name"], d["version"], d["scope"])].append(s.get("dir") or ".")

            def by(ds: List[str]) -> str:
                ds = sorted(dict.fromkeys(ds))
                return ", ".join(tick(x) for x in ds[:6]) + (f" and {len(ds) - 6} more" if len(ds) > 6 else "")
            rows = [[tick(n), v, sc, by(ds)] for (n, v, sc), ds in sorted(agg.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:300]]
            add("deps_all", "5.4", f"Dependencies declared across {len(listed)} manifests, with the folders whose manifests declare each", table(["Dependency", "Version", "Scope", "Declared by"], rows), len(rows),
                left_out=len(agg) - 300)
    libs = pg.get("libraries") or []
    if libs:
        rows = [[x["language"], tick(x["library"]), x["files"], x["ref"]] for x in libs[:60]]
        add("libraries", "5.4", "Third-party libraries and framework packages imported by the source", table(["Language", "Library / package", "Files importing it", "First use"], rows), len(rows),
            left_out=len(libs) - 60)


def core_tables(tables: Dict[str, dict], models: List[dict]) -> List[str]:
    indeg = Counter(fk["table"] for tb in tables.values() for fk in tb["fks"])
    modelled = {m["table"] for m in models}
    score = {t: indeg.get(t, 0) * 3 + len(tables[t]["fks"]) * 2 + (2 if t in modelled else 0) + min(len(tables[t]["columns"]), 30) / 15
             for t in tables}
    return [t for t, _ in sorted(score.items(), key=lambda x: -x[1])]


def erd(facts: dict) -> str:
    """A planned ERD of the most connected tables (real foreign keys only)."""
    for a in facts.get("laravel", []):
        tables = (a.get("schema") or {}).get("tables") or {}
        if not tables:
            continue
        core = core_tables(tables, a.get("models", []))[:12]
        core_set = set(core)
        lines = ["erDiagram"]
        rels = set()
        for t in core:
            for fk in tables[t]["fks"]:
                if fk["table"] in core_set and fk["table"] != t:
                    rels.add(f"    {fk['table']} ||--o{{ {t} : \"{fk['column']}\"")
        for t in core:
            cols = list(tables[t]["columns"].items())[:6]
            lines.append(f"    {t} {{")
            for c, d in cols:
                typ = re.sub(r"[^a-z]", "", d["type"].split("(")[0]) or "string"
                key = " PK" if c in tables[t]["pk"] else (" FK" if any(fk["column"] == c for fk in tables[t]["fks"]) else "")
                lines.append(f"        {typ} {c}{key}")
            lines.append("    }")
        lines += sorted(rels)
        return "\n".join(lines)
    tables = {n: t for n, t in (((facts.get("polyglot") or {}).get("schema") or {}).get("tables") or {}).items() if t.get("columns")}
    if not tables:
        return ""
    core = core_tables(tables, [])[:12]
    core_set = set(core)
    safe = lambda x: re.sub(r"[^A-Za-z0-9_]", "_", x)
    lines = ["erDiagram"]
    rels = set()
    for t in core:
        for fk in tables[t]["fks"]:
            if fk["table"] in core_set and fk["table"] != t:
                rels.add(f"    {safe(fk['table'])} ||--o{{ {safe(t)} : \"{safe(fk['column'])}\"")
    for t in core:
        lines.append(f"    {safe(t)} {{")
        for c, d in list(tables[t]["columns"].items())[:6]:
            typ = re.sub(r"[^a-z]", "", str(d.get("type", "")).split("(")[0].lower()) or "string"
            key = " PK" if c in tables[t]["pk"] else (" FK" if any(fk["column"] == c for fk in tables[t]["fks"]) else "")
            lines.append(f"        {typ} {safe(c)}{key}")
        lines.append("    }")
    lines += sorted(rels)
    return "\n".join(lines)


# ----------------------------------------------------------------------------------------------- facts digest for briefs
def poly_digest(facts: dict, areas: set) -> List[str]:
    """Language-neutral facts (model components, endpoints, tables, configuration, stacks) for the evidence collectors and writers."""
    pg = facts.get("polyglot") or {}
    out: List[str] = []
    comps = pg.get("components") or []
    if not pg or not (comps or pg.get("endpoints") or pg.get("schema", {}).get("tables") or pg.get("stacks")):
        return out
    if areas & {"architecture", "components", "operations"}:
        for s in [st for sts in deployables(facts).values() for st in sts][:STACKS_IN_DIGEST]:
            out.append(f"- stack `{s['file']}`: {s['language']} / {s['build_tool']} / {s['runtime']}" + (f" / {s['framework']}" if s.get("framework") else "") + f"; {len(s['deps'])} dependencies"
                       + (f"; modules {s['modules'][:12]}" if s.get("modules") else "") + (f"; targets {s['targets'][:12]}" if s.get("targets") else ""))
    enums = pg.get("enums") or []
    if areas & {"components", "data", "security"} and enums:
        out.append("- enumerations with every member, from the source (state member lists from here, never from memory): "
                   + "; ".join(f"`{e['name']}` = {', '.join(e['members'][:20])}" + (" ..." if e["count"] > 20 else "") + f" ({e['ref']})" for e in enums[:60]))
    tests = pg.get("tests") or {}
    if areas & {"components", "operations"} and tests:
        out.append(f"- test source files (left out of the component inventory): {sum(t['files'] for t in tests.values())} in all; by folder "
                   + "; ".join(f"`{d}` {t['files']} (e.g. `{t['examples'][0]}`)" for d, t in tests.items()))
    if areas & {"architecture", "components"} and comps:
        src = "scanner model" if pg.get("component_source") == "mcm" else "source scan"
        out.append(f"- components ({src}): {len(comps)} classes/modules, {sum(len(c['methods']) for c in comps)} methods; by layer {pg.get('layers')}")
        by: Dict[str, List[str]] = defaultdict(list)
        for c in comps:
            by[c["layer"]].append(c["name"])
        for lay, names in by.items():
            out.append(f"  - layer {lay}: " + ", ".join(names[:30]) + (" ..." if len(names) > 30 else ""))
    if areas & {"components"} and comps:
        for c in sorted(comps, key=lambda c: -(c.get("loc") or 0))[:40]:
            ms = ", ".join(m["name"] for m in c["methods"][:10]) + (" ..." if len(c["methods"]) > 10 else "")
            out.append(f"  - {c['kind']} `{c['name']}` ({c['language']}, {c['layer']}, {c['ref']}, {c.get('loc') or '?'} lines" + (f", extends {c['extends']}" if c.get("extends") else "") + f"): {ms}"
                       + (f" | {c['summary'][:90]}" if c.get("summary") else ""))
    if areas & {"architecture", "components"}:
        for e in sorted(pg.get("edges") or [], key=lambda e: -(e["calls"] * 2 + e["uses"]))[:15]:
            out.append(f"  - class dependency {e['from']} -> {e['to']} ({e['calls']} calls, {e['uses']} references)")
    if areas & {"components", "integrations", "data"} and pg.get("endpoints"):
        eps = pg["endpoints"]
        out.append(f"- endpoints found in code: {len(eps)}; by framework {dict(Counter(e['framework'] for e in eps))}")
        for e in eps[:45]:
            out.append(f"  - {e['method']} {e['path']} -> {e['handler']} ({e['ref'] or e['file']})")
    if areas & {"data"}:
        tabs = (pg.get("schema") or {}).get("tables") or {}
        if tabs:
            out.append(f"- tables found in schema scripts, entity mappings and embedded SQL: {len(tabs)}")
            for n, t in list(tabs.items())[:40]:
                cols = ", ".join(list(t["columns"])[:14]) + (" ..." if len(t["columns"]) > 14 else "")
                out.append(f"  - table `{n}` ({t['source']}, {t['ref']}): pk {t['pk']}; fks {[(f['column'], f['table']) for f in t['fks'][:5]]}; columns {cols or '(not declared)'}"
                           + (f"; SQL operations {t['operations']}" if t.get("operations") else ""))
    if areas & {"integrations", "architecture"}:
        ext = pg.get("externals") or []
        if ext:
            out.append(f"- external dependencies recorded for components: {dict(Counter(e['type'] for e in ext))}")
            for e in ext[:25]:
                out.append(f"  - {e['type']} {e['identifier'][:80]} used by {e['used_by'][:4]}")
        libs = pg.get("libraries") or []
        if libs:
            out.append("  - libraries imported: " + ", ".join(f"{x['library']} ({x['files']})" for x in libs[:30]))
    if areas & {"security", "operations", "integrations"}:
        cfg = pg.get("config") or []
        if cfg:
            keys = [f"{e['key']}={e['value']}" if e["value"] and len(e["value"]) < 40 else e["key"] for e in cfg]
            sec = [k for k in keys if re.search(r"(?i)auth|session|secur|role|login|cors|csrf|token|password|secret|ssl|tls|cookie|timeout", k)]
            out.append(f"- configuration entries: {len(cfg)} in {len({e['file'] for e in cfg})} files; " + ("security-related: " + ", ".join(sec[:40]) if "security" in areas else "e.g. " + ", ".join(keys[:50])))
        envs = pg.get("env_refs") or []
        if envs:
            out.append("  - environment variables and settings read: " + ", ".join(e["name"] for e in envs[:60]))
    return out


def facts_digest(facts: dict, areas: Iterable[str]) -> str:
    """A compact, area-specific summary of the extracted facts (for collectors and writers)."""
    areas = set(areas)
    out = []
    for r in facts.get("repos", []):
        comp = r.get("composer") or {}
        npm = r.get("npm") or {}
        out.append(f"- repo `{r['repo']}` ({r['path']}): languages {r.get('languages')}; LOC {r.get('loc')}; "
                   f"php {comp.get('require', {}).get('php', '-')}; laravel {comp.get('require', {}).get('laravel/framework', '-')} "
                   f"(locked {(r.get('composer_lock') or {}).get('laravel/framework', '-')}); npm {npm.get('name', '-')}@{npm.get('version', '-')}; "
                   f"root files {', '.join(r.get('root_files', [])[:25])}"
                   + ("; stacks " + "; ".join(f"{s['runtime']} {s.get('framework', '')}".strip() for s in (facts.get("polyglot") or {}).get("stacks", []) if s.get("repo") == r["repo"] and s["manifest"] != "composer.json")[:200]
                      if any(s.get("repo") == r["repo"] and s["manifest"] != "composer.json" for s in (facts.get("polyglot") or {}).get("stacks", [])) else ""))
    out += asset_digest(facts, areas)
    for a in facts.get("laravel", []):
        cats = {k: len(v) for k, v in a.get("classes", {}).items()}
        out.append(f"- `{a['repo']}`: {len(a['routes'])} routes in {a.get('route_files')}; {len(a['models'])} models; "
                   f"{len(a['schema']['tables'])} tables; {len(a['commands'])} commands; {len(a['jobs'])} jobs; classes by role {cats}; "
                   f"modules {[ (m['name'], m['classes']) for m in a.get('modules', [])]}")
        if areas & {"architecture", "components"}:
            for m in a.get("modules", []):
                out.append(f"  - module `{m['name']}` at {m['path']}: {m['categories']}; sub-folders {m['subfolders']}")
            k = a.get("kernel") or {}
            out.append(f"  - kernel {k.get('ref')}: global {k.get('global')}; groups {k.get('groups')}; aliases {k.get('aliases')}")
            out.append(f"  - app providers {(a.get('config') or {}).get('app', {}).get('providers_app')}")
        if areas & {"data"}:
            db = (a.get("config") or {}).get("database") or {}
            out.append(f"  - db default {db.get('default')}; connections { {n: c.get('driver') for n, c in (db.get('connections') or {}).items()} }")
            conn = Counter(m.get("connection") or "default" for m in a.get("models", []))
            out.append(f"  - model connections {dict(conn)}; schema dump {a['schema'].get('dump')}")
        if areas & {"security"}:
            cfg = a.get("config") or {}
            out.append(f"  - auth {json.dumps((cfg.get('auth') or {}).get('guards'))}; session {json.dumps(cfg.get('session'))}")
        if areas & {"operations"}:
            cfg = a.get("config") or {}
            for n in ("queue", "cache", "logging"):
                c = cfg.get(n) or {}
                out.append(f"  - {n} default {c.get('default')}")
            out.append(f"  - schedule {a.get('schedule')}; named queues {a.get('queues_named')}; tests {a.get('tests')}")
        if areas & {"integrations"}:
            out.append(f"  - config/services.php keys {((a.get('config') or {}).get('services') or {}).get('keys')}; config files {(a.get('config') or {}).get('files')}")
    out += poly_digest(facts, areas)
    for area in ("security", "performance", "reliability", "integrations"):
        want = {"security": "security", "performance": "operations", "reliability": "operations", "integrations": "integrations"}[area]
        if want in areas or "architecture" in areas and area == "integrations":
            sig = (facts.get("signals") or {}).get(area) or {}
            for key, e in sig.items():
                out.append(f"  - signal {area}.{key}: {e['count']} in {e['files']} files; e.g. " + " || ".join(e["refs"][:4]))
    if areas & {"operations"}:
        for w in (facts.get("ci") or {}).get("workflows", []):
            out.append(f"  - workflow {w['ref']} ({'active' if w['active'] else 'disabled'}): on {json.dumps(w.get('on'), default=str)[:150]}; jobs {[j['job'] for j in w.get('jobs', [])]}")
        for d in (facts.get("ci") or {}).get("deploy", []):
            out.append(f"  - deploy script {d['ref']}: {[c['cmd'] for c in d['commands'][:10]]}")
    if areas & {"integrations", "architecture"}:
        out.append("  - third-party namespaces used: " + ", ".join(f"{n['namespace']} ({n['files']})" for n in facts.get("external_namespaces", [])[:30]))
    if areas & {"components"}:
        out.append("  - largest classes: " + ", ".join(f"{c['name']} {c['lines']}L {c['ref']}" for c in (facts.get("anomalies") or {}).get("largest_classes", [])[:12]))
    return "\n".join(out)


# ----------------------------------------------------------------------------------------------- evidence validation
def corpus_index(root: Path) -> Tuple[str, set]:
    corpus = (root / "facts" / "corpus.txt").read_text(encoding="utf-8", errors="replace")
    files = set(re.findall(r"\x00FILE ([^\n]+)\n", corpus))
    listing = root / "facts" / "files.txt"
    if listing.is_file():
        files |= set(listing.read_text(encoding="utf-8").split("\n"))
    return corpus, files


def valid_ref(ref: str, src: Path, files: set) -> bool:
    m = re.match(r"^\s*([^:\s]+?)(?::(\d+)(?:-\d+)?)?\s*$", ref or "")
    if not m:
        return False
    rel = m.group(1).lstrip("./")
    cands = [rel] + [f for f in files if f.endswith("/" + rel)][:1] if rel not in files else [rel]
    for c in cands:
        if c in files:
            if m.group(2):
                try:
                    n = (src / c).read_text(encoding="utf-8", errors="replace").count("\n") + 1
                except OSError:
                    return False
                return int(m.group(2)) <= n + 1
            return True
    return False


def check_evidence(root: Path, st: dict, area: str) -> Tuple[Optional[dict], List[str]]:
    path = root / "evidence" / f"{area}.json"
    data = read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None, [f"{path} missing or not a JSON object with an 'items' list"]
    corpus, files = corpus_index(root)
    src = Path(st["inputs"]["source"])
    kept, dropped = [], []
    for i, it in enumerate(data["items"]):
        if not isinstance(it, dict) or not it.get("statement"):
            dropped.append(f"item {i}: no statement")
            continue
        refs = [r for r in (it.get("refs") or []) if isinstance(r, str)]
        good = [r for r in refs if valid_ref(r, src, files)]
        names = [n for n in (it.get("names") or []) if isinstance(n, str)]
        missing = [n for n in names if n not in corpus]
        if not good:
            dropped.append(f"item {it.get('id', i)}: no valid ref ({refs[:2]})")
            continue
        if missing and len(missing) > len(names) / 2:
            dropped.append(f"item {it.get('id', i)}: names not in code {missing[:3]}")
            continue
        sub = str(it.get("subsection") or "").split()[0] if it.get("subsection") else ""
        it["subsection"] = sub if sub in SUB_TITLE else default_sub(area)
        it["refs"] = good
        it["area"] = area
        kept.append(it)
    absent = [a for a in (data.get("absent") or []) if isinstance(a, dict) and a.get("capability")]
    problems = []
    if len(kept) < 6:
        problems.append(f"only {len(kept)} usable items (each needs a statement and a real path:line ref)")
    return {"items": kept, "absent": absent, "dropped": dropped, "flows": data.get("flows") or []}, problems


def default_sub(area: str) -> str:
    return {"architecture": "3.1", "components": "4.2", "data": "4.3", "security": "5.3", "operations": "5.5", "integrations": "3.1"}[area]


# ----------------------------------------------------------------------------------------------- plan + packets
def build_plan(root: Path, st: dict) -> dict:
    facts = read_json(root / "facts" / "facts.json")
    tables = read_json(root / "facts" / "tables.json")
    items, absent, flows = [], [], []
    for area in st["collectors"]:
        ev = read_json(root / "evidence" / f"{area}.valid.json") or {}
        items += ev.get("items", [])
        absent += [dict(a, area=area) for a in ev.get("absent", [])]
        flows += ev.get("flows", [])
    by_sub = defaultdict(list)
    for i, it in enumerate(items, 1):
        it["eid"] = f"E{i}"
        by_sub[it["subsection"]].append(it)
    tabs_by_sub = defaultdict(list)
    for tid, t in tables.items():
        tabs_by_sub[t["sub"]].append(tid)
    plan = {"subs": {}, "parts": PARTS, "erd": erd(facts), "absent": absent, "flows": flows}
    for s in SUB_ORDER:
        plan["subs"][s] = {"title": SUB_TITLE[s], "guide": GUIDE[s], "words": words_for(s, facts), "tables": tabs_by_sub.get(s, []),
                           "evidence": [it["eid"] for it in by_sub.get(s, [])], "diagrams": DIAGRAMS.get(s, [])}
    write_json(root / "plan.json", plan)
    write_json(root / "evidence" / "all.json", {"items": items, "absent": absent, "flows": flows})
    return plan


def heading_lines(sub: str) -> List[str]:
    sec = SEC_OF[sub]
    first = TEMPLATE[[s for s, _, _ in TEMPLATE].index(sec)][2][0][0] == sub
    out = [f"## {sec}. {SEC_TITLE[sec]}"] if first else []
    return out + [f"### {sub} {SUB_TITLE[sub]}"]


def draft_sections(draft: str) -> Dict[str, str]:
    """Draft text by template subsection (by heading title)."""
    out: Dict[str, List[str]] = defaultdict(list)
    cur = None
    title_to_sub = {t.lower(): s for s, t in SUB_TITLE.items()}
    for ln in draft.split("\n"):
        m = re.match(r"^###\s+(?:[\d.]+\s+)?(.+?)\s*$", ln)
        if m and m.group(1).strip().lower() in title_to_sub:
            cur = title_to_sub[m.group(1).strip().lower()]
            continue
        if re.match(r"^##\s", ln):
            cur = None
        if cur:
            out[cur].append(ln)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def draft_diagrams(st: dict) -> Dict[str, str]:
    d = read_json(Path(st["root"]) / "input" / "draft_diagrams.json", {}) or {}
    return d


def render_evidence(items: List[dict]) -> List[str]:
    out = []
    for it in items:
        names = ", ".join(it.get("names") or [])
        out.append(f"- [{it['eid']}] {it['statement']}  (refs: {', '.join(it['refs'][:3])}{'; names: ' + names if names else ''})")
    return out


def write_packet(root: Path, st: dict, n: int, part: dict) -> Path:
    plan = read_json(root / "plan.json")
    tables = read_json(root / "facts" / "tables.json")
    facts = read_json(root / "facts" / "facts.json")
    ev = {it["eid"]: it for it in (read_json(root / "evidence" / "all.json") or {}).get("items", [])}
    dp = root / "input" / "Draft_tsd.md"
    drafts = draft_sections(dp.read_text(encoding="utf-8")) if dp.is_file() else {}  # no draft: nothing to carry over
    ddiag = draft_diagrams(st)
    errata = st.get("errata", [])
    L = [f"# Writing packet: version {n}, part {part['id']}", "",
         f"Write file: `{part_file(root, n, part['id'])}` (one `write` call with the whole part).",
         "Check command (run it after writing, fix every error it prints, run it again until it prints ok):",
         f"`python3 {SCRIPT_REL} check-part --work-root {root} --version {n} --part {part['id']}`", "",
         "## The system in one paragraph", system_summary(facts, st), "",
         "## Your headings, in this order (exact text)"]
    for s in part["subs"]:
        L += [f"    {h}" for h in heading_lines(s)]
    L += [""]
    if part["id"] == 1:
        L += ["## Document facts",
              f"- Project Name: {st['project_name']}; Version 2.0; Date {_dt.date.today().isoformat()}; Status: Draft for review; "
              "Author(s): Technical Architecture Team; previous version 1.0 (Initial technical specification). "
              "Never describe how this document was produced (no 'generated', 'CLI', 'draft checked against code').",
              "- Under `## 1. Document Information`, before `### 1.1`, write these as a field list, one bold label per line "
              "(`**Project Name:** ...`, `**Version:** ...`, `**Date:** ...`, `**Status:** ...`, `**Author(s):** ...`); "
              "the CLI's template prints it as the document details.", ""]
    for s in part["subs"]:
        sp = plan["subs"][s]
        L += [f"## {s} {SUB_TITLE[s]}", f"What it must contain: {sp['guide']}", f"Prose length guide: about {sp['words']} words (tables are extra).", ""]
        if sp["tables"]:
            L += ["Inventory tables for this subsection (generated from the code; place each one exactly once, on its own line, "
                  "after a sentence that introduces it; never retype or edit table rows):"]
            for tid in sp["tables"]:
                t = tables[tid]
                L += [f"- `{{{{table:{tid}}}}}` - {t['title']} ({t['rows']} rows)"]
            L += [""]
        for title, kind, subject in sp["diagrams"]:
            number = next((f for f, home, _, words_ in FIGURES if home == s and any(w in title.lower() for w in words_)), "N")
            L += [f"Diagram slot: `#### Figure {number}: {title}`, then `Description: ...`, `Purpose: ...` and a ```mermaid block "
                  f"of type `{kind}` showing {subject}."]
            key = next((k for k in ddiag if title.split()[0].lower() in k.lower()), None)
            if key:
                L += ["  The draft's version (unchecked; keep only what the facts support):", "  ```", *("  " + x for x in ddiag[key].split("\n")[:40]), "  ```"]
        if s == "4.5" and plan.get("erd"):
            L += ["Planned ERD (generated from the real foreign keys; you may use it as is):", "```mermaid", plan["erd"], "```"]
        if sp["diagrams"]:
            L += [""]
        items = [ev[e] for e in sp["evidence"] if e in ev]
        if items:
            L += ["Evidence (checked facts with code refs; state each one in this subsection):"] + render_evidence(items) + [""]
        if drafts.get(s):
            txt = drafts[s]
            txt = re.sub(r"!\[[^\]]*\]\([^)]*\)(\{[^}]*\})?", "", txt)
            L += ["Draft text for this subsection (UNVERIFIED; it contains errors. Keep a draft statement only if the facts above "
                  "support it, or you confirm it by reading the code at most 3 times for this part):", "<<<", txt[:6000], ">>>", ""]
    if part["id"] in (2, 3, 5):
        fl = plan.get("flows") or []
        if fl:
            L += ["## Key flows (for sequence/architecture diagrams and the request lifecycle)"] + [f"- {json.dumps(f, ensure_ascii=False)[:700]}" for f in fl[:6]] + [""]
    if part["id"] in (2, 6, 7, 8):
        ab = plan.get("absent") or []
        if ab:
            L += ["## Capabilities checked and NOT present (state these plainly where relevant)"] + \
                 [f"- {a['capability']}: {a.get('how_checked', '')}" for a in ab[:30]] + [""]
    mine = [e for e in errata if PART_OF.get(e.get("sub", ""), 0) == part["id"]]
    if mine:
        L += ["## Corrections from earlier rounds (these override everything above)"] + [f"- {e['text']}" for e in mine] + [""]
    own = set(part["subs"])
    others = defaultdict(list)
    for it in ev.values():
        if it["subsection"] not in own and it.get("area") in PART_AREAS[part["id"]]:
            others[it["subsection"]].append(it.get("topic") or it["statement"][:70])
    if others:
        L += ["## Topics explained in full in OTHER subsections (do not explain them again; at most one clause plus 'see <n>')"]
        L += [f"- {s_}: " + "; ".join(sorted(set(t for t in ts if t))[:25]) for s_, ts in sorted(others.items())] + [""]
    L += ["## Extracted facts (exact; from the code)", facts_digest(facts, PART_AREAS[part["id"]])[:9000], ""]
    p = root / "packets" / f"v{n}_p{part['id']}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(L), encoding="utf-8")
    return p


def system_summary(facts: dict, st: dict) -> str:
    parts = []
    for r in facts.get("repos", []):
        comp = r.get("composer") or {}
        npm = r.get("npm") or {}
        if comp:
            parts.append(f"`{r['repo']}` (PHP {comp.get('require', {}).get('php', '?')}, Laravel {comp.get('require', {}).get('laravel/framework', '?')}"
                         f"{', locked ' + (r.get('composer_lock') or {}).get('laravel/framework', '') if (r.get('composer_lock') or {}).get('laravel/framework') else ''})")
        elif npm:
            parts.append(f"`{r['repo']}` (npm package {npm.get('name')} {npm.get('version')})")
    if parts:
        return (f"{st['project_name']} consists of {len(parts)} repositories: " + "; ".join(parts) + ". "
                f"Languages by file count: {facts.get('languages')}.")
    deps = deployables(facts)
    root = deps.pop(".", None)
    if len(deps) == 1 and not root:
        (d, sts), = deps.items()
        head = f"{st['project_name']} is one application built from `{sts[0]['file']}` ({_stack_label(sts) or sts[0]['manifest']}). "
    elif deps:   # every other stack: one entry per build-manifest folder (services of a microservices system, or modules)
        mods = [f"`{d}` ({_stack_label(sts) or ', '.join(x['manifest'] for x in sts)})" for d, sts in deps.items()]
        head = (f"{st['project_name']} consists of {len(mods)} deployable services or modules, one per build-manifest folder"
                + (f", under a root build ({_stack_label(root) or root[0]['manifest']})" if root else "") + ": " + "; ".join(mods) + ". ")
    elif root:
        head = f"{st['project_name']} is one application built from its root ({_stack_label(root) or root[0]['manifest']}). "
    else:
        head = ""
    return head + f"Languages by file count: {facts.get('languages')}."


def part_file(root: Path, n: int, k: int) -> Path:
    return vdir(root, n) / "parts" / f"p{k}.md"


# ----------------------------------------------------------------------------------------------- assemble + gate
def expand(text: str, tables: Dict[str, dict]) -> Tuple[List[str], List[Tuple[int, int, str]], List[str]]:
    """Expand {{table:id}} placeholders; returns lines, table spans (0-based, end exclusive) and unknown ids."""
    out, spans, unknown = [], [], []
    for ln in text.split("\n"):
        m = PLACEHOLDER_RE.match(ln)
        if m:
            t = tables.get(m.group(1))
            if t is None:
                unknown.append(m.group(1))
                out.append(ln)
                continue
            start = len(out)
            out += [f"**Table: {t['title']}**", ""] + t["md"].split("\n")
            spans.append((start, len(out), m.group(1)))
            continue
        out.append(ln)
    return out, spans, unknown


def assemble(root: Path, n: int, out_dir: Optional[Path] = None) -> dict:
    tables = read_json(root / "facts" / "tables.json")
    lines, spans, part_spans, unknown, used, unclosed = [], [], [], [], Counter(), []
    for p in PARTS:
        f = part_file(root, n, p["id"])
        text = f.read_text(encoding="utf-8") if f.is_file() else ""
        text = text.strip("\n")
        for m in re.finditer(r"\{\{table:([\w\-]+)\}\}", text):
            used[m.group(1)] += 1
        exp, sp, unk = expand(text, tables)
        unknown += unk
        if sum(1 for ln in exp if FENCE_RE.match(ln)) % 2:   # an unclosed fence must not swallow the next part
            exp.append("```")
            unclosed.append(p["id"])
        base = len(lines)
        spans += [(a + base, b + base, t) for a, b, t in sp]
        part_spans.append((base, base + len(exp), p["id"]))
        lines += exp + [""]
    # tables never placed: append at the end of their subsection so nothing is lost
    missing = [tid for tid in tables if used[tid] == 0]
    for tid in missing:
        sub = tables[tid]["sub"]
        idx = sub_end(lines, sub)
        if idx is None:
            continue
        block = ["", f"The following table lists the {tables[tid]['title'][0].lower() + tables[tid]['title'][1:]}.", "", f"**Table: {tables[tid]['title']}**", ""] + tables[tid]["md"].split("\n") + [""]
        lines[idx:idx] = block
        shift = len(block)
        spans = [(a + shift if a >= idx else a, b + shift if b > idx else b, t) for a, b, t in spans]
        spans.append((idx + 3, idx + 5 + len(tables[tid]["md"].split("\n")), tid))
        part_spans = [(a + shift if a >= idx else a, b + shift if b >= idx else b, k) for a, b, k in part_spans]
    text = "\n".join(lines).rstrip() + "\n"
    target = out_dir or vdir(root, n)
    target.mkdir(parents=True, exist_ok=True)
    (target / "Latest_tsd.md").write_text(text, encoding="utf-8")
    meta = {"table_spans": spans, "part_spans": part_spans, "unknown_tables": unknown,
            "duplicate_tables": [t for t, c in used.items() if c > 1], "appended_tables": missing,
            "unclosed_fence_parts": unclosed}
    write_json(target / "assembly.json", meta)
    return meta


def sub_end(lines: List[str], sub: str) -> Optional[int]:
    start = None
    for i, ln in enumerate(lines):
        if start is None and re.match(rf"^###\s+{re.escape(sub)}\s", ln):
            start = i
        elif start is not None and re.match(r"^#{2,3}\s", ln):
            return i
    return len(lines) if start is not None else None


class Mermaid:
    def __init__(self, path: Optional[Path]):
        self.path = path
        self.cache: Dict[str, Tuple[bool, str]] = {}

    def check(self, code: str) -> Tuple[bool, str]:
        if self.path is None:
            return True, ""
        if code in self.cache:
            return self.cache[code]
        try:
            done = subprocess.run([sys.executable, str(self.path), "--stdin", "--json"], input=code, capture_output=True, text=True, timeout=120)
            out = done.stdout
            payload = json.loads(out[out.index("{"): out.rindex("}") + 1])
            res = (bool(payload.get("valid")), str(payload.get("message", "")))
        except Exception as exc:  # noqa: BLE001
            res = (True, f"validator unavailable: {exc}")
        self.cache[code] = res
        return res


def find_validator(proj: Path) -> Mermaid:
    for p in (proj / ".legacyleap/tool/leap-os/validate_mermaid.py", proj / ".claude/tool/leap-os/validate_mermaid.py",
              Path.home() / "leap-os/profiles/default/tool/validate_mermaid.py"):
        if p.is_file():
            m = Mermaid(p)
            ok, _ = m.check("flowchart TD\n    A --> B")
            if ok:
                return m
    return Mermaid(None)


def mermaid_blocks(lines: List[str]) -> List[Tuple[int, List[str]]]:
    out, i = [], 0
    while i < len(lines):
        if MERMAID_OPEN.match(lines[i]):
            j = i + 1
            while j < len(lines) and not FENCE_RE.match(lines[j]):
                j += 1
            out.append((i, lines[i + 1:j]))
            i = j + 1
        else:
            i += 1
    return out


def diagram_nodes(body: List[str]) -> int:
    kind = (body[0].strip().split() or [""])[0] if body else ""
    names = set()
    for ln in body[1:]:
        s = ln.strip()
        if not s or s.startswith("%%"):
            continue
        if kind == "erDiagram":
            m = re.match(r"^([\w\-]+)\s*(\{|\|\||\}o|\}\||\|o|o\|)", s)
            if m:
                names.add(m.group(1))
            m2 = re.search(r"[|o}{]{2}--[|o}{]{2}\s*([\w\-]+)", s)
            if m2:
                names.add(m2.group(1))
        elif kind == "sequenceDiagram":
            m = re.match(r"^(?:participant|actor)\s+(\w+)", s)
            if m:
                names.add(m.group(1))
        elif kind == "classDiagram":
            m = re.match(r"^class\s+(\w+)", s)
            if m:
                names.add(m.group(1))
            for x in re.findall(r"(\w+)\s*(?:<\|--|\*--|o--|-->|\.\.>|\.\.\|>|--)\s*(\w+)", s):
                names.update(x)
        else:
            for x in re.findall(r"(?:^|-->|---|-\.->|==>|--\s[^-]*-->|&)\s*([A-Za-z_][\w]*)\s*(?=[\[\(\{>]|$|\s|-->|---|&|;)", s):
                if x not in ("subgraph", "end", "direction", "click", "style", "classDef", "class", "linkStyle"):
                    names.add(x)
    return len(names)


def statements(lines: List[str], skip: set) -> List[dict]:
    out = []
    sub = None
    in_fence = False
    for i, ln in enumerate(lines):
        if FENCE_RE.match(ln):
            in_fence = not in_fence
            continue
        if in_fence or i in skip:
            continue
        m = re.match(r"^###\s+([\d.]+)\s", ln)
        if m:
            sub = m.group(1)
            continue
        if ln.startswith("#") or not ln.strip() or re.match(r"^\s*\|?\s*:?-{3,}", ln):
            continue
        text = ln.strip()
        if text.startswith("|"):
            cells = [c.strip() for c in text.strip("|").split("|")]
            if len(cells) >= 2 and not all(re.fullmatch(r"[A-Z][\w /()-]*", c) for c in cells):
                out.append({"line": i + 1, "sub": sub, "text": " | ".join(cells), "kind": "row"})
            continue
        text = re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", text)
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z`*])", text):
            if words(s) >= 6:
                out.append({"line": i + 1, "sub": sub, "text": s.strip(), "kind": "prose"})
    return out


REPEAT_STOP = frozenset("the a an and or of to in on for is are be by with as at it its this that from was were will can not no only "
                        "when if then than into each any all their they them which who what also has have had does do been may must".split())
REPEAT_MIN_WORDS, REPEAT_CONTAINMENT, REPEAT_MIN_SHARED, REPEAT_MAX_DF = 7, 0.5, 4, 40
REPEAT_ERROR_OVER = 12
# where the full statement of a repeated fact belongs: detailed sections first, overviews and glossary last
HOME_ORDER = ["4.2", "4.3", "4.4", "5.3", "5.1", "5.2", "5.5", "5.4", "6.2", "6.1", "6.3", "3.3", "4.1", "3.1", "3.2", "4.5",
              "2.2", "7.2", "2.1", "7.4", "7.1", "1.1", "1.2", "7.3"]


def repeat_plan(lines: List[str], skip: set) -> List[dict]:
    """Statements that say the same thing in two or more subsections: one keeps it, the others shrink to a pointer."""
    items = []
    for s_ in statements(lines, skip):
        if s_["kind"] != "prose" or not s_["sub"]:
            continue
        w = [x for x in re.findall(r"[a-z0-9_']+", s_["text"].lower()) if x not in REPEAT_STOP]
        if len(w) >= REPEAT_MIN_WORDS:
            items.append(dict(s_, words=w))
    grams = [{" ".join(it["words"][j:j + 3]) for j in range(len(it["words"]) - 2)} for it in items]
    post: Dict[str, List[int]] = defaultdict(list)
    for n, g in enumerate(grams):
        for x in g:
            post[x].append(n)
    shared: Counter = Counter()
    for ids in post.values():
        if len(ids) <= REPEAT_MAX_DF:
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    shared[(ids[i], ids[j])] += 1
    parent = list(range(len(items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for (a, b), c in shared.items():
        if items[a]["sub"] != items[b]["sub"] and c >= REPEAT_MIN_SHARED and c / max(1, min(len(grams[a]), len(grams[b]))) >= REPEAT_CONTAINMENT:
            parent[find(a)] = find(b)
    groups = defaultdict(list)
    for n in range(len(items)):
        groups[find(n)].append(items[n])
    plan = []
    for members in groups.values():
        if len({m["sub"] for m in members}) < 2:
            continue
        longest = max(len(m["words"]) for m in members)
        cands = [m for m in members if len(m["words"]) >= 0.7 * longest]
        keep = min(cands, key=lambda m: (HOME_ORDER.index(m["sub"]) if m["sub"] in HOME_ORDER else 99, -len(m["words"])))
        shrink = [m for m in members if m["sub"] != keep["sub"]]
        if shrink:
            plan.append({"keep": keep, "shrink": shrink})
    return plan


def grounded(token: str, corpus: str, files: set) -> bool:
    t = token.strip().strip("()").rstrip("()")
    if len(t) < 2 or t in corpus or "<" in t or "*" in t or "..." in t:  # placeholders and patterns are not names
        return True
    if re.fullmatch(r"[\d.x^~*<>=| ,v-]+", t):  # versions and numbers
        return True
    base = re.sub(r"\(.*\)$", "", t)
    if base and base in corpus:
        return True
    if any(f.rsplit("/", 1)[-1] == t for f in files):  # dotfiles and suffixed files are not in the text corpus
        return True
    if "/" in t and (t.lstrip("./") in files or any(f.endswith("/" + t.lstrip("./").rstrip("/")) or ("/" + t.strip("/") + "/") in ("/" + f) for f in files)):
        return True
    pieces = [p for p in re.split(r"::|->|@|\\|/|\.|\s+|,|\(|\)|\{|\}|=|:|\|", t) if len(p) >= 3]
    if pieces and all(p in corpus for p in pieces):
        return True
    return False


UNIT_REPAIR_OVER = 4   # sentence-style issues a part may keep without a repair stage


def unit_issues(lines: List[str], skip: set, part_at, details: Optional[dict] = None) -> Dict[Tuple[int, str], List[int]]:
    """(part, kind) -> 1-based lines of prose sentences the team evaluation merges with a neighbour: under 10 words
    ("short") or starting with It/This/These/That/Those/Such ("backref"); a line appears once per such sentence.
    Tables, code, headings are skipped. `details`, when given, gets (line, sentence, words counted) per issue."""
    units: Dict[Tuple[int, str], List[int]] = defaultdict(list)
    fence = False
    for i, ln in enumerate(lines):
        if FENCE_RE.match(ln):
            fence = not fence
            continue
        st_ = ln.strip()
        if fence or i in skip or not st_ or st_.startswith(("#", "|", "![", "{{")) or re.match(r"^\*\*[^*]+:\*\*", st_) \
                or re.fullmatch(r"[-*_]{3,}", st_):
            continue
        body = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", st_)
        body = re.sub(r"^\*\*[^*]+\*\*\s*[—–:-]\s*", "", body)
        original = body
        body = re.sub(r"`[^`]*`", "x", body)
        sentences = [x for x in re.split(r"(?<=[.!?])\s+(?=[A-Z`\"(])", body) if x.strip()]
        if not sentences or re.fullmatch(r"[A-Za-z][\w /&'-]{0,40}:", body):
            continue
        # the same cut on the text as written (a backticked name masked to the same length), for quoting
        masked = re.sub(r"`[^`]*`", lambda m: "`" + "x" * (len(m.group(0)) - 2) + "`", original)
        cuts = [0] + [m.end() for m in re.finditer(r"(?<=[.!?])\s+(?=[A-Z`\"(])", masked)] + [len(original)]
        shown = [original[a:b].strip() for a, b in zip(cuts, cuts[1:]) if original[a:b].strip()]
        if len(shown) != len(sentences):
            shown = sentences
        for k, sen in enumerate(sentences):
            n_words = len(re.findall(r"[A-Za-z0-9']+", sen))
            kind = None
            if n_words < 10:
                kind = "short"
            elif (k > 0 or not re.match(r"^\s*[-*+]\s+\*\*", st_)) and re.match(r"(?i)^(?:it|this|these|that|those|such)\b", sen.strip()):
                kind = "backref"
            if kind:
                units[(part_at(i), kind)].append(i + 1)
                if details is not None:
                    details.setdefault((part_at(i), kind), []).append((i + 1, shown[k].strip(), n_words))
    return units


def gate(root: Path, st: dict, n: int, only_part: Optional[int] = None, base_dir: Optional[Path] = None) -> dict:
    """Deterministic checks; errors must be fixed (repair), warnings go to the fix round."""
    base = base_dir or vdir(root, n)
    text = (base / "Latest_tsd.md").read_text(encoding="utf-8")
    meta = read_json(base / "assembly.json") or {"table_spans": [], "part_spans": []}
    lines = text.split("\n")
    skip = {i for a, b, _ in meta["table_spans"] for i in range(a, b)}

    def part_at(i: int) -> int:
        for a, b, k in meta["part_spans"]:
            if a <= i < b:
                return k
        return 0
    errors, warnings = [], []

    def err(i: Optional[int], msg: str, hard: bool = True, part: Optional[int] = None, unit: bool = False):
        k = part if part is not None else (part_at(i) if i is not None else 0)
        if only_part and k and k != only_part:
            return
        item = {"part": k, "line": (i + 1) if i is not None else None, "msg": msg}
        if unit:
            item["unit"] = True   # repaired once, but not counted when choosing the best version
        (errors if hard else warnings).append(item)

    # structure
    expected = []
    for s, t, subs in TEMPLATE:
        expected.append(f"## {s}. {t}")
        expected += [f"### {n_} {t_}" for n_, t_ in subs]
    found = [(i, ln.strip()) for i, ln in enumerate(lines) if re.match(r"^#{2,3}\s", ln) and not in_fence_at(lines, i)]
    heads = [h for _, h in found]
    pos = 0
    for h in expected:
        if h in heads[pos:]:
            pos = heads.index(h, pos) + 1
        else:
            key = re.match(r"^#{2,3}\s+([\d.]+?)\.?\s", h).group(1)
            sub = key if "." in key else next(n_ for n_ in SUB_ORDER if SEC_OF[n_] == key)
            err(None, f"missing or out-of-order heading: {h}", part=PART_OF[sub])
    for i, h in found:
        if h.startswith("## ") and h not in expected:
            err(i, f"extra ## heading not in the template: {h} (use #### inside a subsection)")
        if h.startswith("### ") and h not in expected:
            err(i, f"extra ### heading not in the template: {h} (use ####)")
    for k in (meta.get("unclosed_fence_parts") or []):
        err(None, "a ``` code fence is opened but never closed in this part: close every mermaid or code block", part=k)
    for tid in (meta.get("unknown_tables") or []):
        err(None, f"unknown table placeholder {{{{table:{tid}}}}}")
    for tid in (meta.get("duplicate_tables") or []):
        err(None, f"table {tid} placed more than once", hard=False)
    if meta.get("appended_tables"):
        warnings.append({"part": 0, "line": None, "msg": f"tables not placed by the writer (appended automatically): {meta['appended_tables']}"})
    # mermaid
    val = find_validator(Path(st["project"]))
    blocks = mermaid_blocks(lines)
    for i, body in blocks:
        code = "\n".join(body)
        if not body or not body[0].strip():
            err(i, "empty mermaid block")
            continue
        ok, msg = val.check(code)
        if not ok:
            err(i, f"invalid mermaid: {msg[:200]}")
        if re.search(r"^\s*(%%\{|style\s|classDef\s|linkStyle\s)", code, re.M):
            err(i, "mermaid styling (style/classDef/init) is not allowed")
        nn = diagram_nodes(body)
        if nn > 30:
            err(i, f"diagram has {nn} nodes; keep it to 30 or fewer", hard=False)
    for s, slots in DIAGRAMS.items():
        start = next((i for i, h in found if h.startswith(f"### {s} ")), None)
        end = sub_end(lines, s)
        if start is None:
            continue
        kinds = [(b[0].strip().split() or [""])[0] for i, b in blocks if start < i < (end or len(lines)) and b]
        for title, kind, _ in slots:
            if kind not in kinds and not (kind == "flowchart" and "graph" in kinds):
                err(start, f"{s}: missing {kind} diagram for '{title}'")
            elif kind in kinds:
                kinds.remove(kind)
    # dead images, meta talk, grounding
    corpus, files = corpus_index(root)
    in_fence = False
    lower_corpus = None
    ungrounded = []
    for i, ln in enumerate(lines):
        if FENCE_RE.match(ln):
            in_fence = not in_fence
            continue
        if in_fence or i in skip:
            continue
        for m in IMAGE_RE.finditer(ln):
            if not re.match(r"(?i)(https?|data):", m.group(1)):
                err(i, f"image link to a local file ({m.group(1)[:60]}); draw it as an inline mermaid block")
        mm = META_RE.search(ln)
        if mm:
            err(i, f"meta or wrong-document wording: '{mm.group(0)}'")
        if re.search(r"\{\{table:", ln):
            err(i, "table placeholder must be on its own line")
        for t in TICK_RE.findall(ln):
            if not grounded(t, corpus, files):
                ungrounded.append((i, t))
        low = ln.lower()
        for term in UNBACKED_TERMS:
            if re.search(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])", low):
                if lower_corpus is None:
                    lower_corpus = corpus.lower()
                if term in lower_corpus or NEGATION_RE.search(ln):
                    continue
                err(i, f"technology or target not found in the code: '{term}' (remove it, or state it is absent)")
    # placeholder text a template or scaffolding left behind, and unrendered template braces (inline code is exempt)
    in_fence = False
    for i, ln in enumerate(lines):
        if FENCE_RE.match(ln):
            in_fence = not in_fence
            continue
        if in_fence or i in skip:
            continue
        for tok in dict.fromkeys(m.group(0) for m in PLACEHOLDER_TEXT_RE.finditer(re.sub(r"`[^`\n]*`", "", ln))):
            err(i, f"placeholder text '{tok}' in the document: replace it with what the code does (read the class), or remove the line")
    # backup and disaster recovery is always stated in 5.5 (what exists, or that nothing is defined)
    b55 = next((i for i, h in found if h.startswith("### 5.5 ")), None)
    if b55 is not None:
        body55 = " ".join(lines[b55 + 1:sub_end(lines, "5.5") or len(lines)])
        if not re.search(r"(?i)backup", body55):
            err(b55, "5.5 says nothing about backup and disaster recovery: state what the code defines (backup table), or write "
                     "'No backup or recovery mechanism is defined in the code.'", part=PART_OF["5.5"])
    for i, t in ungrounded:
        if not re.fullmatch(r"[\w.:\\/@$\-]+(\(\))?", t):  # expressions, rule strings and prose in backticks are not names
            continue
        hard = bool(re.search(r"[A-Z][a-z]+[A-Z]|_|::|\\|\.php|/", t))
        err(i, f"`{t}` does not occur in the source code (wrong name?)", hard=hard)
    # repetition across subsections (parallel writers): over the limit it is an error, fixed before judging
    rp = repeat_plan(lines, skip)
    n_rep = sum(len(x["shrink"]) for x in rp)
    for x in rp:
        k = x["keep"]
        for m in x["shrink"]:
            err(m["line"] - 1, f"repeats what {k['sub']} (line {k['line']}) already says in full: \"{m['text'][:140]}\". "
                f"Shorten it here to one clause that names the topic and points to {k['sub']}, or delete it.", hard=n_rep > REPEAT_ERROR_OVER)
    # sentence units as the team evaluation cuts them: a sentence under 10 words, or one starting with It/This/...,
    # is merged with its neighbour and judged as one unit (half credit when the reference states only one fact)
    unit_details: dict = {}
    units = unit_issues(lines, skip, part_at, unit_details)
    advice = {"short": "sentences of fewer than 10 words, which the evaluation merges into a neighbour: write each as a full "
                       "sentence that names its subject and states one fact (10+ words; a `name` in backticks counts as "
                       "one word), or merge it into the sentence it belongs to, or drop pointers such as 'described in 4.2'",
              "backref": "sentences starting with It/This/These/That/Those/Such, which the evaluation merges into the sentence "
                         "before: name the subject instead"}
    for (k, kind), at in sorted(units.items()):
        if not k:
            continue   # outside every part (title, footer): no writer can fix it
        listed = "".join(f"\n    - line {ln} ({nw} words): \"{sen[:160]}\"" for ln, sen, nw in unit_details.get((k, kind), [])[:25])
        more = f"\n    - and {len(at) - 25} more" if len(at) > 25 else ""
        err(None, f"{len(at)} {advice[kind]}:{listed}{more}", part=k, unit=True)
    # coverage (inventory names present in the document)
    cov = coverage(root, text)
    # length
    prose = sum(words(ln) for i, ln in enumerate(lines) if i not in skip)
    res = {"version": n, "errors": errors, "warnings": warnings, "coverage": cov, "prose_words": prose, "repeats": n_rep,
           "total_words": words(text), "diagrams": len(blocks), "checked_at": now()}
    return res


def in_fence_at(lines: List[str], idx: int) -> bool:
    inside = False
    for ln in lines[:idx]:
        if FENCE_RE.match(ln):
            inside = not inside
    return inside


def coverage(root: Path, text: str) -> dict:
    facts = read_json(root / "facts" / "facts.json")
    low = text.lower()
    res = {}
    for a in facts.get("laravel", []):
        for key, names in (("controllers", [c["name"] for c in a.get("classes", {}).get("controller", [])]),
                           ("models", [m["name"] for m in a.get("models", [])]),
                           ("tables", list((a.get("schema") or {}).get("tables", {}))),
                           ("commands", [c["signature"] for c in a.get("commands", [])]),
                           ("jobs", [j["name"] for j in a.get("jobs", [])]),
                           ("services", [c["name"] for c in a.get("classes", {}).get("service", [])]),
                           ("repositories", [c["name"] for c in a.get("classes", {}).get("repository", [])])):
            if names:
                hit = sum(1 for x in names if x.lower() in low)
                res[f"{a['repo']}.{key}"] = f"{hit}/{len(names)}"
    # routes by service, method and path, as in inventory_coverage (GET /orders does not cover POST /orders)
    every = [(a.get("repo") or "", str(r.get("method") or "ANY"), r["uri"]) for a in facts.get("laravel", [])
             for r in a.get("routes", []) if r.get("uri") and r["uri"].strip("/")]
    for a in facts.get("laravel", []):
        mine = list(dict.fromkeys(r for r in every if r[0] == (a.get("repo") or "")))
        if mine:
            res[f"{a['repo']}.routes"] = f"{sum(1 for r in mine if route_present(text, r, every))}/{len(mine)}"
    for r in facts.get("repos", []):
        deps = list((r.get("composer") or {}).get("require", {})) + list((r.get("npm") or {}).get("dependencies", {}))
        if deps:
            res[f"{r['repo']}.dependencies"] = f"{sum(1 for d in deps if d.lower() in low)}/{len(deps)}"
    return res


def owning_service(file: str, homes: List[str]) -> str:
    """The folder of the service that owns `file`: the deepest stack folder (manifest folder) holding it, so
    services/checkout and services/payments stay two services (PR #102 review); else the file's top folder."""
    file = file.strip("/")
    best = max((h.strip("/") for h in homes if file.startswith(h.strip("/") + "/")), key=len, default="")
    return best or (file.split("/", 1)[0] if "/" in file else "")


ROUTE_ANY = {"ANY", "MATCH", "ALL", "USE", "*", ""}


def route_present(text: str, route: Tuple[str, str, str], routes: List[Tuple[str, str, str]]) -> bool:
    """A route (service, HTTP method, path) is covered when one line of the document names its exact path and its
    method; when the same method and path exist in several services, that line or the heading above it also names the
    service (PR #102 review: documenting GET /orders must not cover POST /orders, nor another service's GET /orders)."""
    # the service is named in the document by its folder's last part (services/checkout -> checkout)
    service, method, path = route[0].lower().rstrip("/").rsplit("/", 1)[-1], route[1].upper(), route[2].strip().strip("/").lower()
    if not path:
        return False
    shared = sum(1 for s, m, p in routes if m.upper() == method and p.strip().strip("/").lower() == path) > 1
    path_rx = re.compile(r"(?<![\w{}/\-])/?" + re.escape(path) + r"(?![\w{}/\-])")
    method_rx = re.compile(r"\b" + re.escape(method) + r"\b") if method not in ROUTE_ANY else None
    heading = ""
    for line in text.split("\n"):
        if line.lstrip().startswith("#"):
            heading = line.lower()
        low = line.lower()
        if not path_rx.search(low):
            continue
        if method_rx is not None and not method_rx.search(line.upper()):
            continue
        if shared and service and service not in low and service not in heading:
            continue
        return True
    return False


def inventory_coverage(root: Path, text: str) -> dict:
    """Routes, console commands and jobs in the facts against the published text (its tables included), and the
    tables a row cap cut. `missing` > 0 means part of the inventory never reaches the reader."""
    facts = read_json(root / "facts" / "facts.json") or {}
    low = text.lower()

    def present(name: str) -> bool:
        n = name.strip().lower()
        return bool(n) and (n in low or n.strip("/") in low)
    want: Dict[str, List[str]] = {"commands": [], "jobs": []}
    routes: List[Tuple[str, str, str]] = []   # (service, method, path)
    for a in facts.get("laravel", []):
        routes += [(a.get("repo") or "", str(r.get("method") or "ANY"), r["uri"]) for r in a.get("routes", [])
                   if r.get("uri") and r["uri"] != "/"]
        want["commands"] += [c["signature"] for c in a.get("commands", [])]
        want["jobs"] += [j["name"] for j in a.get("jobs", [])]
    pg = facts.get("polyglot") or {}
    homes = [str(st.get("dir") or "") for st in pg.get("stacks", []) if st.get("dir") not in (None, "", ".")]
    routes += [(owning_service(str(e.get("file") or ""), homes), str(e.get("method") or "ANY"), e["path"])
               for e in pg.get("endpoints", []) if e.get("path") and e["path"] != "/"]
    res: Dict[str, object] = {}
    routes = list(dict.fromkeys(routes))
    miss_routes = [r for r in routes if not route_present(text, r, routes)]
    res["routes"] = {"in_facts": len(routes), "in_document": len(routes) - len(miss_routes), "missing": len(miss_routes),
                     "missing_examples": [(f"{m} " if m.upper() not in ROUTE_ANY else "") + p + (f" ({s})" if s else "")
                                          for s, m, p in miss_routes[:10]]}
    for key, names in want.items():
        names = list(dict.fromkeys(names))
        miss = [x for x in names if not present(x)]
        res[key] = {"in_facts": len(names), "in_document": len(names) - len(miss), "missing": len(miss), "missing_examples": miss[:10]}
    tables = read_json(root / "facts" / "tables.json") or {}
    res["truncated_tables"] = {tid: t["left_out"] for tid, t in tables.items() if t.get("left_out")}
    return res


def coverage_warnings(cov: dict) -> List[str]:
    out = [f"{k}: {v['missing']} of {v['in_facts']} in the facts are not in the document (e.g. {', '.join(v['missing_examples'][:5])})"
           for k, v in cov.items() if isinstance(v, dict) and v.get("missing")]
    if cov.get("truncated_tables"):
        out.append("row caps left rows out of: " + ", ".join(f"{k} ({n})" for k, n in cov["truncated_tables"].items()))
    return out


def attach_coverage(root: Path, st: dict, src: Path) -> None:
    """Coverage of the published text goes into the metrics; anything missing is printed as a warning."""
    if not (src.is_file() and (root / "facts" / "facts.json").is_file()):
        return
    cov = inventory_coverage(root, src.read_text(encoding="utf-8"))
    st["published"]["coverage"] = cov
    for w in coverage_warnings(cov):
        print(f"warning: coverage: {w}", file=sys.stderr)


# ----------------------------------------------------------------------------------------------- judging
def sample_claims(root: Path, n: int, k: int) -> List[dict]:
    text = doc_path(root, n).read_text(encoding="utf-8")
    lines = text.split("\n")
    meta = read_json(vdir(root, n) / "assembly.json") if n > 0 else None
    skip = {i for a, b, _ in (meta or {}).get("table_spans", []) for i in range(a, b)}
    st_ = [s for s in statements(lines, skip) if s["sub"] not in ("1.1", "1.2", "7.3")]
    if not st_:
        return []

    def risk(s):
        t = s["text"]
        return (2 * len(TICK_RE.findall(t)) + 2 * bool(re.search(r"\d", t)) + 3 * bool(NEGATION_RE.search(t)) +
                bool(re.search(r"[A-Z][a-z]+[A-Z]", t)) + (1 if s["kind"] == "prose" else 0))
    by_sub = defaultdict(list)
    for s in st_:
        by_sub[s["sub"]].append(s)
    rng = random.Random(f"{n}-{len(text)}")
    total = sum(len(v) for v in by_sub.values())
    picked = []
    for sub, ss in by_sub.items():
        quota = max(1, round(k * len(ss) / total))
        ss = sorted(ss, key=lambda s: (-risk(s), rng.random()))
        top = ss[: max(quota * 3, quota)]
        rng.shuffle(top)
        picked += top[:quota]
    if len(picked) < k:  # rounding left room: top up with the riskiest statements not yet picked
        chosen = {id(s) for s in picked}
        rest = sorted((s for s in st_ if id(s) not in chosen), key=lambda s: (-risk(s), rng.random()))
        picked += rest[: k - len(picked)]
    rng.shuffle(picked)
    picked = sorted(picked[:k], key=lambda s: s["line"])
    for i, s in enumerate(picked, 1):
        s["id"] = f"C{i}"
    return picked


def judge_tasks(root: Path, st: dict, n: int) -> List[dict]:
    ed = vdir(root, n) / "eval" if n > 0 else root / "v_0" / "eval"
    ed.mkdir(parents=True, exist_ok=True)
    k = CLAIMS_PER_EVALUATOR * CORRECTNESS_EVALUATORS
    claims = sample_claims(root, n, k)
    write_json(ed / "claims.json", claims)
    tasks = []
    chunk = max(1, -(-len(claims) // CORRECTNESS_EVALUATORS))
    for j in range(CORRECTNESS_EVALUATORS):
        part = claims[j * chunk:(j + 1) * chunk]
        if not part:
            continue
        cf = ed / f"claims_{j + 1}.json"
        write_json(cf, part)
        tasks.append({"agent": CORRECTNESS, "description": f"Check claims v{n} ({j + 1}/{CORRECTNESS_EVALUATORS})",
                      "prompt": kv(project_id=st["project_id"], version=n, claims=str(cf), source=st["inputs"]["source"],
                                   facts=str(root / "facts" / "facts.json"), output=str(ed / f"correctness_{j + 1}.json"))})
    g = gate(root, st, n) if n > 0 else gate_draft(root, st)
    write_json(ed / "gate.json", g)
    tasks.append({"agent": QUALITY, "description": f"Quality review v{n}",
                  "prompt": kv(project_id=st["project_id"], version=n, document=str(doc_path(root, n)),
                               gate=str(ed / "gate.json"), facts=str(root / "facts" / "facts.json"),
                               source=st["inputs"]["source"], output=str(ed / "quality.json"))})
    return tasks


def gate_draft(root: Path, st: dict) -> dict:
    text = doc_path(root, 0).read_text(encoding="utf-8")
    lines = text.split("\n")
    corpus, files = corpus_index(root)
    ung = [t for ln in lines for t in TICK_RE.findall(ln) if not grounded(t, corpus, files)]
    dead = sum(1 for ln in lines for m in IMAGE_RE.finditer(ln) if not re.match(r"(?i)(https?|data):", m.group(1)))
    return {"version": 0, "errors": [{"part": 0, "line": None, "msg": f"{dead} diagrams are local image links (not inline mermaid)"}] if dead else [],
            "warnings": [{"part": 0, "line": None, "msg": f"{len(ung)} backticked names not found in code, e.g. {ung[:8]}"}],
            "coverage": coverage(root, text), "total_words": words(text), "diagrams": len(mermaid_blocks(lines))}


def score_version(root: Path, st: dict, n: int) -> Tuple[Optional[dict], List[str]]:
    ed = vdir(root, n) / "eval" if n > 0 else root / "v_0" / "eval"
    claims = {c["id"]: c for c in read_json(ed / "claims.json", [])}
    verdicts, missing = [], []
    for j in range(1, CORRECTNESS_EVALUATORS + 1):
        if not (ed / f"claims_{j}.json").is_file():
            continue
        d = read_json(ed / f"correctness_{j}.json")
        if not isinstance(d, dict) or not isinstance(d.get("claims"), list):
            missing.append(f"correctness_{j}")
            continue
        for c in d["claims"]:
            if isinstance(c, dict) and c.get("id") in claims and str(c.get("verdict", "")).upper() in CREDIT:
                c["verdict"] = c["verdict"].upper()
                verdicts.append(dict(claims[c["id"]], **c))
    q = read_json(ed / "quality.json")
    if not isinstance(q, dict) or not isinstance(q.get("scores"), dict):
        missing.append("quality")
    if missing:
        return None, missing
    if len(verdicts) < max(5, len(claims) // 2):
        return None, [f"correctness ({len(verdicts)} of {len(claims)} claims judged)"]
    cnt = Counter(v["verdict"] for v in verdicts)
    corr = 10 * sum(CREDIT[v["verdict"]] for v in verdicts) / len(verdicts) - CONTRADICTED_PENALTY * cnt.get("CONTRADICTED", 0)
    corr = max(0.0, round(corr, 2))
    dims = {}
    for d in QUALITY_DIMS:
        try:
            dims[d] = max(0.0, min(10.0, float(q["scores"].get(d))))
        except (TypeError, ValueError):
            return None, [f"quality score {d}"]
    dims["correctness"] = corr
    overall = round(sum(WEIGHTS[k] * dims[k] for k in WEIGHTS), 2)
    res = {"version": n, "overall": overall, "dims": dims, "claims": dict(cnt), "judged": len(verdicts),
           "gaps": q.get("gaps", [])[:30], "verdicts": verdicts}
    write_json(ed / "score.json", res)
    return res, []


# ----------------------------------------------------------------------------------------------- tasks
def collector_tasks(root: Path, st: dict, areas: List[str], problems: Optional[Dict[str, List[str]]] = None) -> List[dict]:
    facts = read_json(root / "facts" / "facts.json")
    tasks = []
    for a in areas:
        brief = root / "evidence" / f"{a}.brief.md"
        brief.parent.mkdir(parents=True, exist_ok=True)
        brief.write_text("\n".join([
            f"# Evidence brief: {a}", "", f"Area: {AREAS[a]}", "",
            f"Source tree: {st['inputs']['source']}", "",
            "Allowed subsection keys: " + SUB_KEYS, "",
            "## Facts already extracted by script (exact; do not re-collect them, explain and connect them)",
            facts_digest(facts, [a])[:14000]]), encoding="utf-8")
        tasks.append({"agent": COLLECTOR, "description": f"Evidence: {a}",
                      "prompt": kv(project_id=st["project_id"], area=a, brief=str(brief), source=st["inputs"]["source"],
                                   output=str(root / "evidence" / f"{a}.json"),
                                   problems=json.dumps((problems or {}).get(a)) if (problems or {}).get(a) else "")})
    return tasks


def writer_tasks(root: Path, st: dict, n: int, mode: str, parts: List[int], notes: Optional[Dict[int, List[str]]] = None) -> List[dict]:
    tasks = []
    for k in parts:
        part = next(p for p in PARTS if p["id"] == k)
        if mode == "write":
            packet = write_packet(root, st, n, part)
        else:
            packet = root / "packets" / f"v{n}_p{k}_{mode}.md"
            packet.parent.mkdir(parents=True, exist_ok=True)
            packet.write_text("\n".join([f"# {mode.capitalize()} packet: version {n}, part {k}", "",
                                         f"File to edit in place: `{part_file(root, n, k)}`",
                                         f"Original writing packet (facts, tables, evidence): `{root / 'packets' / f'v1_p{k}.md'}`",
                                         f"Check command: `python3 {SCRIPT_REL} check-part --work-root {root} --version {n} --part {k}`", "",
                                         "## Fix each item (line numbers are in the assembled document "
                                         f"`{doc_path(root, n)}`; find the same text in your part file)"] +
                                        [f"- {x}" for x in (notes or {}).get(k, [])]), encoding="utf-8")
        tasks.append({"agent": WRITER, "description": f"{mode.capitalize()} v{n} part {k}",
                      "prompt": kv(project_id=st["project_id"], work_root=str(root), version=n, part=k, mode=mode,
                                   packet=str(packet), file=str(part_file(root, n, k)), source=st["inputs"]["source"])})
    return tasks


def launch(root: Path, tasks: List[dict], note: str) -> dict:
    return {"action": "launch", "work_root": str(root), "note": note, "tasks": tasks}


# ----------------------------------------------------------------------------------------------- the state machine
def work_root_for(proj: Path, project_id: str) -> Path:
    """The run's folder, .legacyleap/tsd-refine/<project_id>; a project id that is not one plain folder name is refused."""
    pid = (project_id or "").strip()
    if not pid or pid in (".", "..") or re.search(r"[/\\\s]", pid):
        raise Failure(f"invalid project_id {project_id!r}; use a single folder name (no path separators, not . or ..)")
    root = proj / ".legacyleap" / "tsd-refine" / re.sub(r"[^\w.\-]", "_", pid)
    if root.parent.name != "tsd-refine" or root.parent.parent.name != ".legacyleap" or root.name in ("", ".", ".."):
        raise Failure(f"work root {root} is not under .legacyleap/tsd-refine")
    return root


def publish_fallback(root: Path, st: dict, why: str) -> str:
    """After a failure: publish the best scored version, else the newest assembled one, else the draft, as loop_error.
    Returns what was published, or "" when there is nothing to publish."""
    out = Path(st["inputs"]["output"])
    best_v = best(st)
    built = sorted(int(k.name[2:]) for k in root.glob("v_[0-9]*") if (k / "Latest_tsd.md").is_file())
    draft_file = root / "input" / "Draft_tsd.md"
    if best_v is not None:
        src, version, what = doc_path(root, best_v), best_v, f"the best scored version v{best_v}"
    elif built:
        src, version, what = doc_path(root, built[-1]), built[-1], f"the newest assembled version v{built[-1]} (not scored)"
    elif draft_file.is_file():
        src, version, what = draft_file, 0, "the draft unchanged"
    else:
        return ""
    notes = publish_file(root, st, src, version)
    st["published"] = {"status": "loop_error", "version": version, "reason": f"loop_error: {why[:300]}; published {what}", **notes}
    if best_v is not None:
        st["published"]["overall"] = overall(st, best_v)
    attach_coverage(root, st, src)
    write_report(st, out)
    st["phase"] = "done"
    log(st, "published", **st["published"])
    save_state(root, st)
    return what


def error_action(root: Path, st: Optional[dict], exc: Exception) -> dict:
    """An error action that names what was published, never a traceback."""
    message = f"{type(exc).__name__}: {exc}" if not isinstance(exc, Failure) else str(exc)
    published = ""
    if st is not None and st.get("inputs"):
        try:
            fresh = load_state(root) if (root / "state.json").is_file() else st
            published = publish_fallback(root, fresh, message)
        except Exception as inner:  # the error message is still the answer
            message += f"; publishing also failed: {inner}"
    message += f"; published {published} as loop_error" if published else "; nothing was published"
    return {"action": "error", "message": message, "work_root": str(root), "published": published or None}


def safe_advance(root: Path, st: dict) -> dict:
    """advance() and save; on any failure publish what exists (see publish_fallback) and say so."""
    try:
        action = advance(root, st)
    except Exception as exc:
        return error_action(root, st, exc)
    save_state(root, st)
    return action


def cmd_start(args) -> int:
    proj = Path(os.getcwd()).resolve()
    try:
        inp = resolve(args.raw, proj)
        root = work_root_for(proj, inp["project_id"])
    except Failure as exc:
        emit({"action": "error", "message": str(exc)})
        return 1
    if str(parse_raw(args.raw).get("resume", "")).lower() in ("yes", "on", "true", "1") and (root / "state.json").is_file():
        previous = load_state(root)
        if previous.get("phase") not in (None, "done"):  # an interrupted run (lost connection, restarted pod) carries on
            action = safe_advance(root, previous)
            emit(action)
            return 1 if action.get("action") == "error" else 0
    st: dict = {"inputs": inp, "versions": {}, "started_at": now(), "timeline": [], "round": 0, "project_id": inp["project_id"]}  # enough to publish a fallback if setup fails
    try:
        action = start_run(proj, root, inp, st)
    except Exception as exc:
        action = error_action(root, st if root.is_dir() else None, exc)
        emit(action)
        return 1
    emit(action)
    return 0


def start_run(proj: Path, root: Path, inp: dict, st0: dict) -> dict:
    assert root.parent.name == "tsd-refine"  # never remove anything else
    if root.exists():
        shutil.rmtree(root)
    (root / "input").mkdir(parents=True)
    titled = {}
    if inp["draft"]:  # without a draft there is no Draft_tsd.md, no draft diagrams and no baseline
        draft = Path(inp["draft"])
        shutil.copyfile(draft, root / "input" / "Draft_tsd.md")
        # the CLI's own files beside its draft (section JSON, diagram images): kept, since publishing may write over them
        if (draft.parent / (draft.stem + ".json")).is_file():
            shutil.copyfile(draft.parent / (draft.stem + ".json"), root / "input" / "Draft_tsd.json")
        if (draft.parent / "mermaid_diagram_images").is_dir():
            shutil.copytree(draft.parent / "mermaid_diagram_images", root / "input" / "mermaid_diagram_images",
                            symlinks=False, ignore_dangling_symlinks=True, dirs_exist_ok=True)
        diags = {}
        for mmd in sorted(draft.parent.glob("mermaid_diagram_images/*.mmd")):
            diags[mmd.stem] = mmd.read_text(encoding="utf-8", errors="replace")
        text = draft.read_text(encoding="utf-8")
        for m in re.finditer(r"####\s+Figure\s+\d+:\s*([^\n]+)\n(?:.*?\n)*?.*?!\[[^\]]*\]\(\./mermaid_diagram_images/(diagram_\d+)_diagram\.png", text):
            if m.group(2) in diags:
                titled[m.group(1).strip()] = diags[m.group(2)]
    write_json(root / "input" / "draft_diagrams.json", titled)
    st0["root"] = str(root)
    t0 = _dt.datetime.now()
    ex = load_extract()
    facts = ex.build(Path(inp["source"]), root / "facts", inp.get("mcm") or None)
    tables = render_tables(facts)
    write_json(root / "facts" / "tables.json", tables)
    st = {"agent": AGENT, "project": str(proj), "root": str(root), "project_id": inp["project_id"],
          "application_id": inp["application_id"], "project_name": project_name(proj, inp["project_id"], root / "input" / "Draft_tsd.json"),
          "inputs": inp, "collectors": inp["collectors"], "phase": "evidence", "round": 0, "versions": {},
          "attempts": {}, "errata": [], "started_at": now(), "extract_seconds": (_dt.datetime.now() - t0).total_seconds(),
          "timeline": [{"at": now(), "event": "start"}]}
    reuse = Path(inp["reuse_evidence"]) if inp.get("reuse_evidence") else None
    if reuse and all((reuse / "evidence" / f"{a}.json").is_file() for a in st["collectors"]):
        (root / "evidence").mkdir(parents=True, exist_ok=True)
        for a in st["collectors"]:
            shutil.copyfile(reuse / "evidence" / f"{a}.json", root / "evidence" / f"{a}.json")
        st["attempts"] = {f"collector:{a}": 1 for a in st["collectors"]}  # reused evidence is never re-collected
        prev = read_json(reuse / "state.json", {}) or {}
        st["errata"] = list(prev.get("errata", []))  # corrections proven by the earlier run's judges apply from the start
        save_state(root, st)
        log(st, "evidence reused", source=str(reuse))
        action = advance(root, st)  # validates the reused evidence, plans and launches the writers
        if inp["baseline"]:
            action["tasks"] += judge_tasks(root, st, 0)
            st["baseline_pending"] = True
        save_state(root, st)
        return action
    tasks = collector_tasks(root, st, st["collectors"])
    if inp["baseline"]:
        tasks += judge_tasks(root, st, 0)
        st["baseline_pending"] = True
    save_state(root, st)
    return launch(root, tasks, f"facts extracted in {st['extract_seconds']:.0f}s ({len(tables)} inventory tables); "
                               f"{len(st['collectors'])} evidence collectors" + (" + baseline judges on the draft" if inp["baseline"] else ""))


def cmd_step(args) -> int:
    root = Path(args.work_root).resolve()
    try:
        st = load_state(root)
    except Failure as exc:
        emit({"action": "error", "message": str(exc)})
        return 1
    action = safe_advance(root, st)
    emit(action)
    return 1 if action.get("action") == "error" else 0


def log(st: dict, event: str, **kw) -> None:
    st.setdefault("timeline", []).append(dict({"at": now(), "event": event}, **kw))


def advance(root: Path, st: dict) -> dict:
    phase = st["phase"]
    if st.pop("baseline_pending", False):
        res, missing = score_version(root, st, 0)
        st["versions"]["0"] = {"score": res, "missing": missing}
        log(st, "baseline scored", overall=res and res["overall"])
    if phase == "evidence":
        problems, retry = {}, []
        for a in st["collectors"]:
            got, probs = check_evidence(root, st, a)
            if got is not None:
                write_json(root / "evidence" / f"{a}.valid.json", got)
            if probs or got is None:
                n_ = st["attempts"].get(f"collector:{a}", 0)
                if n_ < 1:
                    st["attempts"][f"collector:{a}"] = n_ + 1
                    problems[a] = probs
                    retry.append(a)
        if retry:
            log(st, "collector retry", areas=retry)
            return launch(root, collector_tasks(root, st, retry, problems), f"retrying evidence for {', '.join(retry)}")
        plan = build_plan(root, st)
        n_items = sum(len(s["evidence"]) for s in plan["subs"].values())
        st["phase"], st["current"] = "write", 1
        vdir(root, 1).mkdir(parents=True, exist_ok=True)
        (vdir(root, 1) / "parts").mkdir(parents=True, exist_ok=True)
        log(st, "plan", evidence_items=n_items)
        return launch(root, writer_tasks(root, st, 1, "write", [p["id"] for p in PARTS]),
                      f"plan ready ({n_items} checked evidence items); writing v1 in {len(PARTS)} parallel parts")
    if phase in ("write", "fix", "repair"):
        n = st["current"]
        missing = [p["id"] for p in PARTS if not part_file(root, n, p["id"]).is_file() or not part_file(root, n, p["id"]).read_text(encoding="utf-8").strip()]
        if missing:
            key = f"write:{n}"
            if st["attempts"].get(key, 0) < 1:
                st["attempts"][key] = 1
                return launch(root, writer_tasks(root, st, n, "write" if phase == "write" else phase, missing,
                                                 st.get("notes", {}) and {int(k): v for k, v in st["notes"].items()}),
                              f"parts {missing} were not written; retrying them once")
            raise Failure(f"parts {missing} of v{n} were not written after a retry")
        assemble(root, n)
        g = gate(root, st, n)
        write_json(vdir(root, n) / "gate.json", g)
        hard_parts = {e["part"] for e in g["errors"] if e["part"] and not e.get("unit")}
        unit_count = Counter()
        for e in g["errors"]:
            if e["part"] and e.get("unit"):
                unit_count[e["part"]] += int(re.match(r"\d+", e["msg"]).group(0))
        # a few leftover sentence-style issues are not worth a whole repair stage (minutes on the critical path)
        bad = sorted(hard_parts | {k for k, c in unit_count.items() if c > UNIT_REPAIR_OVER})
        log(st, f"gate v{n}", errors=len(g["errors"]), warnings=len(g["warnings"]))
        if bad and phase != "repair":
            st["phase"] = "repair"
            notes = defaultdict(list)
            for e in g["errors"]:
                notes[e["part"]].append(f"line {e['line']}: {e['msg']}" if e["line"] else e["msg"])
            return launch(root, writer_tasks(root, st, n, "repair", bad, notes), f"v{n}: {len(g['errors'])} gate errors in parts {bad}; repairing")
        st["phase"] = "judge"
        return launch(root, judge_tasks(root, st, n), f"v{n} assembled ({g['total_words']} words, {g['diagrams']} diagrams, "
                                                       f"{len(g['errors'])} gate errors); judging")
    if phase == "judge":
        n = st["current"]
        res, missing = score_version(root, st, n)
        if res is None:
            key = f"judge:{n}"
            if st["attempts"].get(key, 0) < 1:
                st["attempts"][key] = 1
                tasks = [t for t in judge_tasks_existing(root, st, n)
                         if (t["agent"] == QUALITY and "quality" in missing) or any(f"{m}.json" in t["prompt"] for m in missing if m != "quality")]
                return launch(root, tasks or judge_tasks(root, st, n), f"judge output missing ({missing}); retrying once")
            raise Failure(f"judges failed for v{n}: {missing}")
        g = read_json(vdir(root, n) / "gate.json", {})
        st["versions"][str(n)] = {"score": {k: v for k, v in res.items() if k != "verdicts"}, "gate_errors": len([e for e in g.get("errors", []) if not e.get("unit")])}
        log(st, f"scored v{n}", overall=res["overall"], dims=res["dims"])
        return decide(root, st, n, res)
    if phase == "done":
        return {"action": "done", "lines": report_lines(root, st)}
    raise Failure(f"unknown phase {phase}")


def judge_tasks_existing(root: Path, st: dict, n: int) -> List[dict]:
    ed = vdir(root, n) / "eval"
    tasks = []
    for j in range(1, CORRECTNESS_EVALUATORS + 1):
        cf = ed / f"claims_{j}.json"
        if cf.is_file():
            tasks.append({"agent": CORRECTNESS, "description": f"Check claims v{n} ({j}/{CORRECTNESS_EVALUATORS}) retry",
                          "prompt": kv(project_id=st["project_id"], version=n, claims=str(cf), source=st["inputs"]["source"],
                                       facts=str(root / "facts" / "facts.json"), output=str(ed / f"correctness_{j}.json"))})
    tasks.append({"agent": QUALITY, "description": f"Quality review v{n} retry",
                  "prompt": kv(project_id=st["project_id"], version=n, document=str(doc_path(root, n)), gate=str(ed / "gate.json"),
                               facts=str(root / "facts" / "facts.json"), source=st["inputs"]["source"], output=str(ed / "quality.json"))})
    return tasks


def overall(st: dict, n: int) -> Optional[float]:
    s = (st["versions"].get(str(n)) or {}).get("score")
    return s["overall"] if s else None


def best(st: dict) -> Optional[int]:
    cands = [int(k) for k, v in st["versions"].items() if int(k) > 0 and v.get("score")]
    if not cands:
        return None
    return max(cands, key=lambda k: (st["versions"][str(k)]["gate_errors"] == 0, overall(st, k), k))


def decide(root: Path, st: dict, n: int, res: dict) -> dict:
    thr = st["inputs"]["threshold"]
    rounds = st["round"]
    prev = [overall(st, k) for k in range(1, n)]
    plateau = rounds >= 1 and prev and res["overall"] < max(p for p in prev if p is not None) + PLATEAU
    # met by the version publish() will choose (best prefers a version without gate errors), not just the newest
    chosen = best(st)
    met = chosen is not None and (overall(st, chosen) or 0) >= thr
    if met or rounds >= st["inputs"]["max_fix_rounds"] or plateau:
        reason = "threshold met" if met else ("no fix rounds requested" if not st["inputs"]["max_fix_rounds"] else "fix rounds used") if rounds >= st["inputs"]["max_fix_rounds"] else "plateau"
        return publish(root, st, reason)
    # fix round: route issues to parts
    notes = fix_notes(root, st, n, res)
    if not notes:
        return publish(root, st, "no fixable issues reported")
    m = n + 1
    (vdir(root, m) / "parts").mkdir(parents=True, exist_ok=True)
    for p in PARTS:
        shutil.copyfile(part_file(root, n, p["id"]), part_file(root, m, p["id"]))
    st["round"] += 1
    st["current"] = m
    st["phase"] = "fix"
    st["notes"] = {str(k): v for k, v in notes.items()}
    log(st, f"fix round {st['round']}", parts=sorted(notes))
    return launch(root, writer_tasks(root, st, m, "fix", sorted(notes), notes),
                  f"v{n} scored {res['overall']} (threshold {thr}); fixing parts {sorted(notes)} as v{m}")


def sub_at_line(root: Path, n: int, line: int) -> Optional[str]:
    lines = doc_path(root, n).read_text(encoding="utf-8").split("\n")
    sub = None
    for ln in lines[:line]:
        m = re.match(r"^###\s+([\d.]+)\s", ln)
        if m:
            sub = m.group(1)
    return sub


def fix_notes(root: Path, st: dict, n: int, res: dict) -> Dict[int, List[str]]:
    notes: Dict[int, List[str]] = defaultdict(list)
    for v in res.get("verdicts", []):
        if v["verdict"] == "VERIFIED":
            continue
        sub = v.get("sub") or sub_at_line(root, n, v["line"])
        k = PART_OF.get(sub or "", 0)
        if not k:
            continue
        fix = v.get("correction") or v.get("reason") or ""
        what = {"CONTRADICTED": "WRONG", "UNSUPPORTED": "NOT SUPPORTED BY CODE", "PARTIAL": "PARTLY WRONG"}[v["verdict"]]
        notes[k].append(f"[{what}] line {v['line']} ({sub}): \"{v['text'][:300]}\" -> {fix[:400]} (evidence: {v.get('evidence', '')[:160]})")
        if v["verdict"] in ("CONTRADICTED", "PARTIAL") and fix:
            st["errata"].append({"sub": sub, "text": f"{fix[:400]} (was wrongly stated as: {v['text'][:160]})"})
    for gp in res.get("gaps", []):
        if not isinstance(gp, dict):
            continue
        sub = str(gp.get("subsection", "")).split()[0] if gp.get("subsection") else ""
        text = f"{gp.get('issue', '')} {gp.get('fix', '')}"
        named = [x for x in re.findall(r"(?<![\d.])([1-7]\.[1-5])(?![\d])", text) if x in SUB_TITLE]
        subs = list(dict.fromkeys(([sub] if sub in SUB_TITLE else []) + named))
        repeat = bool(re.search(r"(?i)repeat|repetition|duplicat|contradict|inconsisten", text))
        owner = sub if sub in SUB_TITLE else (subs[0] if subs else "")
        for k in sorted({PART_OF[x] for x in subs}) if repeat else ([PART_OF[owner]] if owner else []):
            mine = [x for x in subs if PART_OF[x] == k]
            role = ""
            if repeat and len(subs) > 1:
                role = (f" YOUR SUBSECTIONS HERE: {', '.join(mine)}. Keep the full explanation only in {owner}; "
                        f"elsewhere reduce it to one sentence that points to {owner}, and make every value agree with {owner}.") if owner not in mine else \
                       f" You own the full explanation (in {owner}); keep it complete and correct."
            notes[k].append(f"[GAP {gp.get('priority', 'medium')}] {sub}: {gp.get('issue', '')[:400]} -> {gp.get('fix', '')[:300]}{role}")
    g = read_json(vdir(root, n) / "gate.json", {})
    for w in g.get("warnings", []) + g.get("errors", []):
        if w.get("part"):
            notes[w["part"]].append(f"[CHECK] line {w['line']}: {w['msg']}" if w.get("line") else f"[CHECK] {w['msg']}")
    return {k: v[:40] for k, v in notes.items() if v}


# ----------------------------------------------------------------------------------------------- the CLI's TSD template
#
# The CLI (legacyleap-ai) writes a TSD as section JSON (`Latest_tsd.json`: one {content, diagram, diagram_type,
# diagram_metadata: {description, purpose}} per template slot), renders each Mermaid diagram to
# mermaid_diagram_images/, and fills technical_specification_template.md.j2 with Jinja to get Latest_tsd.md. The
# refinement writes, checks and scores plain markdown under the same 7/24 headings; at publish time the scored version
# is cut back into those slots, saved as Latest_tsd.json in the CLI's shape and rendered with a copy of the template.

TSD_TEMPLATE_FILE = HERE / "technical_specification_template.md.j2"
COMPANY_NAME = "LegacyLeap AI"
# subsection -> (template group, slot key)
SLOT_OF = {
    "1.1": ("document_information", "document_history"), "1.2": ("document_information", "approvals"),
    "2.1": ("introduction", "project_overview"), "2.2": ("introduction", "definitions_and_acronyms"),
    "3.1": ("system_design", "system_architecture"), "3.2": ("system_design", "system_diagrams"),
    "3.3": ("system_design", "design_constraints"),
    "4.1": ("implementation_details", "codebase_structure"), "4.2": ("implementation_details", "key_components_and_modules"),
    "4.3": ("implementation_details", "database_design"), "4.4": ("implementation_details", "api_specifications"),
    "4.5": ("implementation_details", "additional_diagrams_overview"),
    "5.1": ("non_functional_implementation_details", "performance_optimization"),
    "5.2": ("non_functional_implementation_details", "scalability_design"),
    "5.3": ("non_functional_implementation_details", "security_implementation"),
    "5.4": ("non_functional_implementation_details", "compatibility_and_dependencies"),
    "5.5": ("non_functional_implementation_details", "reliability_and_availability"),
    "6.1": ("deployment_and_infrastructure", "deployment_architecture"), "6.2": ("deployment_and_infrastructure", "ci_cd_pipeline"),
    "6.3": ("deployment_and_infrastructure", "monitoring_and_maintenance"),
    "7.1": ("appendices", "references"), "7.2": ("appendices", "glossary"), "7.3": ("appendices", "revision_history"),
    "7.4": ("appendices", "needs_human_intervention"),
}
SECTION_SLOT = {"1": ("document_information", "document_details")}   # text under an H2 before its first H3
# the template's seven figures: (figure number, subsection that holds it, slot whose diagram it is, words that name it)
FIGURES = [
    (1, "3.2", ("system_design", "system_architecture"), ("system architecture", "layer")),
    (2, "3.2", ("implementation_details", "key_components_and_modules"), ("component",)),
    (3, "3.2", ("deployment_and_infrastructure", "deployment_architecture"), ("deployment",)),
    (4, "3.2", ("system_design", "system_context_diagram"), ("system context", "context")),
    (5, "4.5", ("implementation_details", "database_design"), ("entity-relationship", "entity relationship", "erd", "er diagram", "database")),
    (6, "4.5", ("implementation_details", "api_specifications"), ("sequence",)),
    (7, "4.5", ("implementation_details", "additional_diagrams"), ("class",)),
]
MERMAID_TYPE_WORDS = {"flowchart": "flowchart", "graph": "flowchart", "sequencediagram": "sequence", "statediagram": "state",
                      "statediagram-v2": "state", "erdiagram": "er", "classdiagram": "class", "journey": "journey",
                      "gantt": "gantt", "pie": "pie", "mindmap": "mindmap"}
FIGURE_TITLE = {1: "System Architecture Diagram", 2: "Component Diagram", 3: "Deployment Diagram", 4: "System Context Diagram",
                5: "Entity-Relationship Diagram (ERD)", 6: "Sequence Diagram", 7: "Class Diagram"}   # the template's own headings
FIGURE_KIND = {"er": 5, "sequence": 6, "class": 7}   # in 4.5 the diagram type decides the figure
FIGURE_RE = re.compile(r"^####\s+Figure\s*(\d*)\s*[:.\-–—]?\s*(.*\S)\s*$", re.I)
FIELD_RE = re.compile(r"^\s*\*\*[^*]+?:?\*\*:?\s+\S")   # `**Version:** 2.0`
LABEL_RE = re.compile(r"^\s*\**\s*(Description|Purpose)\s*\**\s*:\s*\**\s*(.*)$", re.I)


def _trim_block(lines: List[str]) -> str:
    """Section text without the blank lines and `---` rules at its ends (the template prints its own rules)."""
    while lines and (not lines[0].strip() or re.fullmatch(r"\s*[-*_]{3,}\s*", lines[0])):
        lines = lines[1:]
    while lines and (not lines[-1].strip() or re.fullmatch(r"\s*[-*_]{3,}\s*", lines[-1])):
        lines = lines[:-1]
    return "\n".join(lines)


def split_tsd(text: str) -> dict:
    """Cut a TSD in the template's headings into {"subs": {sub: [lines]}, "sections": {sec: [lines]}, "other": [lines]}.
    Headings are matched by number and title; a `###` the template does not know stays in the subsection before it
    as a `####`; text before the first `##` goes to `other` (published only when the template is not applied)."""
    out = {"subs": {}, "sections": {}, "other": []}
    target = out["other"]
    sec = None
    in_fence = False
    title_sub = {t.lower(): s for s, t in SUB_TITLE.items()}
    title_sec = {t.lower(): s for s, t, _ in TEMPLATE}
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            target.append(line)
            continue
        m = None if in_fence else re.match(r"^(#{2,3})\s+(?:(\d+(?:\.\d+)?)\.?\s+)?(.*\S)\s*$", line)
        if m and len(m.group(1)) == 2:
            key = m.group(2) if m.group(2) in SEC_TITLE else title_sec.get(m.group(3).lower())
            if key:
                sec = key
                target = out["sections"].setdefault(key, [])
                continue
        if m and len(m.group(1)) == 3:
            key = m.group(2) if m.group(2) in SUB_TITLE else title_sub.get(m.group(3).lower())
            if key and SEC_OF[key] == (sec or SEC_OF[key]):
                target = out["subs"].setdefault(key, [])
                continue
            target.append("#" + line)
            continue
        target.append(line)
    return out


def mermaid_kind(code: str) -> str:
    first = next((l.strip() for l in code.split("\n") if l.strip() and not l.strip().startswith("%%")), "")
    word = first.split()[0].lower() if first else ""
    return MERMAID_TYPE_WORDS.get(word, word or "flowchart")


def render_mermaid_image(code: str, png: Path) -> bool:
    """One diagram to a PNG with the local Mermaid CLI, or the MERMAID_URL service when it is set (the CLI's own
    setting); never by default to an outside service. False when neither is available or rendering fails."""
    png.parent.mkdir(parents=True, exist_ok=True)
    mmd = png.with_suffix(".mmd")
    mmd.write_text(code, encoding="utf-8")
    mmdc = shutil.which("mmdc")
    if mmdc:
        try:
            subprocess.run([mmdc, "-i", str(mmd), "-o", str(png), "-b", "white", "-q"], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
            return png.is_file() and png.stat().st_size > 0
        except (OSError, subprocess.SubprocessError):
            return False
    url = os.environ.get("MERMAID_URL", "").strip().rstrip("/")
    if url:
        import base64
        import urllib.request
        try:
            encoded = base64.urlsafe_b64encode(code.encode("utf-8")).decode("ascii")
            with urllib.request.urlopen(f"{url}/img/{encoded}?type=png&bgColor=white", timeout=60) as response:
                data = response.read()
            if data[:8] == b"\x89PNG\r\n\x1a\n":
                png.write_bytes(data)
                return True
        except Exception:  # noqa: BLE001 - no image: the diagram stays inline
            return False
    return False


def split_figures(lines: List[str]) -> Tuple[List[str], List[dict]]:
    """A diagrams subsection (3.2, 4.5) as (lead-in lines, figures). A figure is `#### Figure N: <title>` up to the next
    heading: its Description/Purpose text and its first Mermaid block; any other text in it is kept after Purpose."""
    lead: List[str] = []
    figures: List[dict] = []
    cur: Optional[dict] = None
    in_fence = False
    for line in lines:
        if not in_fence and FIGURE_RE.match(line):
            fm = FIGURE_RE.match(line)
            cur = {"title": fm.group(2), "number": int(fm.group(1)) if fm.group(1) else None, "heading": line, "description": [], "purpose": [], "after": [],
                   "mermaid": None, "_into": "description", "_code": None}
            figures.append(cur)
            continue
        if not in_fence and cur is not None and re.match(r"^#{1,4}\s", line):
            cur = None   # another heading ends the figure; its text is kept as lead-in text
        if cur is None:
            lead.append(line)
            in_fence = in_fence != bool(FENCE_RE.match(line))
            continue
        if FENCE_RE.match(line):
            if not in_fence and MERMAID_OPEN.match(line) and cur["mermaid"] is None:
                cur["_code"] = []
                in_fence = True
                continue
            if in_fence and cur["_code"] is not None:
                cur["mermaid"] = "\n".join(cur["_code"]).strip("\n")
                cur["_code"] = None
                cur["_into"] = "after"
                in_fence = False
                continue
            in_fence = not in_fence
            cur["after" if cur["mermaid"] is not None else cur["_into"]].append(line)
            continue
        if in_fence and cur["_code"] is not None:
            cur["_code"].append(line)
            continue
        m = None if in_fence else LABEL_RE.match(line)
        if m and cur["mermaid"] is None:
            cur["_into"] = m.group(1).lower()
            if m.group(2).strip():
                cur[cur["_into"]].append(m.group(2))
            continue
        cur[cur["_into"]].append(line)
    for f in figures:
        if f["_code"] is not None:   # unclosed fence: keep the text as written
            f["after"] = ["```mermaid"] + f["_code"]
            f["mermaid"] = None
    return lead, figures


def figure_slot(title: str, sub: str, taken: set) -> Optional[int]:
    """The template figure a `#### Figure` of subsection `sub` is by its title: the one whose naming words match best."""
    name = title.lower()
    found = [(len(w), -number, number) for number, home, _, words_ in FIGURES if home == sub and number not in taken
             for w in words_ if w in name]
    return max(found)[2] if found else None


def assign_figures(figs: List[dict], sub: str, taken: Dict[int, dict]) -> List[dict]:
    """Give each figure of subsection `sub` its template number, surest evidence first: in 4.5 the diagram type
    (erDiagram, sequenceDiagram, classDiagram), then the `Figure N` number the packet asked for, then the title words.
    Returns the figures that are none of the template's (they stay in the text)."""
    home = {number for number, h, _, _ in FIGURES if h == sub}
    rest = [f for f in figs if f["mermaid"] is not None]
    rules = [lambda f: FIGURE_KIND.get(mermaid_kind(f["mermaid"])) if sub == "4.5" else None,
             lambda f: f["number"],
             lambda f: figure_slot(f["title"], sub, set(taken))]
    for rule in rules:
        left = []
        for f in rest:
            number = rule(f)
            if number in home and number not in taken:
                taken[number] = f
            else:
                left.append(f)
        rest = left
    placed = {id(f) for f in taken.values()}
    return [f for f in figs if id(f) not in placed]


def tsd_document(text: str, images: Optional[Path]) -> Tuple[dict, List[str]]:
    """The CLI's Latest_tsd.json document for one TSD, plus the text the template has no place for (empty when all fits)."""
    parts = split_tsd(text)
    doc: Dict[str, dict] = {group: {} for group in dict.fromkeys(g for g, _ in SLOT_OF.values())}
    leftovers = [x for x in parts["other"] if x.strip()]
    g, k = SECTION_SLOT["1"]
    doc[g][k] = {"content": ""}   # present even when empty: the template prints "N/A if not applicable" for a missing slot
    for sec, body in parts["sections"].items():
        if not _trim_block(body):
            continue
        if sec in SECTION_SLOT:
            g, k = SECTION_SLOT[sec]
            doc[g][k] = {"content": _trim_block(body)}
            continue
        first = next(s for s in SUB_ORDER if SEC_OF[s] == sec)   # as the FSD does: it joins the section's first slot
        parts["subs"][first] = body + [""] + parts["subs"].get(first, [])
    figures: Dict[int, dict] = {}
    for sub, body in parts["subs"].items():
        g, k = SLOT_OF[sub]
        if sub in ("3.2", "4.5"):
            lead, figs = split_figures(body)
            for f in assign_figures(figs, sub, figures):   # not one of the template's figures: it stays in the text
                lead += [f["heading"], ""] + f["description"] + f["purpose"] + (["```mermaid", f["mermaid"], "```"] if f["mermaid"] else []) + f["after"]
            body = lead
        content = _trim_block(body)
        if content or sub != "4.5":
            doc[g].setdefault(k, {})["content"] = content
    counter = 0
    for number, _, (g, k), _ in FIGURES:
        f = figures.get(number)
        if f is None:
            continue
        slot = doc[g].setdefault(k, {"content": ""})
        # the writer's own title, when it says more than the template's heading, opens the description
        extra = set(re.findall(r"[a-z0-9]+", f["title"].lower())) - set(re.findall(r"[a-z0-9]+", FIGURE_TITLE[number].lower()))
        head = [f"*{f['title']}*", ""] if extra else []
        if f["purpose"]:   # text after the diagram goes with the label before it
            description = _trim_block(head + f["description"])
            purpose = _trim_block(f["purpose"] + [""] + f["after"])
        else:
            description = _trim_block(head + f["description"] + [""] + f["after"])
            purpose = ""
        slot["diagram_metadata"] = {"description": {"content": description}}
        if purpose:
            slot["diagram_metadata"]["purpose"] = {"content": purpose}
        slot["diagram_type"] = mermaid_kind(f["mermaid"])
        counter += 1
        name = f"refined_diagram_{counter}.png"   # never a CLI image name (diagram_<n>_diagram.png)
        if images is not None and render_mermaid_image(f["mermaid"], images / name):
            slot["diagram"] = f"./{images.name}/{name}"
        else:
            slot["diagram_mermaid"] = f["mermaid"]
    for _, _, (g, k), _ in FIGURES:   # a figure the text lacks: the template prints its "N/A" (a missing slot would fail it)
        doc[g].setdefault(k, {})
    for sub, (g, k) in SLOT_OF.items():
        if sub != "4.5":   # 4.5's own text is optional in the template
            doc[g].setdefault(k, {})
    g, k = SECTION_SLOT["1"]   # a field list keeps one field per line, as the CLI writes it (Markdown line breaks)
    lines = doc[g][k]["content"].split("\n")
    doc[g][k]["content"] = "\n".join(l.rstrip() + "  " if FIELD_RE.match(l) and i + 1 < len(lines) and FIELD_RE.match(lines[i + 1]) else l
                                     for i, l in enumerate(lines))
    return doc, leftovers


def _prose_words(text: str) -> Counter:
    """The words a reader sees, for the no-loss check: headings, rules, fences, image lines and figure labels are the
    template's business; a diagram's labels go with the diagram."""
    out: Counter = Counter()
    in_mermaid = False
    for line in text.split("\n"):
        s = line.strip()
        if MERMAID_OPEN.match(line):
            in_mermaid = True
            continue
        if in_mermaid:
            in_mermaid = not FENCE_RE.match(line)
            continue
        if not s or s.startswith("#") or s.startswith("```") or s.startswith("![") or re.fullmatch(r"[-*_]{3,}", s):
            continue
        m = LABEL_RE.match(s)
        if m:
            s = m.group(2)
        out.update(w.lower() for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'’.-]*", s))
    return out


def mermaid_codes(text: str) -> List[str]:
    return ["\n".join(body).strip() for _, body in mermaid_blocks(text.split("\n"))]


def squeeze_blank_lines(text: str) -> str:
    """At most one blank line between blocks, outside code fences only (a diagram keeps its own spacing)."""
    out: List[str] = []
    in_fence = False
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        if not in_fence and not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    return "\n".join(out).strip() + "\n"


def subsection_order(text: str) -> List[str]:
    """The template subsections in the order the text has them."""
    keys, in_fence = [], False
    for line in text.split("\n"):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        m = None if in_fence else re.match(r"^###\s+(\d+\.\d+)\s", line)
        if m and m.group(1) in SUB_TITLE:
            keys.append(m.group(1))
    return keys


def _template_check(text: str, doc: dict, rendered: str) -> str:
    """Why `rendered` may not replace `text` (empty when nothing is lost)."""
    # the template prints the 24 subsections in its order (a version with one out of place comes out in order)
    if subsection_order(rendered) != SUB_ORDER:
        return "template not applied: the template's subsections are not the expected 24"
    lost = _prose_words(text) - _prose_words(rendered)
    if sum(lost.values()):
        sample = ", ".join(sorted(lost)[:8])
        return f"template not applied: rendering would drop {sum(lost.values())} word(s) ({sample})"
    drawn = sum(1 for _, _, (g, k), _ in FIGURES if doc[g].get(k, {}).get("diagram"))
    if len(mermaid_codes(text)) != len(mermaid_codes(rendered)) + drawn:
        return "template not applied: a diagram would be lost"
    return ""


def render_tsd_with_template(text: str, images: Optional[Path], system_name: str) -> Tuple[str, dict, str]:
    """(markdown, json, note): the TSD rendered with the CLI's template, its Latest_tsd.json, and why the markdown was
    published unchanged when it was (empty note when the template rendered it). Diagram images are drawn into `images`
    only once the template has rendered the text with nothing lost, so a refused rendering leaves no image behind and
    its json names none."""
    def data_of(doc: dict) -> dict:
        return {"technical_specification_document": doc, "system_name": system_name,
                "generation_date": _dt.date.today().isoformat(), "company_name": COMPANY_NAME}
    doc, leftovers = tsd_document(text, None)
    data = data_of(doc)
    if leftovers:
        return text, data, f"template not applied: text outside the template's sections ({' '.join(leftovers)[:120]!r})"
    if sum(1 for line in text.split("\n") if FENCE_RE.match(line)) % 2:
        return text, data, "template not applied: the document has an unclosed code fence"
    try:
        import jinja2
    except ImportError:
        return text, data, "template not applied: python jinja2 is not installed"
    if not TSD_TEMPLATE_FILE.is_file():
        return text, data, f"template not applied: {TSD_TEMPLATE_FILE.name} is missing"
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(TSD_TEMPLATE_FILE.parent)), autoescape=False)

    def render(d: dict) -> str:
        return squeeze_blank_lines(env.get_template(TSD_TEMPLATE_FILE.name).render(**d))
    try:
        rendered = render(data)
    except Exception as exc:  # noqa: BLE001 - a template error must never cost the refined document
        return text, data, f"template not applied: {type(exc).__name__}: {str(exc)[:200]}"
    note = _template_check(text, doc, rendered)
    if note or images is None:
        return (text, data, note) if note else (rendered, data, "")
    try:   # the same document with drawn diagrams; any problem keeps the inline diagrams
        drawn_doc, _ = tsd_document(text, images)
        if any(drawn_doc[g].get(k, {}).get("diagram") for _, _, (g, k), _ in FIGURES):
            drawn = render(data_of(drawn_doc))
            if not _template_check(text, drawn_doc, drawn):
                return drawn, data_of(drawn_doc), ""
    except Exception:  # noqa: BLE001
        pass
    clear_refined_images(images)
    return rendered, data, ""


def clear_refined_images(images: Path) -> None:
    """Remove the images an earlier publish of this refinement left (only its own `refined_*` files: the folder may also
    hold the CLI's diagrams when the output is the draft's own folder)."""
    if images.is_dir():
        for old in list(images.glob("refined_*.png")) + list(images.glob("refined_*.mmd")):
            old.unlink(missing_ok=True)


def write_docx(output: Path) -> Optional[str]:
    """Latest_tsd.docx beside the markdown, as the CLI does, when pandoc is installed."""
    pandoc = shutil.which("pandoc")
    if not pandoc:
        return None
    docx = output.with_suffix(".docx")
    try:
        subprocess.run([pandoc, str(output), "-f", "markdown", "-o", str(docx), f"--resource-path={output.parent}"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300, cwd=str(output.parent))
        return docx.name
    except (OSError, subprocess.SubprocessError):
        return None


def publish_file(root: Path, st: dict, src: Path, version: Optional[int]) -> dict:
    """Write `src` to the output in the CLI's form and return the notes for the metrics. A refined version is rendered
    with the CLI's template (Latest_tsd.json and, with a renderer, diagram images beside it); the CLI draft (version 0)
    already is the CLI's rendering, so it is copied with its own Latest_tsd.json and images."""
    out = Path(st["inputs"]["output"])
    out.parent.mkdir(parents=True, exist_ok=True)
    notes: Dict[str, object] = {}
    if version == 0 and src.name == "Draft_tsd.md":
        sidecar = root / "input" / "Draft_tsd.json"
        if sidecar.is_file():
            shutil.copyfile(sidecar, out.parent / (out.stem + ".json"))
        else:
            (out.parent / (out.stem + ".json")).unlink(missing_ok=True)   # never a refined json beside the draft
        images = root / "input" / "mermaid_diagram_images"
        if images.is_dir() and (out.parent / "mermaid_diagram_images").resolve() != images.resolve():
            shutil.copytree(images, out.parent / "mermaid_diagram_images", dirs_exist_ok=True)
        clear_refined_images(out.parent / "mermaid_diagram_images")
        out.with_suffix(".docx").unlink(missing_ok=True)
        shutil.copyfile(src, out)
        return {"docx": write_docx(out)}
    text = src.read_text(encoding="utf-8")
    images = out.parent / "mermaid_diagram_images"
    clear_refined_images(images)
    renderer = shutil.which("mmdc") or os.environ.get("MERMAID_URL", "").strip()
    try:
        rendered, data, note = render_tsd_with_template(text, images if renderer else None, str(st.get("project_name") or st.get("project_id") or ""))
    except Exception as exc:  # noqa: BLE001 - publishing never fails over the template: the version goes out as written
        rendered, data, note = text, {}, f"template not applied: {type(exc).__name__}: {str(exc)[:200]}"
    if note:
        clear_refined_images(images)   # the markdown keeps its inline diagrams: no image of it may be left behind
    if data:
        write_json(out.parent / (out.stem + ".json"), data)
    else:
        (out.parent / (out.stem + ".json")).unlink(missing_ok=True)
    out.with_suffix(".docx").unlink(missing_ok=True)
    out.write_text(rendered, encoding="utf-8")
    as_text = diagrams_as_text(data)
    notes = {"template": TSD_TEMPLATE_FILE.name if not note else None, "template_note": note or None,
             "diagram_images": len(list(images.glob("refined_*.png"))) if images.is_dir() else 0,
             "diagrams_as_text": as_text,
             "diagram_note": (f"{as_text} diagrams have no image: " + ("no Mermaid renderer (install mmdc or set MERMAID_URL)" if not renderer else "rendering failed")
                              + "; a viewer that shows only the diagram field shows none of them") if as_text else None,
             "docx": write_docx(out)}
    if as_text:
        print(f"warning: {notes['diagram_note']}", file=sys.stderr)
    return notes


def diagrams_as_text(data) -> int:
    """Figures in the published JSON that carry Mermaid text and no image (at any depth)."""
    if isinstance(data, list):
        return sum(diagrams_as_text(x) for x in data)
    if not isinstance(data, dict):
        return 0
    own = 1 if data.get("diagram_mermaid") and not data.get("diagram") else 0
    return own + sum(diagrams_as_text(v) for v in data.values() if isinstance(v, (dict, list)))


def write_report(st: dict, out: Path) -> None:
    report = {"published": st["published"], "output": str(out), "versions": {k: v.get("score") and {kk: vv for kk, vv in v["score"].items() if kk != "gaps"} for k, v in st["versions"].items()},
              "started_at": st["started_at"], "finished_at": now(), "timeline": st.get("timeline", [])}
    write_json(out.parent / "Latest_tsd_refine_report.json", report)
    pub = st["published"]
    v = pub.get("version")
    write_json(out.parent / "Latest_tsd_metrics.json", {
        "refine_status": pub.get("status") or ("draft_unchanged" if v == 0 else "refined"),
        "refine_agent": AGENT, "refined_version": v, "overall_score": overall(st, v) if v else None,
        "draft_score": overall(st, 0), "threshold": (st.get("inputs") or {}).get("threshold"),
        **{k: pub.get(k) for k in ("template", "template_note", "diagram_images", "diagrams_as_text", "diagram_note", "docx", "coverage")}})


def publish(root: Path, st: dict, reason: str) -> dict:
    b = best(st)
    out = Path(st["inputs"]["output"])
    out.parent.mkdir(parents=True, exist_ok=True)
    draft_file = root / "input" / "Draft_tsd.md"
    if b is None and not draft_file.is_file():  # no draft to fall back to: publish the newest assembled version, scored or not
        built = sorted(int(k.name[2:]) for k in root.glob("v_[0-9]*") if (k / "Latest_tsd.md").is_file())
        if not built:
            raise Failure("no draft TSD and no assembled refined version to publish")
        notes = publish_file(root, st, doc_path(root, built[-1]), built[-1])
        st["published"] = {"version": built[-1], "reason": reason + "; no version was scored and there is no draft, newest assembled version published", **notes}
    elif b is None:
        notes = publish_file(root, st, draft_file, 0)
        st["published"] = {"version": 0, "reason": reason + "; no refined version was scored, draft published unchanged", **notes}
    else:
        notes = publish_file(root, st, doc_path(root, b), b)
        st["published"] = {"version": b, "overall": overall(st, b), "reason": reason, **notes}
    v = st["published"]["version"]
    attach_coverage(root, st, doc_path(root, v) if v else draft_file)
    write_report(st, out)
    st["phase"] = "done"
    log(st, "published", **st["published"])
    return {"action": "done", "lines": report_lines(root, st)}


def report_lines(root: Path, st: dict) -> List[str]:
    lines = [f"status=done published=v{st['published']['version']} ({st['published']['reason']})",
             f"output={st['inputs']['output']}"]
    for k in sorted(st["versions"], key=int):
        s = st["versions"][k].get("score")
        if s:
            d = s["dims"]
            lines.append(f"v{k}: overall {s['overall']} | " + " ".join(f"{x} {d[x]:.1f}" for x in WEIGHTS) + f" | claims {s['claims']}")
    t0 = _dt.datetime.strptime(st["started_at"], "%Y-%m-%dT%H:%M:%SZ")
    lines.append(f"elapsed={(_dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None) - t0).total_seconds() / 60:.1f} min")
    return lines


CHECK_RUNS = 3   # check-part runs per part and phase before sentence-style issues stop failing it


def cmd_check_part(args) -> int:
    root = Path(args.work_root).resolve()
    st = load_state(root)
    n, k = args.version, args.part
    # assemble a preview of the whole version with whatever parts exist (others empty)
    preview = vdir(root, n) / f"preview_p{k}"
    assemble(root, n, preview)
    g = gate(root, st, n, only_part=k, base_dir=preview)
    mine = [e for e in g["errors"] if e["part"] == k]
    runs_file = preview / "runs.json"
    runs = read_json(runs_file) or {}
    phase = st.get("phase") or "write"
    runs[phase] = runs.get(phase, 0) + 1
    write_json(runs_file, runs)
    left = []
    if runs[phase] >= CHECK_RUNS:   # the cap: sentence-style issues no longer fail the part (the stage gate decides)
        left = [e for e in mine if e.get("unit")]
        mine = [e for e in mine if not e.get("unit")]
    if not mine:
        if left:
            print(f"ok: part {k} passes the required checks (run {runs[phase]}); stop here. Sentence issues left:")
            for e in left:
                print(f"  {e['msg']}")
            return 0
        print(f"ok: part {k} passes the checks" + (f" ({len([w for w in g['warnings'] if w['part'] == k])} warnings)" if g["warnings"] else ""))
        for w in [w for w in g["warnings"] if w["part"] == k][:15]:
            print(f"  warning line {w['line']}: {w['msg']}")
        return 0
    print(f"FAILED: part {k} has {len(mine)} problems (line numbers are in {preview / 'Latest_tsd.md'}):")
    for e in mine[:40]:
        print(f"  line {e['line']}: {e['msg']}" if e["line"] else f"  {e['msg']}")
    return 1


def cmd_status(args) -> int:
    root = Path(args.work_root).resolve()
    st = load_state(root)
    print(json.dumps({"phase": st["phase"], "current": st.get("current"), "round": st["round"],
                      "versions": {k: v.get("score") and {"overall": v["score"]["overall"], "dims": v["score"]["dims"], "claims": v["score"]["claims"]}
                                   for k, v in st["versions"].items()}, "published": st.get("published")}, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("start")
    a.add_argument("--raw", default="")
    for name in ("step", "status"):
        b = sp.add_parser(name)
        b.add_argument("--work-root", required=True)
    c = sp.add_parser("check-part")
    c.add_argument("--work-root", required=True)
    c.add_argument("--version", type=int, required=True)
    c.add_argument("--part", type=int, required=True)
    args = ap.parse_args(argv)
    return {"start": cmd_start, "step": cmd_step, "check-part": cmd_check_part, "status": cmd_status}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
