---
description: "Identify the features from Neo4j, map every UI snapshot to its screen, review uncertain groupings, and refresh the feature table"
agent: feature-identifier
---

# `/feature-identify`

Builds the feature list from Neo4j (or the JSON MCM fallback) and places every snapshot image on a screen, so `/feature-spec` and `/feature-spec-all` can run without stopping. Run it once before writing specs, and again when the project data or the snapshot folder changes.

> **Prerequisite:** Set `NEO4J_PROJECT_ID` in your environment so the `feature_facts` tool reads from Neo4j. Without it the tool uses the JSON MCM at `scan_assessment_reports/meta_cognitive_model.json`. If Neo4j is unreachable while an existing `features.json` was built from Neo4j, `features` stops instead of rebuilding from the JSON file (the grouping would differ and specs written meanwhile would go stale); restore the connection and run it again, or ask for `--allow-json-fallback` if the JSON MCM is what you want.

## What happens

1. The `feature_facts` tool groups the MCM screens into features and matches images to screens by file name (`features`).
2. The agent opens every image the tool could not place, and every image placed by file-name words only, and maps it by what it shows: the content area, heading, fields and title bar.
3. It asks you only about images it is not sure of.
4. The tool lists the groupings it is unsure about (`review`): low-confidence screens, large features, related one-screen features, authentication matches to confirm. The agent decides each from the evidence and records corrections in `feature-overrides.json`, which every later run replays; it asks you only about large merges or splits it cannot settle.
5. The tool regenerates the feature table in `scan_assessment_reports/features/README.md` (`status`).
6. You get the feature list with the reason each screen was grouped, the grouping and snapshot decisions, and the next command to run.

## Files

| File | Purpose |
|---|---|
| `scan_assessment_reports/features/features.json` | Feature list (pointers into the MCM, no copied text) |
| `scan_assessment_reports/features/snapshot-map.json` | Which screen each snapshot shows (`manual` entries are kept on every rebuild) |
| `scan_assessment_reports/features/feature-overrides.json` | Reviewed grouping corrections (move, merge, split, rename, platform), each with who decided and why; edit it to correct a grouping yourself, then run `/feature-identify` again |
| `scan_assessment_reports/features/README.md` | Generated feature table, order and spec status |
| `scan_assessment_reports/features/features-roadmap.md` | Checklist of REST endpoints per feature, from the scan's endpoint list; tick a checkbox once the corresponding API is implemented |
