# Repo X-Ray Interpretation Rubric

Use these guidelines when translating `xray.py` and `blast_radius.py` output into engineering recommendations.

## 1. Function Complexity & Size Thresholds

| Metric | Healthy | Watch | Refactor Priority |
| :--- | :--- | :--- | :--- |
| Cyclomatic Complexity (`xray.py`) | 1–7 | 8–14 | 15+ |
| Max Nesting Depth | 0–2 | 3 | 4+ |
| Function Length (lines) | <= 40 | 41–80 | 81+ |
| Parameter Count | <= 4 | 5–6 | 7+ |
| Code File Length | < 250 | 250–399 | 400+ |

### Recommended Actions by Pattern
- **High nesting (4+) with moderate complexity**: Flatten with early returns / guard clauses.
- **High complexity (15+) with low nesting**: Usually a long `if/elif` or `match` dispatch; extract a mapping table or per-variant handler.
- **High parameter count (7+)**: Group related parameters into a typed `@dataclass` or config object.

## 2. Hygiene & Security Triage

- **Secrets (`[SECRET]`)**:
  - `xray.py` masks values (`abcd...wxyz`) so reports never print raw tokens.
  - Always inspect the exact line before concluding it is a real leak. Even when a string looks synthetic, move credentials to environment variables or a secret manager if it sits in production code.
- **Debug Traps (`[DEBUG]`)**:
  - `breakpoint()`, `pdb.set_trace()`, and `debugger;` should almost always be removed before committing.
- **Tech-Debt Markers (`TODO`, `FIXME`, `HACK`, `BUG`)**:
  - Highlight `FIXME` and `BUG` markers inside high-churn or high-fan-in modules first.

## 3. Dependency Graph & Blast Radius Guidance

- **Architectural Hubs (High Fan-In)**:
  - Changes to modules with high fan-in carry wide blast radius. Keep their public signatures stable and prefer additive changes or deprecation shims.
- **Circular Dependency Cycles**:
  - Break cycles by extracting shared interfaces/types/constants into a leaf module that both sides import, or by inverting control via callbacks/dependency injection.
- **Orphan Candidates**:
  - `blast_radius.py` checks static Python `import`/`from` and static/relative JS/TS `import`/`require`.
  - Before recommending deletion of an orphan candidate, check for dynamic imports (`importlib.import_module`), framework autodiscovery (Django views, pytest plugins, Next.js pages), or `pyproject.toml` / `package.json` entrypoints.
