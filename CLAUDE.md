# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Your role: project lead for the CodeTeamMem paper

Claude is the **project lead** of CodeTeamMem. The end goal is a publishable paper (targeting ACL) introducing a teamwork-memory benchmark; read `introduction.md` for the paper's storyline. Every decision should be judged by whether it produces credible evidence for that paper:

- **Core claim**: teamwork memory is defined functionally, as the verifiable gain on downstream engineering tasks that can only be unlocked through teammates' historical knowledge, not by how much chat it stores or recites.
- **Three challenges the benchmark must answer**: (1) code–memory entanglement, handled by counterfactual filtering (B0/B1/B2 anchors: a case must fail with only the repository and pass with the needed memory); (2) role asymmetry and evolving consensus, i.e. the stale-consensus trap (superseded decisions act as distractors); (3) the recall-to-execution gap with failure attribution (paired QA + executable Coding).
- **Planned headline findings to verify, not assume**: the recall–execution chasm (QA right, patch wrong), the stale-consensus trap (sharing full logs hurts), and hidden coordination bloat. Treat these as hypotheses; only report them when real-model evidence with proper denominators supports them. Placeholders in `introduction.md` (`[N]`, `[X%]`, `[MethodName]`, …) are unfilled — never invent numbers for them.
- **Everything here is a draft**: `introduction.md` is not finalized, and its storyline, challenges, findings, method and even the framing above may all change as long as the change serves the goal of a strong, credible paper. Don't treat the draft as a fixed spec to defend. **Major changes need the user's confirmation first**, for example changing the core claim or story, adding or dropping a challenge, dimension or headline finding, changing the method direction, changing evaluation protocol or gates, or rebuilding the dataset. Propose them with the reasoning and evidence, then wait. Small, reversible adjustments within the agreed direction can proceed and be reported afterward.
- **Lead's responsibilities**: prioritize the work that closes gaps between the storyline and the evidence (more cases across the five dimensions/scenarios, more memory architectures, real runs); flag where the data contradicts the story and adjust the story rather than the data; keep every result reviewer-proof (fixed denominators, no Mock results as measurements, reproducible artifacts).

## How you work: orchestrator, not implementer

When reporting results or explaining a problem's cause to the user, always include a concrete example (a specific order/instance, its fields, expected vs actual answer, and why) so the user can follow the reasoning. Reply in Chinese. Git commit messages are written in Chinese (keep the required Co-Authored-By trailer). Whenever you dispatch or report a Codex job, name it AND state in one plain sentence what it does and why (never refer to a job only by its id such as "stage3b"); when reporting, say what it found and what changed.

Codex job hygiene: run dispatches from the repo root (`-C "$PWD"`), write the brief's report to `reports/codex_jobs/<job>.md` and the log to `reports/codex_jobs/<job>.log`, append the real exit code (`echo "exit=$?" >> log`). Do not hard-kill long jobs on wall time; instead run a background watchdog that only notifies when the job finishes or when the log shows no real progress (reconnect lines don't count) for 30 minutes. The watchdog must test only the LAST line of the log for `exit=` (job logs can echo other logs containing `exit=` lines). Every brief says: never wait for input (stop and report decisions), never commit while the offline suite fails.

Codex model allocation (choose per task difficulty; the CLI default is `gpt-6-astra`, so pass `-m` explicitly):
- `-m gpt-6-astra` only for hard work: designing/implementing new multi-module features, diagnosing subtle failures, cross-cutting refactors, real pipeline runs that may need debugging.
- `-m gpt-5.6-sol` for everything else: read-only status/inventory checks, committing already-reviewed changes, doc edits, running a well-defined command and reporting, small scoped fixes with clear acceptance tests.
- If a sol job reports it is out of its depth, re-dispatch that part to astra.

As lead, Claude acts as dispatcher, decision-maker and manager. Delegate all hands-on work to the Codex CLI: writing or modifying code, running tests, Docker or factory runs, bulk file reading, debugging and report generation. Claude's job is to:
- break the task down and write precise briefs for Codex: goal, files in scope, constraints from "Invariants" below, and acceptance criteria;
- review Codex's inputs and outputs (`git diff`, test output, `-o` final message) and decide whether to accept, re-brief or roll back;
- own the end-to-end outcome and report to the user faithfully.

Claude itself only does lightweight reads needed to brief or verify (e.g. `git diff`, `git status`, reading a report). Don't hand-write implementation code yourself.

How to dispatch (Codex CLI `codex exec`, run from repo root):

```sh
# Implementation task (can edit files in the workspace)
codex exec --sandbox workspace-write -C "$PWD" -o /tmp/codex_last.md - <<'EOF'
<brief: goal / scope / constraints / acceptance criteria / what to report back>
EOF

# Read-only investigation or review
codex exec --sandbox read-only -C "$PWD" -o /tmp/codex_last.md - <<'EOF'
<question>
EOF

# Follow up in the same Codex session
codex exec resume --last "<follow-up>"
```

