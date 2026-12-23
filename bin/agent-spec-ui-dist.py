#!/usr/bin/env python3
"""The dashboard bundle (bin/aspec_platform/ui/dist) is not in git (H-084). This puts it in place.

    agent-spec-ui-dist.py ensure [--force]   install.sh calls this; never fails the install
    agent-spec-ui-dist.py check              exit 1 when the bundle is missing or stale
    agent-spec-ui-dist.py pack OUT_DIR       CI: dashboard-dist.tar.gz and its .sha256 for a release

`ensure` keeps a bundle whose stamp (dist/.ui-src-tree, the git tree id of ui-src/ it was built
from) matches this checkout. Otherwise it builds with npm when Node is on PATH, and downloads the
release asset (sha256-checked) when it is not or the build fails. AGENT_SPEC_UI=build|download|skip
forces one path; AGENT_SPEC_UI_URL overrides the asset URL (file:// works, for tests and mirrors).
Stdlib only.
"""
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI_SRC = os.path.join(REPO, "ui-src")
DIST = os.path.join(REPO, "bin", "aspec_platform", "ui", "dist")
STAMP = ".ui-src-tree"
ASSET = "dashboard-dist.tar.gz"
RELEASES = "https://github.com/pawanraocse/agent-spec/releases"
MAX_ASSET_BYTES = 64 * 1024 * 1024


def _say(msg):
    print("  dashboard: " + msg)


def source_tree():
    """The git tree id of ui-src/ at HEAD; None outside a git checkout."""
    try:
        out = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD:ui-src"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None


def built_tree():
    try:
        with open(os.path.join(DIST, STAMP), encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def status():
    """('ok'|'missing'|'stale', reason)."""
    if not os.path.isfile(os.path.join(DIST, "index.html")):
        return "missing", "no bundle"
    want = source_tree()
    if want is None:
        return "ok", "not a git checkout; keeping the bundle"
    have = built_tree()
    if have == want:
        return "ok", "built from this ui-src"
    return "stale", "built from %s, ui-src is %s" % ((have or "an unknown tree")[:10], want[:10])


def _write_stamp(tree):
    if tree:
        with open(os.path.join(DIST, STAMP), "w", encoding="utf-8") as fh:
            fh.write(tree + "\n")


def build():
    npm = shutil.which("npm")
    if not npm or not os.path.isfile(os.path.join(UI_SRC, "package.json")):
        return False, "npm not found"
    steps = []
    if not os.path.isdir(os.path.join(UI_SRC, "node_modules")):
        steps.append([npm, "ci", "--no-audit", "--no-fund"])
    steps.append([npm, "run", "-s", "build"])
    for cmd in steps:
        try:
            res = subprocess.run(cmd, cwd=UI_SRC, capture_output=True, text=True, timeout=900)
        except (OSError, subprocess.SubprocessError) as exc:
            return False, "%s: %s" % (" ".join(cmd[1:3]), exc)
        if res.returncode != 0:
            tail = (res.stderr or res.stdout).strip().splitlines()[-1:] or ["exit %d" % res.returncode]
            return False, "%s failed: %s" % (" ".join(cmd[1:3]), tail[0][:200])
    if not os.path.isfile(os.path.join(DIST, "index.html")):
        return False, "build wrote no index.html"
    _write_stamp(source_tree())
    return True, "built with npm"


def _version():
    try:
        with open(os.path.join(REPO, "VERSION"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return None


def _fetch(url):
    with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 - https release or an explicit override
        data = resp.read(MAX_ASSET_BYTES + 1)
    if len(data) > MAX_ASSET_BYTES:
        raise ValueError("asset over %d bytes" % MAX_ASSET_BYTES)
    return data


def _urls():
    if os.environ.get("AGENT_SPEC_UI_URL"):
        return [os.environ["AGENT_SPEC_UI_URL"]]
    out = []
    if _version():
        out.append("%s/download/v%s/%s" % (RELEASES, _version(), ASSET))
    out.append("%s/latest/download/%s" % (RELEASES, ASSET))
    return out


def unpack(data, dest):
    """Extract a bundle into `dest` (replaced). Only plain files and folders under the root."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)  # a fresh clone has no ui/: nothing in it is tracked
    tmp = tempfile.mkdtemp(prefix=".dist-", dir=os.path.dirname(dest))
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            for m in tar.getmembers():
                name = os.path.normpath(m.name)
                if name.startswith(("..", "/")) or os.path.isabs(name) or not (m.isfile() or m.isdir()):
                    raise ValueError("unsafe entry in bundle: %s" % m.name)
                target = os.path.join(tmp, name)
                if m.isdir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with tar.extractfile(m) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
        if not os.path.isfile(os.path.join(tmp, "index.html")):
            raise ValueError("bundle has no index.html")
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(tmp, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def download():
    errors = []
    for url in _urls():
        try:
            data = _fetch(url)
            want = _fetch(url + ".sha256").decode("ascii", "replace").split()[0].lower()
            got = hashlib.sha256(data).hexdigest()
            if got != want:
                raise ValueError("sha256 mismatch: got %s, release says %s" % (got[:12], want[:12]))
            unpack(data, DIST)
        except Exception as exc:  # noqa: BLE001 - each URL's failure is reported, then the next is tried
            errors.append("%s: %s" % (url.rsplit("/", 3)[-3] if "://" in url else url, exc))
            continue
        note = "downloaded %s" % url.rsplit("/", 2)[-2]
        have, src = built_tree(), source_tree()
        if have and src and have != src:
            note += " (built from a different ui-src than this checkout; build with Node to match)"
        return True, note
    return False, "; ".join(errors) or "no URL"


def ensure(force=False):
    mode = os.environ.get("AGENT_SPEC_UI", "auto").strip().lower()
    state, why = status()
    if mode == "skip":
        _say("skipped (AGENT_SPEC_UI=skip); %s" % why)
        return 0
    if state == "ok" and not force:
        _say("up to date (%s)" % why)
        return 0
    if state == "stale":
        _say("stale: %s" % why)
    tries = {"build": [build], "download": [download]}.get(mode, [build, download])
    reasons = []
    for step in tries:
        ok, msg = step()
        if ok:
            _say(msg)
            return 0
        reasons.append(msg)
    if state == "stale":
        _say("kept the stale bundle (%s)" % "; ".join(reasons))
    else:
        _say("not installed (%s). Hooks, skills and the CLIs work without it; build later with "
             "(cd ui-src && npm ci && npm run build)" % "; ".join(reasons))
    return 0


def pack(out_dir):
    if not os.path.isfile(os.path.join(DIST, "index.html")):
        print("no bundle to pack; build first", file=sys.stderr)
        return 1
    if not built_tree():
        _write_stamp(source_tree())
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, ASSET)
    with tarfile.open(path, "w:gz") as tar:
        for root, dirs, files in os.walk(DIST):
            dirs.sort()
            for f in sorted(files):
                full = os.path.join(root, f)
                tar.add(full, arcname=os.path.relpath(full, DIST), recursive=False)
    digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
    with open(path + ".sha256", "w") as fh:
        fh.write("%s  %s\n" % (digest, ASSET))
    print(path)
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "ensure":
        return ensure(force="--force" in argv[1:])
    if cmd == "check":
        state, why = status()
        print("%s: %s" % (state, why))
        return 0 if state == "ok" else 1
    if cmd == "pack" and len(argv) == 2:
        return pack(argv[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
