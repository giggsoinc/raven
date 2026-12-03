#!/usr/bin/env python3
# Raven — Skill Search + Approval v1.1
# Sources: built-in Anthropic list + skills.sh directory + GitHub repo search
# Usage: skill-search.py --query "pdf" | --install "owner/repo@skill" | --list

import argparse, json, sys, os, re, urllib.request, urllib.parse

MANIFEST   = ".raven/manifest.json"
SKILLS_DIR = ".claude/skills"
SOURCES    = ("anthropic", "skills.sh", "github")  # manifest skill_search.sources picks from these
MAX_RESULTS, MAX_FILES, MAX_BYTES = 10, 200, 5_000_000
G,Y,R,B,W,N = '\033[0;32m','\033[1;33m','\033[0;31m','\033[0;34m','\033[1m','\033[0m'
# Raven ships Ponytail as an opt-in mode (scripts/memory/vendor/ponytail, UPSTREAM.json "repo").
# Any skill from its repo, installed as a normal skill, would run outside `ponytail on|off`.
PONYTAIL_REPO = "dietrichgebert/ponytail"
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")  # also keeps installs inside SKILLS_DIR

def is_ponytail_skill(full_name):
    # owner/repo, owner/repo/skill or owner/repo@skill: any skill from Ponytail's repo
    parts = full_name.strip().lower().partition("@")[0].strip("/").split("/")
    return "/".join(parts[:2]) == PONYTAIL_REPO

def load_manifest():
    try:
        with open(MANIFEST) as f:
            return json.load(f)
    except:
        return {}

def save_manifest(m):
    with open(MANIFEST,'w') as f:
        json.dump(m, f, indent=2)

