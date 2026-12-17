# Claude skills for these MCP servers

Skills are instruction files. They teach Claude how to use the servers well: what to check first, the API calls
that work, and the traps to avoid.

| Skill | Use it for |
|---|---|
| [`ansys-fluent-mcp`](ansys-fluent-mcp/SKILL.md) | Everyday work through the `fluent` and `ansys` servers: pre-flight checks, launching, PyFluent setup snippets, solving, pictures, Workbench/Mechanical |
| [`cadquery-fluent-meshing`](cadquery-fluent-meshing/SKILL.md) | Geometry built in Python (CadQuery) → Fluent Meshing watertight workflow, writing your own boundary mesh, Student-licence limits, batch Workbench for the structural side |

## Install

- **Claude Desktop / claude.ai:** zip the skill's folder (for example `ansys-fluent-mcp/` with its `SKILL.md`
  inside). Then upload the zip in the Skills section of Claude's settings.
- **Claude Code:** copy the folder into `%USERPROFILE%\.claude\skills\`.

The skills mention scripts from [`examples/hawt-fsi`](../examples/hawt-fsi/README.md); those paths are relative
to this repo.
