"""Archive MT5 price history into private GitHub release assets. Resumable.

Run:  python -I -X utf8 upload.py
Packs price files only (.hcc, .hc, .tkc, ticks.dat); account caches, mail and
trade records are left out. Folder names under the history root are never
printed (they carry broker server names).
"""
import hashlib, io, json, os, subprocess, sys, tarfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "Blackl1stV35/mt5-history-archive"
TAG = "history-2026-12-24"
HISTORY = "D:/MT5_history"
PULLS = [
    ("workspace/mt5-edge-discovery/data", "D:/Workspace/mt5-edge-discovery/data"),
    ("workspace/mt5-edge-research/data", "D:/Workspace/mt5-edge-research/data"),
    ("workspace/mt5-edge-research/archive", "D:/Workspace/mt5-edge-research/archive"),
    ("workspace/mt5-ohlcv-hybrid-nn/data", "D:/Workspace/mt5-ohlcv-hybrid-nn/data"),
    ("workspace/hft-poc/data", "D:/Workspace/hft-poc/data"),
    ("ftmo-research", "C:/Users/user/ftmo-research"),
]
PULL_EXT = (".csv", ".parquet", ".npz", ".npy", ".feather")
SKIP_NAME = ("account", "credential", "token", "secret", "login", "password")
PART_RAW = 1_800_000_000  # raw bytes per part, so an asset stays under 2 GiB
STATE = os.path.join(HERE, "state.json")
STAGE = os.path.join(HERE, "stage")
MANIFEST = os.path.join(HERE, "manifest")


ALIAS = os.path.join(HERE, "alias.json")  # local only: archive name -> real server folder


def server_aliases():
    """Broker server folders are renamed server-1, server-2 ... in the archive."""
    if os.path.exists(ALIAS):
        with open(ALIAS, encoding="utf-8") as h:
            return json.load(h)
    real = sorted(os.listdir(os.path.join(HISTORY, "bases")))
    table = {"server-%d" % (i + 1): name for i, name in enumerate(real)}
    with open(ALIAS, "w", encoding="utf-8") as h:
        json.dump(table, h)
    return table


def archive_name(rel, aliases):
    parts = rel.split("/")
    if len(parts) < 3 or parts[0] != "bases" or parts[1] not in aliases:
        raise RuntimeError("unexpected history layout")  # never upload an unrenamed path
    return "/".join(["bases", aliases[parts[1]]] + parts[2:])


def history_files():
    to_alias = {real: alias for alias, real in server_aliases().items()}
    out = []
    for d, _, fs in os.walk(HISTORY):
        for f in fs:
            ext = os.path.splitext(f)[1].lower()
            if ext in (".hcc", ".hc", ".tkc") or f.lower() == "ticks.dat":
                p = os.path.join(d, f)
                rel = os.path.relpath(p, HISTORY).replace("\\", "/")
                out.append((archive_name(rel, to_alias), p, os.path.getsize(p)))
    return sorted(out)


def names_server(path):
    """Index files that carry a hash of the broker server name stay out."""
    if not path.lower().endswith(".csv"):
        return False
    with open(path, "rb") as h:
        return b"server_sha256" in h.readline().lower()


def pull_files():
    out = []
    for prefix, root in PULLS:
        for d, ds, fs in os.walk(root):
            ds[:] = [x for x in ds if x not in (".git", ".venv", "venv", "node_modules", "__pycache__", "config")]
            for f in fs:
                low = f.lower()
                if low.endswith(PULL_EXT) and not any(s in low for s in SKIP_NAME):
                    p = os.path.join(d, f)
                    if names_server(p):
                        continue
                    rel = os.path.relpath(p, root).replace("\\", "/")
                    out.append((prefix + "/" + rel, p, os.path.getsize(p)))
    return sorted(out)


def plan():
    parts, cur, size = [], [], 0
    for item in history_files():
        if cur and size + item[2] > PART_RAW:
            parts.append(cur)
            cur, size = [], 0
        cur.append(item)
        size += item[2]
    if cur:
        parts.append(cur)
    named = [("mt5-history-part-%03d.tar.zst" % (i + 1), p) for i, p in enumerate(parts)]
    named.append(("research-pulls.tar.zst", pull_files()))
    return named


def load_state():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as h:
            return json.load(h)
    return {"parts": {}}


