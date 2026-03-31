# Shared Agent Repo

This directory is the canonical shared context for all agents working in this repository.

## Always Keep In Context

At the start of work in this repo, agents should read and keep these files in context:

1. `./.agent-repo/TECH_STACK.md`
2. `./.agent-repo/SYSTEM_CONTEXT.md`
3. `./.agent-repo/ALIGNMENT_RULES.md`
4. `./.agent-repo/AGENT_DESIGN_DOCUMENT.md`

If the task touches UI, API contracts, orchestration, or itinerary structure, do not proceed until these files are loaded.

## Purpose

The goal of this shared repo is to prevent guidance drift between:

- `.Agents/AGENTS.MD`
- `.Agents/Claude.md`
- `.claude/AGENTS.MD`
- `.claude/Claude.md`

Those files should remain thin entrypoints only. Shared, durable context belongs here.

## What Lives Here

- Tech stack and framework reality
- Runtime entrypoints and active surfaces
- Cross-cutting alignment rules
- Agent-system design and ownership boundaries
- Validation expectations
- High-risk contract areas

## Important Note

This is a LangGraph-based project. It is not a PydanticAI project.
