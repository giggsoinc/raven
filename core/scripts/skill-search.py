#!/usr/bin/env python3
# Raven — Skill Search + Approval v1.1
# Sources: built-in Anthropic list + skills.sh directory + GitHub repo search
# Usage: skill-search.py --query "pdf" | --install "owner/repo@skill" | --list

import argparse, json, sys, os, re, shutil, tempfile, uuid, urllib.request, urllib.parse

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
    """{} when there is no manifest. One that can't be read stops the script before anything is saved."""
    if not os.path.exists(MANIFEST):
        return {}
    try:
        with open(MANIFEST, encoding="utf-8-sig") as f:  # -sig: a BOM (PowerShell 5.1 adds one) is fine
            m = json.load(f)
        if not isinstance(m, dict):
            raise ValueError("the top level is not a JSON object")
    except (OSError, ValueError) as e:
        # ASCII only, like the Ponytail message: it may print before main() switches output to UTF-8
        print(f"\n{R}ERROR: could not read {MANIFEST}: {e}{N}")
        print("Nothing was changed. Fix the file and run this again.\n")
        sys.exit(1)
    return m

def save_manifest(m):
    # text as typed (no \u escapes); a new file replaces the old one only once it is fully written
    tmp = MANIFEST + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, MANIFEST)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise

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

def has_root_skill(owner, repo):
    """True if the repo has a SKILL.md at its root. Downloads only that one file from
    raw.githubusercontent.com (not counted against GitHub's API limit), keeps it in memory, saves nothing."""
    try:
        gh_fetch(raw_url(owner, repo, "SKILL.md"))
        return True
    except Exception:
        return False

def search_github(query):
    # no filename: qualifier; repository search does not support it and returned nothing
    q = urllib.parse.quote(f"{query} SKILL.md")
    data = get_json(f"https://api.github.com/search/repositories?q={q}&sort=stars&per_page=8")
    # only repos that owner/repo can install: those with a SKILL.md at the root
    return [{"src":"github","id":i["full_name"],"pop":f"★{i['stargazers_count']:,}",
             "desc":(i.get("description") or "")[:50]} for i in data.get("items",[])
            if has_root_skill(*i["full_name"].split("/", 1))]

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
        return repo, {"SKILL.md": gh_fetch(raw_url(owner, repo, "SKILL.md"))}  # HEAD: main, master or any default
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

def installed_from(m, name):
    """The ID a skill was installed from, as manifest skill_search.installed records it; None if not recorded."""
    sk = m.get("skill_search")
    done = sk.get("installed") if isinstance(sk, dict) else None
    ref = done.get(name) if isinstance(done, dict) else None
    return ref if isinstance(ref, str) else None

def same_skill(a, b):
    # anthropics/skills/pdf and anthropics/skills@pdf are the same skill
    try:
        return a is not None and ref_key(a) == ref_key(b)
    except ValueError:
        return False

def record(m, name, ref, bucket):
    """Lists the skill in approved_skills and notes where it came from. True if it was newly listed."""
    lst = m.setdefault("approved_skills", {}).setdefault(bucket, [])
    added = name not in lst
    if added:
        lst.append(name)
    if not isinstance(m.get("skill_search"), dict):
        m["skill_search"] = {}
    if not isinstance(m["skill_search"].get("installed"), dict):
        m["skill_search"]["installed"] = {}
    m["skill_search"]["installed"][name] = ref.strip()
    return added

def install(name, files, ref, bucket):
    """Writes the skill folder and records it in the manifest as one step.
    The files go to a temporary folder first; any failure removes it and leaves
    the old folder and the manifest as they were. Returns True if newly listed."""
    os.makedirs(SKILLS_DIR, exist_ok=True)
    dest = os.path.join(SKILLS_DIR, name)
    new = tempfile.mkdtemp(prefix=f".{name}.new-", dir=SKILLS_DIR)
    old = None
    try:
        for rel, data in files.items():
            path = os.path.join(new, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(data)
        m = load_manifest()  # read again: the file may have changed while the prompt waited
        added = record(m, name, ref, bucket)
        if os.path.exists(dest):  # an update: keep the old folder until the new one is in place
            aside = os.path.join(SKILLS_DIR, f".{name}.old-{uuid.uuid4().hex[:8]}")
            os.rename(dest, aside)
            old = aside
        os.rename(new, dest)
        new = None
        save_manifest(m)
    except BaseException:
        shutil.rmtree(new or dest, ignore_errors=True)  # the half-written or just-moved new folder
        if old:
            try:
                os.rename(old, dest)
            except OSError:
                print(f"{R}Could not put the old folder back; it is at {old}{N}")
        raise
    if old:
        shutil.rmtree(old, ignore_errors=True)
    return added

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

        # checked before anything is fetched or written
        if not os.path.isfile(MANIFEST):
            print(f"\n{R}❌ {MANIFEST} not found. Run Raven setup first.{N}\n"); sys.exit(1)
        m = load_manifest()  # stops here if the file can't be read
        try:
            owner, repo, skill = parse_ref(fn)
        except ValueError as e:
            print(f"{R}❌ Could not fetch {fn}: {e}{N}"); sys.exit(1)
        name = skill or repo
        dest = os.path.join(SKILLS_DIR, name)
        before = installed_from(m, name)
        update = os.path.exists(dest)
        if update and not same_skill(before, fn):
            where = f"from {before}" if before else "and Raven has no record of where it came from"
            print(f"\n{R}❌ {name} is already installed {where}; remove it first.{N}")
            print(f"To install {fn} instead, delete {dest} and run this again.\n")
            sys.exit(1)

        print(f"\n{W}Fetching + auditing: {fn}{N}\n")
        try:
            name, files = fetch_skill(fn)
        except Exception as e:
            print(f"{R}❌ Could not fetch {fn}: {why(e)}{N}"); sys.exit(1)
        bucket = "anthropic" if owner.lower() == "anthropics" else "community"

        blocked, warns = audit(files)
        [print(f"  {w}") for w in warns] if warns else print(f"  {G}✅ No issues{N}")

        listing = ", ".join(sorted(files))
        print(f"\n{W}Files ({len(files)}):{N} {listing[:300]}{' ...' if len(listing) > 300 else ''}")
        print(f"\n{W}Preview (first 15 lines of SKILL.md):{N}")
        [print(f"  {l}") for l in files["SKILL.md"].decode("utf-8", "replace").splitlines()[:15]]

        if blocked:
            print(f"\n{R}❌ BLOCKED — security audit failed. Not installed.{N}"); sys.exit(1)

        if update:
            print(f"\n{Y}Update: this replaces {dest} (installed from {before}).{N}")
        if not approved_in_terminal(fn, name):
            print(f"{Y}Cancelled.{N}"); return

        try:
            added = install(name, files, fn, bucket)
        except Exception as e:
            print(f"{R}❌ Install failed, nothing was changed: {why(e)}{N}"); sys.exit(1)
        print(f"{G}✅ {'Updated' if update else 'Installed'} {len(files)} file(s) → {dest}{N}")
        if added:
            print(f"{G}✅ {name} added to manifest.approved_skills.{bucket}{N}")
        print(f"\n{G}Restart Claude Code to load '{name}'.{N}\n")

if __name__ == "__main__":
    main()