def save_state(state):
    with open(STATE + ".tmp", "w", encoding="utf-8") as h:
        json.dump(state, h, indent=1)
    os.replace(STATE + ".tmp", STATE)


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def build(name, items):
    out = os.path.join(STAGE, name)
    proc = subprocess.Popen(["zstd", "-9", "-T4", "-q", "-f", "-o", out], stdin=subprocess.PIPE)
    lines = []
    with tarfile.open(fileobj=proc.stdin, mode="w|") as tar:
        for arc, path, _ in items:
            with open(path, "rb") as f:
                data = f.read()
            info = tarfile.TarInfo(arc)
            info.size = len(data)
            info.mtime = int(os.path.getmtime(path))
            tar.addfile(info, io.BytesIO(data))
            lines.append("%s\t%d\t%s\t%s\n" % (hashlib.sha256(data).hexdigest(), len(data), name, arc))
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("zstd failed")
    if subprocess.run(["zstd", "-t", "-q", out]).returncode != 0:
        raise RuntimeError("zstd test failed")
    with open(os.path.join(MANIFEST, name + ".tsv"), "w", encoding="utf-8") as h:
        h.writelines(lines)
    return out


def remote_assets():
    rel = subprocess.run(["gh", "api", "repos/%s/releases/tags/%s" % (REPO, TAG)], capture_output=True, text=True, encoding="utf-8")
    if rel.returncode != 0:
        raise RuntimeError("release lookup failed")
    rid = json.loads(rel.stdout)["id"]
    res = subprocess.run(["gh", "api", "--paginate", "repos/%s/releases/%d/assets?per_page=100" % (REPO, rid)], capture_output=True, text=True, encoding="utf-8")
    if res.returncode != 0:
        raise RuntimeError("asset list failed")
    text = res.stdout.replace("][", ",")
    return {a["name"]: a for a in json.loads(text)}


def upload(path):
    res = subprocess.run(["gh", "release", "upload", TAG, path, "-R", REPO, "--clobber"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        print("  upload error:", res.stderr.strip().splitlines()[-1:] or "unknown", flush=True)
    return res.returncode == 0


def confirmed(assets, name, size, sha):
    a = assets.get(name)
    return bool(a) and a.get("state") == "uploaded" and a.get("size") == size and a.get("digest") in (None, "sha256:" + sha)


def send(path, name, tries=5):
    size, sha = os.path.getsize(path), file_sha(path)
    for attempt in range(1, tries + 1):
        t = time.time()
        ok = upload(path)
        try:
            assets = remote_assets()
        except Exception as exc:
            print("  check failed:", type(exc).__name__, flush=True)
            assets = {}
        if ok and confirmed(assets, name, size, sha):
            return size, sha, size / 1e6 / max(time.time() - t, 0.1), assets[name].get("digest") is not None
        print("  retry", attempt, "of", tries, flush=True)
        time.sleep(30 * attempt)
    raise RuntimeError("upload not confirmed")


def main():
    os.makedirs(STAGE, exist_ok=True)
    os.makedirs(MANIFEST, exist_ok=True)
    state = load_state()
    if state.get("complete") and "--again" not in sys.argv:
        # after the local files are deleted, a rerun would overwrite the file list
        print("already complete; nothing to do")
        return
    parts = plan()
    total_raw = sum(i[2] for _, items in parts for i in items)
    print("parts %d, files %d, raw GB %.2f" % (len(parts), sum(len(i) for _, i in parts), total_raw / 1e9), flush=True)
    assets = remote_assets()
    done_raw = 0
    started = time.time()
    sent_raw = 0
    for n, (name, items) in enumerate(parts, 1):
        raw = sum(i[2] for i in items)
        rec = state["parts"].get(name)
        if rec and confirmed(assets, name, rec["size"], rec["sha256"]) and rec["files"] == len(items) and rec["raw"] == raw:
            done_raw += raw
            continue
        path = build(name, items)
        size, sha, speed, digest_checked = send(path, name)
        state["parts"][name] = {"size": size, "sha256": sha, "files": len(items), "raw": raw, "digest_checked": digest_checked}
        save_state(state)
        os.remove(path)
        done_raw += raw
        sent_raw += raw
        eta = (total_raw - done_raw) / max(sent_raw / (time.time() - started), 1)
        print("part %d/%d ok, %.0f MB at %.1f MB/s, %.0f%% of raw done, about %.0f min left" % (n, len(parts), size / 1e6, speed, 100 * done_raw / total_raw, eta / 60), flush=True)
    # one manifest of every file, itself an asset
    mpath = os.path.join(STAGE, "manifest.tsv.zst")
    proc = subprocess.Popen(["zstd", "-9", "-q", "-f", "-o", mpath], stdin=subprocess.PIPE)
    for name, _ in parts:
        with open(os.path.join(MANIFEST, name + ".tsv"), "rb") as h:
            proc.stdin.write(h.read())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("zstd failed")
    size, sha, _, digest_checked = send(mpath, "manifest.tsv.zst")
    state["manifest"] = {"size": size, "sha256": sha, "digest_checked": digest_checked}
    state["complete"] = True
    save_state(state)
    os.remove(mpath)
    print("COMPLETE: %d parts and the manifest confirmed on GitHub" % len(parts), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never echo paths
        print("STOPPED:", type(exc).__name__, (str(exc) if isinstance(exc, RuntimeError) else ""), flush=True)
        sys.exit(1)
