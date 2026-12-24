# Deterministic Feature Extraction

`feature_facts` builds a feature list from project data (Neo4j or the JSON MCM) using fixed rules. The same project data plus the same `feature-overrides.json` always produce the same features, IDs, dependencies and effort sizes. No LLM is involved in grouping; an agent only reviews what the rules flag and records corrections as overrides.

## Pipeline overview

```
Parts + CALLS (Neo4j / MCM)
        │  sorted by (file, line, id)
        ▼
   Screen discovery            stack profile: kinds, twins, UI evidence
        │
        ▼
   Facts                       data operations, navigation, UI vs code
        │
        ▼
   Grouping                    profile strategy: screen_rules | entry_footprint
        │
        ▼
   Overrides                   feature-overrides.json (reviewed corrections)
        │
        ▼
   Planning                    dependencies → order → IDs → effort
        │
        ▼
   features.json               membership with rule, reason, evidence (+ confidence)
```

Screenshot matching runs **after** this pipeline. Images never affect which screens form a feature.

## Stack profiles

The profile is chosen automatically from the parts (`--profile` to force one). It supplies patterns and settings only; it never adds project facts.

| Profile | For | Strategy |
|---|---|---|
| `dotnet-winforms` | VB.NET / C# WinForms with Designer twins and inline SQL | `screen_rules` |
| `desktop-legacy` | VB6, Delphi, PowerBuilder, Swing forms with their own SQL | `screen_rules` |
| `dotnet-aspnet` | ASP.NET MVC, Web API, Razor Pages, Blazor | `entry_footprint` |
| `java-spring` | Spring MVC / Boot, JAX-RS, Struts | `entry_footprint` |
| `spa-web` | Angular, React / Next.js, Vue, JSP / Razor views | `entry_footprint` |
| `generic-mcm` | anything else (fallback) | `entry_footprint` |

## Stage 1 — Screen discovery

**Keep a part as a screen candidate when it** is a screen kind for the profile, is not external / framework / generated, and has methods or cognitive intent.

**Group by screen key:** the file stem with profile suffixes stripped (`.Designer`, `.component`, `.cshtml`), so a behavior part and its layout twin become one screen. When the same stem lives in different folders (`Views/Orders/Index.cshtml`, `Views/Users/Index.cshtml`, `app/orders/page.tsx`), each folder gets its own key, qualified by the shortest folder suffix that tells them apart (`Orders/Index`, `Users/Index`).

**Primary vs twin:** the highest-ranked non-designer part is primary (intent+behavior, then method count, then LOC); designer parts stay as layout evidence. Methods attach via parent linkage, qualified-name prefix as fallback.

**UI evidence** (profile `screen`): a Designer twin (`designer_if_any`), or an entry kind, an architecture layer, or a file path (`ui_path_regex`, e.g. `Controller.java`, `.cshtml`, `.frm`). Without any UI evidence in the project, every screen counts as user-facing.

## Stage 2 — Facts

**Data operations** from DATABASE dependencies: object, verb, SQL.
- SQL verbs (SELECT / INSERT / UPDATE / DELETE) from the SQL or the dependency text.
- Stored procedures (`EXEC usp_SaveOrder`, `CALL save_order(...)`, `{call ...}`) become `proc.<name>` objects: `EXECUTE` (a write) unless the name reads like a query (`get…`, `list…`, `find…`), then `SELECT`.
- ORM calls (profile `database.verb_patterns`: `save`, `persist`, `remove`, `SaveChanges`, …) on the code fields when there is no SQL; with `database.entity_as_object`, `OrderRepository` / `Order entity` resolves to the object `order`.

**Navigation:** A opens B when a method of A CALLS a part of B. Behavior-text navigation ("opens Marks", `Marks.Show`) counts only when the profile sets `navigation.use_text` (on for the desktop profiles, where forms open each other in code the MCM describes in prose).

**Name clashes:** a screen named like a framework type (`MemoryStream` vs `System.IO.MemoryStream`, profile `screen.framework_type_names`) is reported so specs describe the project's class, not the framework's.

## Stage 3a — `screen_rules` (desktop forms that write their own tables)

Rules run in order; a screen joins the **first** rule that matches.

| # | Rule | Condition | Feature kind |
|---|---|---|---|
| 1 | Platform | Not user-facing, while other screens are | `platform` |
| 2 | Authentication | A word of the screen key is an authentication token (`login`, `signin`, `logon`, `auth`, `sso`, `splash`, …); whole words, so `Author` does not match | `authentication` |
| 3 | Shell | Opens ≥ 3 screens and writes no table | `shell` |
| 4 | Data | Screens that write the same table (transitively) share one feature, named after the most-written table | `data` |
| 5 | Attach | Leftover screen joins the **only** data feature it opens; else the only one that opens it; else the only one sharing a ≥4-char name prefix covering half of both names | `attach` |
| 6 | Standalone | Nothing matched | `standalone` |

Attach requires exactly one candidate; the extractor never guesses.

## Stage 3b — `entry_footprint` (layered and web apps)

In a layered app the controller or page does not write data itself; a service and a repository do. Grouping therefore follows each entry point's calls.

