# Privacy Policy — Raven

**Last updated: December 3, 2026**
**Published by: Giggso Inc**

---

## What Raven Collects

Raven is a local developer tool. It does not collect, transmit, or store personal data on any Giggso-operated server.

Data that stays on your machine or your own infrastructure:

| Data | Where it goes |
|---|---|
| Audit logs (tool calls, violations, approvals) | Your S3 / GCS / Azure / OCI bucket — configured by you |
| Manifest (project config, stack, libraries) | Your Git repo |
| Secrets file (API keys, email addresses) | Local only — never committed |
| Session state (claude-mem backups) | Local only |

---

## Third-Party Services

Raven optionally calls these external services:

**OpenAI API** — used for CVE deep-scan (`cve-check.py`). Only library names and version numbers are sent. No source code, no personal data. Requires you to provide your own OpenAI API key. Governed by [OpenAI's Privacy Policy](https://openai.com/privacy).

**PyPI Safety DB** — used for CVE tier-1 checks. Sends library names and versions only. No authentication required.

**skills.sh and GitHub** — used only when you run `/raven-search` (`skill-search.py`). A search sends your search words to skills.sh (run by Vercel) and to GitHub's search API, then downloads each GitHub result's root SKILL.md from raw.githubusercontent.com to check that it is a skill (kept in memory, not saved). An install always downloads from GitHub, whichever source the skill was found in. For `owner/repo@skill`, `owner/repo/skill` and Anthropic's built-in skills, it asks GitHub's API for the repo's file list, then downloads the skill's files from raw.githubusercontent.com; if no folder is named after the skill, it may read up to 50 SKILL.md files in the repo to find it. For `owner/repo`, it downloads only the root SKILL.md, with no API call. No source code, no personal data, no key. Leaving a source out of `skill_search.sources` in the manifest stops searches from calling it; it does not affect installs.

---

## What Raven Does Not Do

- Does not sell or share any data
- Does not phone home to Giggso servers
- Does not collect telemetry or usage metrics
- Does not transmit source code to any external service
- Does not store credentials beyond your local machine

---

## Your Audit Logs

If you configure Raven to write audit logs to a cloud bucket (S3, GCS, Azure Blob, OCI), those logs are stored in **your** account under **your** control. Giggso has no access to them.

---

## Contact

Questions about this policy:
**giggso.ravi@gmail.com**
**https://github.com/giggsoinc/raven**
