"""Answers of the judges kept across runs: the same question asked again, with the same images and the same model, is
answered as it was the first time. A rerun of a document then changes only where the questions changed (11-03: two
full runs of the same 26 documents differed on 9 of them; jev answered 4 of 3,986 identical questions otherwise, all
with no option above 0.6, and Gemini gave other letters for the same sheets and items in 6 of the 9, which sent the
L1-3 executors new issues after every rerun; 文浩 11-04 chose this cache). The directory is the caller's: --cache DIR,
else $MINERU_PLUS_CACHE, else the role's config entry "cache"; without any of them nothing is kept. One file per
answer, named by the hash of what was asked, under DIR/<role>/.

The key: for the decision judge (jev) the model name, the question, its options and the images; for the page judge
what its backend gives as key_info() (command and model name, the prompt head, and the sampling settings the backend
sets), the question and the hashes of the sheets. Not in the key: the gateway's weights behind one model name and the
prompt template of the jev helper (jev-call); when they change, the directory is cleared by hand. Answers are read
whatever their age: a time limit is the caller's clearing threshold, not a reading one. Hits and misses per judge are
counted in the run's report.json (judge_cache)."""
import collections, hashlib, json, os, threading
from pathlib import Path
from .. import config

COUNTS = collections.Counter()      # (role, "from cache" | "asked") in this process

ENV = "MINERU_PLUS_CACHE"
_chosen = None          # the --cache option of this run


def use(d):
    global _chosen
    _chosen = d


def directory(role):
    d = _chosen or os.environ.get(ENV)
    if not d:
        try:
            d = config.role(role).get("cache")
        except config.ConfigError:
            return None
    return Path(d).expanduser() / role if d else None


def key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def judge_info(backend):
    """the part of the key naming the judge: its key_info() where the backend has one, else info()"""
    f = getattr(backend, "key_info", None)
    return f() if f else backend.info()


def get(d, k):
    if d is None:
        return None
    p = d / k[:2] / (k + ".json")
    try:
        v = json.loads(p.read_text())
    except (OSError, ValueError):
        COUNTS[(d.name, "asked")] += 1
        return None
    COUNTS[(d.name, "from cache")] += 1
    return v


def counts():
    """{role: {"from cache": n, "asked": n}} of this process; asked = looked up and not found"""
    out = {}
    for (role, k), n in sorted(COUNTS.items()):
        out.setdefault(role, {"from cache": 0, "asked": 0})[k] = n
    return out


def put(d, k, value):
    if d is None:
        return
    p = d / k[:2] / (k + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False))
    os.replace(tmp, p)