1. **Entry points:** the user-facing screens (controllers, pages, views). Without UI evidence, the CALLS graph roots (screens nobody calls that call something).
2. **Footprint:** a walk over CALLS from each entry. It never enters another entry (that is navigation, not ownership) and records only the methods it actually reaches, so a report that calls `OrderRepository.findAll` does not inherit `OrderRepository.save`.
3. **Shared code:** a screen reached by ≥ `shared_min_entries` (4) and more than `shared_ratio` (40%) of entries (loggers, utilities, base DAOs). The walk stops there; shared code goes to **Platform**, together with code no entry reaches.
4. **Authentication** and **Shell** as above (shell: opens ≥ 3 entries over CALLS, footprint writes nothing).
5. **Affinity** between the remaining entries, summed per pair:

   | Evidence | Weight |
   |---|---|
   | both write object *o* | `1 + ln(entries / writers of o)` (rare objects weigh more) |
   | both reach the same method of a non-shared class | 1.0 per class |
   | one opens the other (CALLS) | 0.6 |
   | ≥4-char name prefix covering half of both keys | 0.5 |

   **Hub objects** (written by ≥ 3 entries and more than 30%, e.g. `audit_log`) are dropped from the write evidence and reported, so they cannot chain unrelated features together.
6. **Merge:** pairs at or above `merge_threshold` (1.0) join, strongest first, ties by key. A cluster is named after its most-written object (`data`), else after its first entry (`group`, or `standalone` for one entry).
7. **Support code** (non-entry, non-shared) joins the feature whose entries reach it most; an entry that writes through it counts twice; a tie goes to Platform.
8. **Confidence** per entry: its affinity into its own feature divided by that plus its strongest affinity to another feature; the two best candidates are recorded. `review` lists entries below `review_confidence` (0.75).

All weights and thresholds are profile settings under `features`.

## Stage 4 — Overrides

`scan_assessment_reports/features/feature-overrides.json` holds reviewed corrections: `move` (a screen `with` another screen, or `to` a feature slug), `merge`, `split` (with a `name`), `rename` (display name only; the ID keeps its slug), `platform`. Each needs `by` (`agent` or `user`) and `reason`. Overrides name screens, not feature IDs, so they survive regrouping; one that names a screen that no longer exists is reported in `stale_overrides` and skipped. Moved screens carry rule `override` with the previous feature. `evidence` refuses to run when the overrides changed after `features.json` was built.

## Stage 5 — Planning

- Authentication depends on Platform; every non-platform feature depends on Authentication.
- A feature depends on another whose code its methods call, and on a feature that **writes** a table it **reads**.
- Cycles: remove the weakest `reads …` edge (fewest writes by the owner on the shared tables); removals are reported.
- Order by dependency depth, then size (larger first), then slug; IDs `F01-…`, `F02-…` in that order.
- Effort XS → XL from behavior + designer LOC, or method count without LOC (thresholds per profile, `features.effort`).

## Why this is deterministic

| Property | How it is guaranteed |
|---|---|
| Input order does not matter | Parts sorted by (file, line, id); CALLS sorted; Neo4j queried in the same order |
| Same facts → same features | Ordered rules or sorted, weighted merges; ties broken by key; attach only when unique |
| Same features → same IDs | Depth + size + slug sort; zero-padded counters |
| Corrections are reproducible | Overrides are data, replayed in file order |
| Auditable | Every membership carries rule, reason, evidence (and confidence for affinity) |
| No model drift | No LLM in the grouping path |

## What can change the feature list

- DATABASE dependencies (objects, verbs, SQL) and CALLS edges in the project data;
- screen keys (file names, folders, twin suffixes);
- behavior text, **only** under profiles with `navigation.use_text` (the desktop profiles);
- the stack profile and its settings;
- `feature-overrides.json`.

Re-enrichment that only rewrites prose does not regroup under `entry_footprint` profiles.

## Breaking changes

**Schema version 5** (`facts.SCHEMA_VERSION`). `features.json` and `evidence.json` written by an earlier tool version are refused (`features.json is from an older tool version; run features again`) and specs built on that evidence show as `stale` (`evidence from an older tool version`). The project data can be unchanged, so the MCM SHA does not catch this. To recover: run `features`, then `evidence` and `scaffold --sync` for each spec. What changed:

- **Screen keys can change.** When parts that share a screen key live in different folders, the key is now qualified by the shortest folder suffix that tells them apart (`Index` becomes `Orders/Index`). This is on by default (`screen.qualify_colliding_keys` in the stack profile). Overrides, snapshot-map entries and specs that name the old key no longer match: `stale_overrides` lists the overrides, and the others show as unmatched or stale. Set `screen.qualify_colliding_keys` to `false` to keep the old keys.
- **Grouping can differ on the same input.** Parts are sorted by file, line and id before grouping, so the order the scanner wrote them in no longer matters. A project whose features depended on that order can group differently.
- **Evidence gained `name_clash`** per screen: the framework type it shares a name with, or `null`.

## Separation of concerns

```
Deterministic extractor          Agent layer (feature-identifier)
─────────────────────            ────────────────────────────────
screens, facts                   place unmatched screenshots
feature membership               confirm word-based image matches
confidence, review queue         decide review items from the evidence
dependencies & order             record corrections in feature-overrides.json
effort & IDs                     ask the user about large merges / splits
evidence pointers                never edit features.json
```