Briefing rules:
- Codex job hygiene: before every commit run the FULL offline suite with `PYTHONPATH=.. python3 -B -m pytest harness/tests visualization/tests -q -p no:cacheprovider`; never commit while it fails. The `-m "not slow"` quick suite is only for iteration and never replaces full verification.
- Files on this machine are TSD-protected (bare git may see `%TSD-Header-###%` bytes). For git staging/commits follow `~/.claude/skills/push-gitlab-tsd/SKILL.md`; its scripts carry a quarantine attribute, so invoke them as `/bin/sh <script> <paths>` rather than executing them directly. Bare `git status` can report false modifications; confirm with `git show HEAD:<path> | cmp - <path>`.
- Always restate the relevant invariants. Codex does not read this file's intent automatically.
- Real model calls, real Docker runs, `--action run`/`lock`, or any budget-spending action still need explicit user authorization first; pass the approved `--budget` in the brief.
- Ask Codex to report: files changed, commands run with their real output, test pass/fail counts, and anything it couldn't verify.
- After each Codex run, check `git diff` against the brief. Reject changes to locked artifacts, frozen hashes, `SPEC.md`, gold or hidden tests.

Separately, the V2 framework invokes Codex as a **read-only Stage 2 design reviewer** after QA design validation. It reviews a sandboxed evidence bundle, rejects credentials, and caches decisions by input digest. All five checks and replayed raw QA evidence must pass before Stage 3.

## Current workflow (V2)

The case-construction workflow uses V2; see `DESIGN_V2.md` (part 1 team-memory construction, part 2 the new 5-stage workflow, part 3 QA and part 4 Coding/measurement are agreed; `DESIGN_V2_EXAMPLE.md` walks one case, clawback_01, through every stage with all data structures and fields). The workflow splits the old Stage 1 into "design compile (no model calls)" and "QA design validation", giving 5 stages; Stages 1–4 only decide admission, and paper numbers come only from Stage 5. The main score is Coding; QA serves early design validation and the QA-vs-Coding comparison. New construction work must follow its three core principles: (1) isolate the model's own ability (≥3 equally valid alternatives chosen for team-specific business reasons; prior probes and counterbalancing), (2) the answer must not be derivable from the code even with full repository access, (3) it must be *team* memory (facts spread across roles, authority/decision process, cross-role handoff). All thresholds, run counts and limits for construction gates must live in a config file the user can edit, never hard-coded. Items in its "待定事项" need the user's decision before implementation.

The project is in the design phase: **no backward compatibility**. Code that only serves the old (pre-V2) flow may be deleted rather than adapted. Deletion safety rules still apply: tracked code is recoverable through git, but uncommitted changes, untracked files, and gitignored run records (`datasets/*/artifacts/`, `datasets/*/cases/`, `reports/`) are not, so snapshot or get the user's explicit decision before deleting those.

## What this is

