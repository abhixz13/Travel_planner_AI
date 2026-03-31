# Claude Entry Point

Claude should always treat `./.agent-repo/` as the shared repo for agent context in this project.

## Keep In Context

- `./.agent-repo/README.md`
- `./.agent-repo/TECH_STACK.md`
- `./.agent-repo/SYSTEM_CONTEXT.md`
- `./.agent-repo/ALIGNMENT_RULES.md`
- `./.agent-repo/AGENT_DESIGN_DOCUMENT.md`
- `./docs/CURRENT_GAPS.md`

## Operating Rule

If shared guidance changes, update `./.agent-repo/` first and only keep thin loader files here.
