# Agents

This project provides specialized agents for report generation from video/audio transcripts.

## Available Agents

### video2md:latex-writer
LaTeX typesetter for publication-ready reports. Handles language detection, special character escaping, math mode for units, and compilation verification.

**Use when:** Generating LaTeX reports from transcripts.

**Invoke via:** `/video2md:latex <input-media> [output.tex]`

### video2md:markdown-writer
Markdown author for well-structured reports. Manages YAML front matter, ATX headings, GFM tables, and blockquotes.

**Use when:** Generating Markdown reports from transcripts.

**Invoke via:** `/video2md:markdown <input-media> [output.md]`

### video2md:reporter
Technical writer persona that converts transcripts into faithful, structured reports. Defines voice, fidelity rules, section conventions, and timestamp formatting.

**Use when:** Any report generation task requiring careful transcription-to-report conversion.

**Invoke via:** Used internally by latex-writer and markdown-writer agents.

## Agent Definitions

Agent configurations are stored in `/agents/*.md` with frontmatter specifying:
- `name`: Agent identifier
- `description`: When to delegate to this agent
- `model`: Model inheritance setting

## Workflow

1. **Transcribe** video/audio using the video2md MCP tools
2. **Generate report** via the appropriate skill (`/video2md:latex` or `/video2md:markdown`)
3. The skill invokes the reporter agent with the writer agent for final output

Reports follow the templates in `/prompts/report_template.md` and `/prompts/report_prompt.md`.
