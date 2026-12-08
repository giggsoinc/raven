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
- `owner/repo`: GitHub repo search; only repos with a SKILL.md at the root are shown

Installs and stars show popularity, not safety. A source that fails prints one line; the others still show.
Prompt: "Which would you like to install? (number or ID)"

### Install + Audit
Run: `python3 .claude/scripts/skill-search.py --install "{id}"`

Script will:
1. Refuse any skill from dietrichgebert/ponytail (Raven bundles it: `ponytail on`)
2. Stop with "Run Raven setup first." if .raven/manifest.json is missing, or name the file
   if it can't be read. Nothing is fetched or changed.
3. If .claude/skills/{name}/ already exists: from the same source it is an update that replaces
   the whole folder; from another source, or one Raven has no record of, it refuses ("remove it first")
4. Fetch the skill's whole folder (root SKILL.md only for `owner/repo`)
5. Run the security audit on every text file
6. List the files and show the first 15 lines of SKILL.md
7. Block if critical issues found
8. Stop with "Not installed: approve it in your own terminal" (exit code 2).
   Claude's shell has no terminal, so the script never asks there and never reads piped input.

Then:
9. Show the developer the audit result, file list and preview, and say if it is an update
10. Give them the command the script printed, to run from the project folder in their own terminal
   (if an older Git Bash window says "Not installed" too: `winpty python3 ...`)
11. They answer yes or no there. Never pipe an answer in or answer for them.
12. On yes the script writes .claude/skills/{name}/ and the manifest together: it adds the skill to
   manifest.approved_skills and records its ID in `skill_search.installed`. If either step fails,
   both are left as they were.
13. Run `--list` to confirm, then remind them to restart Claude Code

### Turning skills.sh off
In .raven/manifest.json, leave "skills.sh" out of `skill_search.sources`:
`"skill_search": {"sources": ["anthropic", "github"]}`. No setting means all three.

### After install
Remind developer:
- Review full SKILL.md before using
- Pin to commit hash for production use
- Re-audit on every update
