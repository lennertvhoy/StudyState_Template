# StudyState_Template

[![Validate](https://github.com/lennertvhoy/StudyState_Template/actions/workflows/validate.yml/badge.svg)](https://github.com/lennertvhoy/StudyState_Template/actions/workflows/validate.yml)

**Repo-native study brain for coding agents.**

StudyState is not a standalone web app. It is a plain-file study system that a coding agent (Codex, Claude Code, Kimi Code, Cursor, or similar) operates inside a Git repository. You say "Start a StudyState session", and the agent runs the learning loop while keeping your study library, tutor memory, readiness tracker, spaced-repetition queue, source registry, and next action in Markdown and YAML. Your progress never disappears into an app database or a forgotten chat window.

This repository is the **mold**. You do not study inside it: you cast your own personal learner instance from it, and the template can update that instance later without touching your study state.

## Why this exists

AI tutors often forget what you already know, inflate readiness after one easy answer, lose track of weak spots, grade against the answer they expected, and repeat mistakes they never log. StudyState keeps learning state explicit, evidence-based, and inspectable with `git diff`.

- **Readiness is earned.** A skill moves only on a graded answer or recorded outside work. One good answer makes a skill `practiced`, not `confirmed`; a repaired answer stays conservative.
- **Sources stay fresh.** Volatile topics (cloud services, vendor exams, pricing) require a current official source before an authoritative question. A stale target triggers a source check first.
- **Due reviews are learning debt.** A weak or partial answer schedules a spaced review using FSRS-5 (an open spaced-repetition algorithm used in Anki). Finishing a review updates stability, difficulty, and the next interval (or resets on a lapse). Skipping a review records an explicit override instead of dropping it silently.
- **The agent loads a compact context pack.** Startup reads the contract, the context pack, and one study skill; raw logs stay on disk for audit.
- **The learner stays in control.** You can accept, edit, or override any recommendation, and the override stays in the record.

## Start

You need Python 3.10 or newer, Git, and a coding agent. PyYAML is the only dependency, and nothing installs without your consent (`docs/setup.md`).

1. **Get the template and install PyYAML.** Click "Use this template" on GitHub, or clone it, then create a virtual environment and install `requirements.txt` (or run `python3 scripts/setup_studystate.py --install`; see `docs/setup.md` for Windows PowerShell):

   ```bash
   git clone https://github.com/lennertvhoy/StudyState_Template.git
   cd StudyState_Template
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Cast your own learner instance** from that checkout. Do not study inside the template itself:

   ```bash
   python3 scripts/create_instance.py \
     --target ../Study_Me \
     --remote https://github.com/example/Study_Me.git
   ```

   `--remote` is optional; nothing is pushed automatically.

3. **Open `../Study_Me` in your coding agent**, paste `PROMPTS/coding_agent_start_prompt.md`, and tell it what you want to learn:

   > Initialize this StudyState instance for me. I want to prepare for a certification exam. Ask me only the essential setup questions first.

The agent verifies the repository, builds a compact context pack, recommends one activity, asks one question, grades your actual answer, records evidence, schedules a review if the answer was weak, and writes the next action. See `docs/agent-native-quickstart.md`.

## Demo (30 seconds)

Try the full loop immediately in a temporary directory without touching a real learner repo:

```bash
python3 scripts/run_demo_replay.py
```

The replay casts a temporary instance, asks a sample question, grades a partial answer honestly, writes evidence, schedules an FSRS-5 review, shows review-first selection, records an override, and validates the state. A static snapshot lives in `EXAMPLES/demo_ai_search_exam/` (walkthrough in `docs/demo-walkthrough.md`).

Here is what plain-file readiness and spaced repetition look like after one weak answer (`state/SKILL_MAP.yaml` and `reviews/REVIEW_QUEUE.md`):

```yaml
# state/SKILL_MAP.yaml (excerpt)
skills:
- id: demo-search-basics
  label: Keyword vs vector search
  status: weak
  readiness: 35
  confidence: low
  evidence: [ev_demo_001]
  next_validation_question: Q-DEMO-001
```

```markdown
## Due now (reviews/REVIEW_QUEUE.md)
- **Review ID:** rev_demo-search-basics_20260624_100000
- **Skill ID:** demo-search-basics | **Evidence ID:** ev_demo_001
- **Prompt:** Describe a concrete hybrid-retrieval scenario and explain why it beats either search alone.
- **Due date:** 2026-06-25 | **Interval days:** 1
```

## How a session runs

1. **Orient:** load the active target, weakest skill, and review-first selector.
2. **Plan one activity** and explain why: a question, a due review, a paper exercise, a lab, an interview or presentation rehearsal, a voice note, a reading task, or an upload review.
3. **Check freshness** for volatile topics before asking an authoritative question.
4. **Ask one question and grade the actual answer**, repairing gaps if the answer is partial.
5. **Record** evidence, updated skill readiness, and any scheduled review; validate the touched files.
6. **Close** with one concrete next action and a truthful handoff.

Activity selection follows five fixed rules, and the agent states which rule fired:

1. Due or overdue reviews come first.
2. A stale, missing, or unknown source for a moderate, volatile, or live target triggers a `recent_info_check`.
3. A hands-on skill (lab, cloud, sysadmin, networking) or conceptual skill (philosophy) gets a lab or diagram.
4. A certification target with a practiced skill gets an exam-style question.
5. Otherwise, run a focused retrieval question, paper exercise, or explain-back.

Study skills (`study_skills/<id>/SKILL.md`) tailor questioning, grading, and evidence to the domain (IT certification, philosophy, primary maths, language learning, interview prep, practical labs). Declare one with `study_skill:` in `TARGET.yaml`.

## Three repository modes

`state/STUDYSTATE_MODE.yaml` declares which mode a repository is in:

| Mode | Meaning |
| --- | --- |
| `template` | The reusable public mold: generic, with no learner profile or private evidence. |
| `bootstrap` | A freshly cast instance whose learner profile and first target are not initialized yet. |
| `learner_instance` | A personal study repository with a profile, targets, evidence, sessions, reviews, and next action. |

## Stay current and keep private data safe

Update an existing learner instance from this checkout without overwriting your state, targets, reviews, sessions, sources, or local rules:

```bash
python3 scripts/update_instance.py --target ../Study_Me           # dry run
python3 scripts/update_instance.py --target ../Study_Me --apply
```

- Run `python3 scripts/agent_privacy_check.py` inside a learner instance before pushing anywhere shared, and never push a personal instance publicly without explicit consent.
- Current release: **v0.15.2** (FSRS-5 spaced repetition, canonical `studystate` layout, schedule math tested up to 400 days into the future). For template maintenance, coordination core details, and migration from older instances (`studydd` or pre-0.12.0), see `core/MAINTAINING.md`, `docs/UPGRADING.md`, and `CHANGELOG.md`.

## Docs and future add-ons

- `docs/README.md` indexes all guides (`AGENTS.md` holds the agent contract, `protocols/README.md` indexes per-situation rules, `docs/architecture.md` maps directories and scripts).
- Not included in this template (possible future add-ons): a Telegram reminder bot and a container/devcontainer wrapper.

## Further reading and interactive lab

- **[FSRS-5 Readiness Visualizer](https://lennertvhoy.github.io/Lenny_Guides/interactive/fsrs-readiness-visualizer/)**: interactive browser lab modeling 19-parameter FSRS-5 memory decay, conservative mastery gates, and 400-day clock offsets.
- **[StudyState Workflow Guide](https://lennertvhoy.github.io/Lenny_Guides/workflows/studystate/)**: walkthrough of evidence-earned readiness, review-first scheduling, and context packs in *Lenny Guides*.

## License

MIT. See [LICENSE.md](LICENSE.md).