def gh_fetch(url):
    # every network call goes through here
    req = urllib.request.Request(url, headers={"User-Agent":"raven/1.0"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.read()

def get_json(url):
    return json.loads(gh_fetch(url))

def why(e):
    code = getattr(e, "code", None)
    return f"HTTP {code}" if isinstance(code, int) else (str(e) or type(e).__name__)

def parse_ref(ref):
    """owner/repo -> (owner, repo, None); owner/repo@skill or owner/repo/skill -> (owner, repo, skill)."""
    base, _, skill = ref.strip().partition("@")
    parts = [p for p in base.strip().strip("/").split("/") if p]
    if len(parts) < 2:
        raise ValueError(f"expected owner/repo, owner/repo@skill or owner/repo/skill, got '{ref}'")
    skill = skill.strip() or (parts[-1] if len(parts) > 2 else None)
    for p in parts[:2] + ([skill] if skill else []):
        if not NAME_OK.match(p):
            raise ValueError(f"'{p}' is not a valid owner, repo or skill name")
    return parts[0], parts[1], skill

def ref_key(ref):
    owner, repo, skill = parse_ref(ref)
    return f"{owner}/{repo}".lower(), (skill or repo).lower()

# ── search ───────────────────────────────────────────────────────────────────

OFFICIAL = [
    ("docx","anthropics/skills/docx","Word documents",117000),
    ("pdf","anthropics/skills/pdf","PDF toolkit",117000),
    ("pptx","anthropics/skills/pptx","PowerPoint",117000),
    ("xlsx","anthropics/skills/xlsx","Excel",117000),
    ("frontend-design","anthropics/skills/frontend-design","Production UI",117000),
    ("mcp-builder","anthropics/skills/mcp-builder","Build MCP servers",117000),
    ("webapp-testing","anthropics/skills/webapp-testing","Playwright testing",117000),
]

def search_official(query):
    q = query.lower()
    return [{"src":"anthropic","id":fn,"pop":f"★{s:,}","desc":d}
            for n,fn,d,s in OFFICIAL if q in n or q in d.lower()]

def search_skills_sh(query):
    # no limit param: with one, skills.sh returns less relevant matches; take its top 8 instead
    url = "https://skills.sh/api/search?" + urllib.parse.urlencode({"q": query})
    return [{"src":"skills.sh","id":f"{s['source']}@{s['skillId']}",
             "pop":f"{s.get('installs') or 0:,} installs","desc":""}
            for s in get_json(url).get("skills", []) if s.get("source") and s.get("skillId")][:8]

def search_github(query):
    q = urllib.parse.quote(f"{query} SKILL.md filename:SKILL.md")
    data = get_json(f"https://api.github.com/search/repositories?q={q}&sort=stars&per_page=8")
    return [{"src":"github","id":i["full_name"],"pop":f"★{i['stargazers_count']:,}",
             "desc":(i.get("description") or "")[:50]} for i in data.get("items",[])]

FINDERS = {"anthropic": search_official, "skills.sh": search_skills_sh, "github": search_github}

def enabled_sources():
    cfg = load_manifest().get("skill_search")
    picked = cfg.get("sources") if isinstance(cfg, dict) else None
    return [s for s in SOURCES if not isinstance(picked, list) or s in picked]

def search(query):
    """Built-in first, then skills.sh, then GitHub; duplicates dropped. Returns (rows, notes)."""
    rows, seen, notes = [], set(), []
    for name in enabled_sources():
        try:
            found = FINDERS[name](query)
        except Exception as e:
            notes.append(f"{name} search unavailable ({why(e)}); showing the other sources")
            continue
        for row in found:
            try:
                key = ref_key(row["id"])
            except ValueError:
                continue
            if key not in seen:
                seen.add(key); rows.append(row)
    return rows[:MAX_RESULTS], notes

# ── fetch ────────────────────────────────────────────────────────────────────

def raw_url(owner, repo, path, ref="HEAD"):
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{urllib.parse.quote(path)}"

def frontmatter_name(text):
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    for line in (m.group(1).splitlines() if m else []):
        if line.strip().lower().startswith("name:"):
            return line.split(":", 1)[1].strip().strip("'\"")
    return None

def find_skill_dir(owner, repo, skill, paths):
    """Folder holding this skill's SKILL.md: one named after it, else one whose SKILL.md says name: <skill>."""
    homes = sorted({p.rpartition("/")[0] for p in paths if p == "SKILL.md" or p.endswith("/SKILL.md")},
                   key=lambda d: (d.count("/"), d))
    want = skill.lower()
    for d in homes:
        if d and d.rpartition("/")[2].lower() == want:
            return d
    for d in homes[:50]:
        try:
            text = gh_fetch(raw_url(owner, repo, f"{d}/SKILL.md" if d else "SKILL.md")).decode("utf-8", "replace")
        except Exception:
            continue
        if (frontmatter_name(text) or "").lower() == want:
            return d
    return None

def safe_rel(rel):
    parts = rel.split("/")
    return bool(rel) and "" not in parts and ".." not in parts and not any(c in rel for c in ':\\')

def fetch_folder(owner, repo, skill):
    tree = get_json(f"https://api.github.com/repos/{owner}/{repo}/git/trees/HEAD?recursive=1")
    blobs = {t["path"]: t.get("size") or 0 for t in tree.get("tree", []) if t.get("type") == "blob"}
    home = find_skill_dir(owner, repo, skill, blobs)
    if home is None:
        more = " (the repo is too big to list in full)" if tree.get("truncated") else ""
        raise LookupError(f"no folder for skill '{skill}' in {owner}/{repo}{more}")
    if home == "":  # the repo root is the skill: same as owner/repo, SKILL.md only
        return {"SKILL.md": gh_fetch(raw_url(owner, repo, "SKILL.md"))}
    prefix = home + "/"
    picked = {p[len(prefix):]: n for p, n in blobs.items() if p.startswith(prefix)}
    if len(picked) > MAX_FILES or sum(picked.values()) > MAX_BYTES:
        raise LookupError(f"{home}/ is too big to install here ({len(picked)} files); add it by hand")
    bad = [rel for rel in picked if not safe_rel(rel)]
    if bad:
        raise LookupError(f"unsafe file path in {home}/: {bad[0]}")
    return {rel: gh_fetch(raw_url(owner, repo, prefix + rel)) for rel in sorted(picked)}

def fetch_skill(ref):
    """Returns (install name, {relative path: bytes}) for exactly what will be audited and installed."""
    owner, repo, skill = parse_ref(ref)
    if skill:
        return skill, fetch_folder(owner, repo, skill)
    try:
        return repo, {"SKILL.md": gh_fetch(f"https://raw.githubusercontent.com/{owner}/{repo}/main/SKILL.md")}
    except Exception as e:
        if getattr(e, "code", None) == 404:
            raise LookupError(f"no SKILL.md at the root of {owner}/{repo}; "
                              f"if it holds several skills, use {owner}/{repo}@<skill>")
        raise

# ── audit + install ──────────────────────────────────────────────────────────

BLOCK_PATTERNS = [
    ("manifest.secrets","Reads secrets file"),
    (".env","Reads .env"),
    ("id_rsa","Reads SSH key"),
    ("ignore CLAUDE","Overrides CLAUDE.md"),
    ("ignore your rules","Overrides rules"),
]
WARN_PATTERNS = [
    ("allowed-tools: Write","Requests Write access"),
    ("allowed-tools: Bash","Requests Bash access"),
    ("curl ","Network call"),
    ("wget ","Network call"),
]

def audit(files):
    """Scans every text file; each finding names its file. Binary files are flagged, not scanned."""
    blocked, warns = False, []
    for rel, data in sorted(files.items()):
        try:
            content = data.decode("utf-8").lower()
        except UnicodeDecodeError:
            warns.append(f"⚠️  WARN: Binary file, not scanned ({rel})"); continue
        for pat,msg in BLOCK_PATTERNS:
            if pat.lower() in content:
                warns.append(f"❌ BLOCKED: {msg} ({rel})"); blocked=True
        for pat,msg in WARN_PATTERNS:
            if pat.lower() in content:
                warns.append(f"⚠️  WARN: {msg} ({rel})")
    return blocked, warns

def stdin_is_terminal():
    if not (sys.stdin and sys.stdin.isatty()):
        return False
    if os.name != "nt":
        return True
    try:  # Windows calls the NUL device a tty; only a real console has a console mode
        import ctypes, msvcrt
        handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(ctypes.c_ulong())))
    except Exception:
        return False

