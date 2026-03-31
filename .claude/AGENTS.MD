# Agent Entry Point

Canonical shared context lives in `./.agent-repo/`.

## Required Load Order

Agents working in this repo should always load and keep these files in context:

1. `./.agent-repo/README.md`
2. `./.agent-repo/TECH_STACK.md`
3. `./.agent-repo/SYSTEM_CONTEXT.md`
4. `./.agent-repo/ALIGNMENT_RULES.md`
5. `./.agent-repo/AGENT_DESIGN_DOCUMENT.md`
6. `./docs/CURRENT_GAPS.md`

## Rule

Do not duplicate long-lived shared guidance here. Update the shared repo instead.
