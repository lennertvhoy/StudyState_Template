# How To Use StudyState With Claude Code

## Setup

1. From a checkout of `StudyState_Template`, cast your own instance:
   `python3 scripts/create_instance.py --target ../Study_Me --remote https://github.com/example/Study_Me.git`.
   Do not study in the template itself; it is the mold (`docs/agent-native-quickstart.md`).
2. Open the new `Study_Me` folder in Claude Code.

## Start A Study Session

1. Open `PROMPTS/coding_agent_start_prompt.md`.
2. Copy the entire prompt.
3. Paste it into Claude Code.
4. Ask Claude Code to initialize your instance.

Example:

```text
[paste the start prompt here]

Initialize this StudyState instance for me. I want to prepare for an interview. Ask only the essential setup questions first.
```

## During The Session

- Answer one question at a time.
- If the agent's grading feels wrong, challenge it.
- Ask the agent to show you the active question ID and answer key after you answer if needed.

## End Of Session

- Let the agent propose state updates.
- Confirm or correct them.
- Ask the agent to run `python3 scripts/check_studystate.py`.
- Inspect `NEXT_ACTIONS.md` for the next study move.

## Tips

- Claude Code can edit the state files directly. Let it.
- If context resets, re-paste the start prompt. The agent needs only `AGENTS.md` and the context pack, not the whole repository.
- Use `PROMPTS/interview_prep_prompt.md` for interview-specific practice.
- Use `PROMPTS/reflection_prompt.md` after a tough session.