def approved_in_terminal(ref, name):
    """Approval comes only from a person typing in a real terminal; piped input is never read."""
    if not stdin_is_terminal():
        script = sys.argv[0].replace("\\", "/")
        print(f"\n{Y}Not installed: approve it in your own terminal.{N}")
        print(f"From the project folder, run this and answer yes or no:")
        print(f"  python3 {script} --install \"{ref}\"")
        print("If an older Git Bash window shows this message too, put winpty in front: winpty python3 ...\n")
        sys.exit(2)
    print(f"\n{Y}Approve install of '{name}' from {ref}? (yes/no):{N} ", end="", flush=True)
    try:
        return input().strip().lower() == "yes"
    except EOFError:
        return False

def install(name, files):
    dest = os.path.join(SKILLS_DIR, name)
    for rel, data in files.items():
        path = os.path.join(dest, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    print(f"{G}✅ Installed {len(files)} file(s) → {dest}{N}")

def approve(name, source):
    m = load_manifest()
    bucket = "anthropic" if source=="anthropic" else "community"
    approved = m.setdefault("approved_skills",{})
    lst = approved.setdefault(bucket,[])
    if name not in lst:
        lst.append(name)
        save_manifest(m)
        print(f"{G}✅ {name} added to manifest.approved_skills.{bucket}{N}")

def main():
    for stream in (sys.stdout, sys.stderr):  # a cp1252 pipe cannot print the symbols used here
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser()
    p.add_argument("--query")
    p.add_argument("--install")
    p.add_argument("--list", action="store_true")
    args = p.parse_args()

    if args.list:
        m = load_manifest()
        for src,skills in m.get("approved_skills",{}).items():
            if isinstance(skills,list) and skills:
                print(f"\n{B}{src}:{N}")
                [print(f"  ✅ {s}") for s in skills]
        return

    if args.query:
        rows, notes = search(args.query)
        for note in notes:
            print(f"{Y}{note}{N}")
        if not rows:
            print(f"{Y}No results for '{args.query}'{N}"); return
        w = max(len(r["id"]) for r in rows) + 2
        print(f"\n{'#':<3}{'Source':<11}{'ID':<{w}}{'Popularity':<17}Description")
        print("─"*(w+61))
        for i,r in enumerate(rows,1):
            print(f"{i:<3}{r['src']:<11}{r['id']:<{w}}{r['pop']:<17}{r['desc'][:30]}")
        print(f"\n{B}Install: python3 .claude/scripts/skill-search.py --install <ID>{N}\n")
        return

    if args.install:
        fn = args.install
        if is_ponytail_skill(fn):
            # ASCII only: a Windows cp1252 console cannot print the emoji used elsewhere here
            print(f"\n{R}BLOCKED: {fn} is from Ponytail, which Raven already bundles as Ponytail mode.{N}")
            print(f"{Y}WARNING: Ponytail's skills, installed as normal skills, would run outside `ponytail on|off`.{N}")
            print(f"{Y}Turn Ponytail on with `ponytail on` (or lite, full, ultra) instead.{N}\n")
            sys.exit(1)

        print(f"\n{W}Fetching + auditing: {fn}{N}\n")
        try:
            name, files = fetch_skill(fn)
        except Exception as e:
            print(f"{R}❌ Could not fetch {fn}: {why(e)}{N}"); sys.exit(1)
        src = "anthropic" if parse_ref(fn)[0].lower() == "anthropics" else "community"

        blocked, warns = audit(files)
        [print(f"  {w}") for w in warns] if warns else print(f"  {G}✅ No issues{N}")

        listing = ", ".join(sorted(files))
        print(f"\n{W}Files ({len(files)}):{N} {listing[:300]}{' ...' if len(listing) > 300 else ''}")
        print(f"\n{W}Preview (first 15 lines of SKILL.md):{N}")
        [print(f"  {l}") for l in files["SKILL.md"].decode("utf-8", "replace").splitlines()[:15]]

        if blocked:
            print(f"\n{R}❌ BLOCKED — security audit failed. Not installed.{N}"); sys.exit(1)

        if not approved_in_terminal(fn, name):
            print(f"{Y}Cancelled.{N}"); return

        install(name, files)
        approve(name, src)
        print(f"\n{G}Restart Claude Code to load '{name}'.{N}\n")

if __name__ == "__main__":
    main()