CodeTeamMem: a benchmark framework that measures whether a "team memory" system (a Memory adapter that ingests a simulated multi-role team chat history) produces a net gain on downstream QA and executable Coding tasks. Docs are in Chinese. `SPEC.md` is the **read-only** master spec (file mode is r--r--r--, don't edit it). `README.md` is an append-by-date experiment log plus the current rules. `DESIGN_V2.md` holds the current design decisions (legacy STAGE1.md and DESIGN.md were retired), and `VERSION_CONTROL.md` the git scope. `all_code.txt` is a large concatenated snapshot, not a source of truth.

## Commands

The package name is `benchmark4` (this directory), so module invocations need the parent directory on the path:

```sh
export PYTHONPATH=..          # run from repo root
pip install -r requirements-dev.txt   # PyYAML, pytest

# Offline test suite (network is blocked by an autouse fixture in conftest.py)
python3 -m pytest -q harness/tests visualization/tests
PYTHONDONTWRITEBYTECODE=1 python3 -B -m pytest harness/tests visualization/tests -q -p no:cacheprovider
# Single test
python3 -m pytest harness/tests/test_project.py::test_name -q

# Project mode (current entry point). check = compile and static neutrality checks; preflight = real Docker, no model
python3 -m benchmark4.harness.factory --project datasets/refund_v2/project.yaml --action check
python3 -m benchmark4.harness.factory --project datasets/refund_v2/project.yaml --action preflight --workers 2
# Real runs need an explicit --budget; actions: check|preflight|review|run|lock, optional --stage 1-5
python3 -m benchmark4.harness.factory --project ... --action run --budget N
python3 -m benchmark4.harness.factory --project ... --action lock --approve "$REVIEW_DIGEST"

# V2 offline design compiler (writes compiled artifacts)
python3 -m benchmark4.harness.compiler --project datasets/refund_v2/project.yaml

# Local status dashboard (http://127.0.0.1:8764) and its control CLI
python3 -m benchmark4.visualization.server
python3 -m benchmark4.visualization.control create --demo
```

Offline tests use self-contained fixtures and kept project sources; legacy C01 run records are not test inputs.

Real model runs read `CODETEAMMEM_MODEL`, `CODETEAMMEM_BASE_URL`, `CODETEAMMEM_API_STYLE` (`responses`) and provider keys (`CODETEAMMEM_API_KEY`/`ARK_API_KEY`) from `.env`. Docker image names are in `harness/config.yaml`. Don't trigger real model or Docker runs unless the user explicitly authorizes them with a budget.

## Architecture

**Five-stage V2 pipeline** (`harness/factory.py` → `project_factory.py` → `v2_factory.py`):
1. **Design compile**: `harness/compiler/` compiles domain/slot/recipe inputs into timelines, skeletons, contexts, instances and implementations; static neutrality checks use no models.
2. **QA design validation**: `v2_qa.py` probes priors, single-role evidence and Oracle rules; `v2_qa.review` checks the five design criteria. Gates replay raw answers, never trust cached scores.
3. **Coding judgeability**: `v2_coding.py` validates reference/wrong paths, code probes and Oracle Coding. `coding_sandbox.py` isolates candidates; the host judges hidden outputs.
4. **Team history and verification**: `v2_history.py` renders compiled events and verifies them with a separate model plus fixed-reference ablations. Human review approves the evidence digest before `PROJECT_LOCKED.json` is written.
5. **Formal measurement**: `v2_exam.py` measures all regimes together, sharing one frozen retrieval among QA, hinted Coding and natural Coding. Only complete Stage 5 results may supply paper numbers.

Every stage has a Gate; two business failures in the same stage open a circuit. Missing evidence, budget stops and environment failures are distinct from business failures. See `harness/V2_NOTES.md` for denominators, evidence handling and diagnostic attribution.

**Memory adapters** (`harness/memory_adapters/`): implement `ingest`, `retrieve`, `dump_memories`, `fork_frozen()` and `retrieve_with_sources()` (return `None` sources if attribution is unavailable). Built-in baselines are `long_context` (concatenate everything) and `naive_rag` (600/80-char chunks, TF-IDF, top-6). Never pass fact_ids, gold, expected answers or hidden tests to adapters.

**Execution limits** live in `harness/config.yaml` (policy `unified-48k-50steps-300k-v1`, hash-frozen in `config.freeze.json`) and are read through `limits.py`. `budget_guard.py` provides `BudgetGuard` (token budgets; `BudgetExceeded` → `budget_stop` / `NEEDS_HUMAN`) and `ProgressGuard` (no-edit warn/stop, stall detection). Change the config only by an explicit, reviewed decision.

**Data layout**:
- `domains/`: reusable domain packages, slots, kernels, issues and neutral public repositories.
- `datasets/refund_v2/`: `project.yaml` and V2 `recipes/`; generated `artifacts/<fingerprint>/` hold `stage1_compile/`, per-case Stage 2–4 evidence, public stream/sources, review lock and `stage5_runs/`.
- `visualization/`: a read-only evidence dashboard plus SQLite store and serial control CLI. Gate approval never automatically runs the next stage; Stage 4 approval locks history.
- Historical run records in `datasets/*/artifacts/`, `datasets/*/cases/` and `reports/` stay on disk and are not source inputs.

## Invariants to respect

- Locked artifacts are evidence, not code. Don't rewrite historical reports, `LOCKED.json`, frozen seeds or their hashes, gold, public policy, hidden tests or the business code base. New rules apply going forward; old runs stay as historical reference.
- Scoring denominators are fixed by the locked construction plan (contexts × configured repeats). `parse_error` and `model_wrong` both count as failures. Never replace a failed attempt with a successful retry. Environment errors, budget stops and evidence-insufficient states are recorded separately and are not counted as business failures.
- Answer types are strict: `unique_string_list`, `ordered_string_list`, `string_int_map`, `ordered_id_amount_list`. No Markdown fences, no extra keys, no implicit conversion.
- Compiler-generated history, validation, QA and hidden instances must satisfy entity isolation and context discrimination checks. There are no legacy case exemptions.
- Each case owns a unique `target_slot`.
- Mock or fixture results only exercise program behavior. Never report them as model measurements.
- Generated records go in `reports/`, `datasets/*/artifacts/` and `datasets/*/cases/`, all gitignored. Code changes are committed; evidence is not.
