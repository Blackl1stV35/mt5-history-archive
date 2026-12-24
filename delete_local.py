"""Delete local MT5 price history after the archive is confirmed.

Run:  python -I -X utf8 delete_local.py
Order: the upload must be complete; every asset must still match on GitHub; one
part is downloaded and restored as a test; only then are files removed, and only
those whose hash still equals the archived one. Paths are never printed.
"""
import glob, hashlib, json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import upload  # noqa: E402

TAR = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "System32", "tar.exe")


def manifest_rows():
    for path in sorted(glob.glob(os.path.join(upload.MANIFEST, "mt5-history-part-*.tsv"))):
        with open(path, encoding="utf-8") as h:
            for line in h:
                sha, size, part, arc = line.rstrip("\n").split("\t")
                yield sha, int(size), part, arc


def restore_test(rows):
    part = rows[0][2]
    with tempfile.TemporaryDirectory(dir=upload.STAGE) as tmp:
        res = subprocess.run(["gh", "release", "download", upload.TAG, "-R", upload.REPO, "-p", part, "-D", tmp], capture_output=True)
        if res.returncode != 0:
            raise RuntimeError("test download failed")
        out = os.path.join(tmp, "out")
        os.mkdir(out)
        if subprocess.run([TAR, "-xf", os.path.join(tmp, part), "-C", out], capture_output=True).returncode != 0:
            raise RuntimeError("test extract failed")
        want = [r for r in rows if r[2] == part]
        good = sum(upload.file_sha(os.path.join(out, arc)) == sha for sha, _, _, arc in want)
        if good != len(want):
            raise RuntimeError("restored files differ: %d of %d match" % (good, len(want)))
        return part, good


def main():
    state = upload.load_state()
    if not state.get("complete"):
        raise RuntimeError("upload is not complete")
    if "terminal64.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq terminal64.exe", "/NH"], capture_output=True, text=True).stdout:
        raise RuntimeError("MetaTrader is running")
    assets = upload.remote_assets()
    wanted = dict(state["parts"])
    wanted["manifest.tsv.zst"] = state["manifest"]
    bad = [n for n, r in wanted.items() if not upload.confirmed(assets, n, r["size"], r["sha256"])]
    if bad:
        raise RuntimeError("%d assets do not match on GitHub" % len(bad))
    rows = list(manifest_rows())
    expected = sum(r["files"] for n, r in state["parts"].items() if n.startswith("mt5-history-part-"))
    if len(rows) != expected:
        raise RuntimeError("file list has %d rows, expected %d" % (len(rows), expected))
    part, n = restore_test(rows)
    print("restore test passed: %s, %d files identical" % (part, n), flush=True)
    real = upload.server_aliases()  # archive name -> local folder
    before = shutil.disk_usage("D:/").free
    removed = kept = missing = 0
    for sha, size, _, arc in rows:
        top, alias, rest = arc.split("/", 2)
        path = os.path.join(upload.HISTORY, top, real[alias], rest)
        if not os.path.exists(path):
            missing += 1
        elif os.path.getsize(path) == size and upload.file_sha(path) == sha:
            os.remove(path)
            removed += 1
        else:
            kept += 1
    after = shutil.disk_usage("D:/").free
    print("removed %d files, kept %d that changed, %d already gone; D: free %.1f GB -> %.1f GB" % (removed, kept, missing, before / 1e9, after / 1e9), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never echo paths
        print("STOPPED:", type(exc).__name__, (str(exc) if isinstance(exc, RuntimeError) else ""), flush=True)
        sys.exit(1)
