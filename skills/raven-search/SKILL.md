---
name: raven-search
description: Use when developer wants to find, evaluate, or install a new
  Claude skill. Searches anthropics/skills, the skills.sh directory and GitHub,
  runs security audit, shows preview, requires architect approval typed in
  their own terminal before installing.
allowed-tools: Bash Read
---

# /raven-search

Search for skills, audit them, and install with approval.

## Usage
```
/raven-search {query}           ← search
/raven-search --install {id}    ← install with audit + approval
/raven-search --list            ← show approved skills
```

## Steps

### Search
Run: `python3 .claude/scripts/skill-search.py --query "{query}"`
Show results table. Each row has an ID that `--install` accepts:
- `anthropics/skills/{skill}`: built-in Anthropic list
- `owner/repo@skill`: from skills.sh; "installs" is how often it was installed there
- `owner/repo`: GitHub repo search (needs SKILL.md at the repo root)

Installs and stars show popularity, not safety. A source that fails prints one line; the others still show.
Prompt: "Which would you like to install? (number or ID)"

### Install + Audit
Run: `python3 .claude/scripts/skill-search.py --install "{id}"`

Script will:
1. Refuse any skill from dietrichgebert/ponytail (Raven bundles it: `ponytail on`)
2. Fetch the skill's whole folder (root SKILL.md only for `owner/repo`)
3. Run the security audit on every text file
4. List the files and show the first 15 lines of SKILL.md
5. Block if critical issues found
6. Stop with "Not installed: approve it in your own terminal" (exit code 2).
   Claude's shell has no terminal, so the script never asks there and never reads piped input.

Then:
7. Show the developer the audit result, file list and preview
8. Give them the command the script printed, to run from the project folder in their own terminal
   (if an older Git Bash window says "Not installed" too: `winpty python3 ...`)
9. They answer yes or no there. Never pipe an answer in or answer for them.
10. On yes the script installs to .claude/skills/{name}/ and adds it to manifest.approved_skills
11. Run `--list` to confirm, then remind them to restart Claude Code

### Turning skills.sh off
In .raven/manifest.json, leave "skills.sh" out of `skill_search.sources`:
`"skill_search": {"sources": ["anthropic", "github"]}`. No setting means all three.

### After install
Remind developer:
- Review full SKILL.md before using
- Pin to commit hash for production use
- Re-audit on every update
