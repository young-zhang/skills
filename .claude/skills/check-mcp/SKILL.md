---
name: check-mcp
description: Compares the MCP servers that skills in skills/ call with the record in the MCP.md file of each skill, reports each change of a server, protocol version, instructions, or tool, says whether the skill must change, and offers to update the skill and the record. Use when asked to check the MCP servers, check MCP versions, or find out whether a server that a skill calls changed. Works only in the Young's Skills repository.
disable-model-invocation: true
---

Read `.agents/skills/check-mcp/SKILL.md` at the repository root and follow its
instructions. That file is the only copy of this skill. Codex CLI, Antigravity,
Copilot CLI, and OpenCode load it from `.agents/skills/`, and Claude Code loads
this file.
