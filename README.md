# Repo X-Ray

An **Antigravity AI Skill** and zero-dependency Python 3 toolkit for instant codebase cartography, Python AST complexity hotspot detection, secret/debug hygiene auditing, and Python/JS/TS dependency blast-radius analysis.

## Why It Exists

When an AI coding agent opens an unfamiliar repository—or plans a refactor—reading files one by one wastes turns and context budget. **Repo X-Ray** equips the agent with two fast, deterministic scripts and a clear interpretation rubric so it can map architecture, pinpoint risky functions, detect circular imports, and identify impacted callers and tests in seconds.

## Project Structure

```text
repo-xray/
├── .agents/skills/repo-xray/      # Portable AI Skill (auto-discovered by Antigravity)
│   ├── SKILL.md                   # Skill instructions & workflow
│   ├── references/
│   │   └── rubric.md              # Thresholds & triage playbook
│   └── scripts/
│       ├── _common.py             # File walker & language detection
│       ├── xray.py                # Cartography, AST complexity & hygiene scanner
│       └── blast_radius.py        # Import graph, cycle & impact analyzer
├── tests/                         # Unit & CLI integration tests
├── install_skill.py               # Copy/install the skill to another repo or global config
├── pyproject.toml
├── LICENSE
└── README.md
```

## Quick Start

Requires **Python 3.10+** (standard library only, zero `pip install` needed).

### 1. Run Codebase Cartography & Hygiene Audit

```bash
python .agents/skills/repo-xray/scripts/xray.py . --top 10
```

JSON output for automation:

```bash
python .agents/skills/repo-xray/scripts/xray.py . --format json
```

### 2. Analyze Dependency Graph & Change Blast Radius

Global architecture, circular dependencies, hubs, and orphan candidates:

```bash
python .agents/skills/repo-xray/scripts/blast_radius.py .
```

Blast radius for a specific file or Python module before refactoring:

```bash
python .agents/skills/repo-xray/scripts/blast_radius.py . --target path/to/module.py
```

### 3. Install This Skill Into Another Project or Globally

Preview installation without writing files:

```bash
python install_skill.py --global --dry-run
```

Install globally for all Antigravity workspaces (`~/.gemini/config/skills/repo-xray`):

```bash
python install_skill.py --global
```

Or install into another repository's `.agents/skills/repo-xray`:

```bash
python install_skill.py --dest /path/to/other-repo
```

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## Credits & License

Created for **adhik** — released under the [MIT License](./LICENSE).
