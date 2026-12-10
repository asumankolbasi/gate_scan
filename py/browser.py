"""The Python side of the page: the analysis run inside the browser (Pyodide).

Three things are set here for the code of core.py, compass.py, ddaq.py and fitpool.py:
- ROOT does not run in a browser. The page reads the description of the trees with JSROOT and hands it over
  (register); the baskets are then read with numpy (baskets.py) from the files the user chose, which the page makes
  visible as read-only files. Nothing leaves the computer.
- The fits cannot run in processes of their own. When fits are needed the request stops (NeedFits), the page
  has them done by its fit workers (pending, fitted) and repeats the request, which then finds the results.
- A request of the page is answered directly (call).

Settings, pairing, integration, slices, separation test and the answers are those of core.py and answers.py."""
import json, traceback
import numpy as np
import answers as A
import backend
import baskets as B
import compass as C
import core as G
import ddaq as DQ
import fitpool

G.CHUNK = 5000                                           # smaller chunks than on a computer with ROOT: less memory at once
G.CACHE_LIMIT_MB = 150.0                                 # the cache lies in memory here and is gone when the page is closed
backend.Source.chunk = 2048                              # frames at a time: less memory at once than on a computer
G.SOURCES.append(backend.Source())                       # frame files of the back-end: read directly, no ROOT involved
INDEX = {}                                               # file -> tree -> branch -> description for baskets.py
ENTRIES = {}                                             # (file, tree) -> entries


# ---------------------------------------------------------------- files
def register(path, text):
    """Description of the trees of one ROOT file, as the page read it: {tree: {entries, branches: {name: {title,
    seek, nbytes, first}}}}. Branches of a kind baskets.py does not read are left out."""
    trees = {}
    for tree, t in json.loads(text).items():
        trees[tree] = {}; ENTRIES[path, tree] = int(t['entries'])
        for name, b in t['branches'].items():
            skip = 0
            if b.get('cls', 'TBranch') == 'TBranch':
                try: dtype, counted = B.leaf_dtype(b['title'])
                except ValueError: continue
            elif b.get('classname') == 'TArrayS': dtype, counted, skip = '>i2', True, 4          # the length in four bytes, then the samples
            else: continue
            if b.get('loose') or len(b['seek']) != len(b['nbytes']) or len(b['first']) != len(b['seek']): continue
            trees[tree][name] = dict(seek=b['seek'], nbytes=b['nbytes'], first=list(b['first']) + [int(t['entries'])], dtype=dtype, counted=counted, skip=skip)
    INDEX[path] = trees


def forget():
    INDEX.clear(); ENTRIES.clear()


def _branch(file, tree, name):
    try: return INDEX[str(file)][tree][name]
    except KeyError: raise ValueError(f'{str(file).rsplit("/", 1)[-1]}: the branch {name} of the tree {tree} cannot be read here')


def trees_in(file):
    t = INDEX.get(str(file), {})
    return [n for n in DQ.TREES if n in t and 'trace1' in t[n] and 'channel' in t[n] and t[n]['channel']['first'][-1] > 0]


def table(file, tree, names, entries=0):
    with open(file, 'rb') as f: return {n: B.column(f, _branch(file, tree, n), entries) for n in names}


def read(file, tree, entries, ns):
    with open(file, 'rb') as f: return B.rows(f, _branch(file, tree, 'trace1'), entries, ns)


DQ.trees_in, DQ.table, DQ.read = trees_in, table, read


# CoMPASS list files
def tree_name(path):
    name = next((n for n in C.ROOT_TREES if n in INDEX.get(str(path), {})), None)
    if not name: raise ValueError(f'{str(path).rsplit("/", 1)[-1]}: no CoMPASS list tree')
    return name


def tree_info(p):
    tree = tree_name(p); t = INDEX[str(p)][tree]
    if 'Samples' not in t or not t['Samples'].get('skip'): return ENTRIES[str(p), tree], 0
    with open(p, 'rb') as f: return ENTRIES[str(p), tree], B.first_length(f, t['Samples'])


def samples(file, tree, entries, ns):
    with open(file, 'rb') as f: return B.rows(f, _branch(file, tree, 'Samples'), entries, ns)


def read_root(path, limit=0, tree=None):
    name = tree or tree_name(path); found = C.list_columns(list(INDEX[str(path)][name]), path, name)
    with open(path, 'rb') as f: return {v: B.column(f, _branch(path, name, b), limit).astype(np.int64) for b, v in found.items()}


G.tree_name, G.tree_info, G.samples, C.read_root = tree_name, tree_info, samples, read_root


# ---------------------------------------------------------------- fits
class NeedFits(Exception):
    pass


FITS = {}; PENDING = []


def _name(job):
    y, shift = job
    return np.asarray(y, np.int64).tobytes(), float(shift)


def fit_many(jobs, progress=None):
    """Results of the fits if the page has had them done already, else NeedFits with the missing ones in PENDING."""
    names = [_name(j) for j in jobs]; missing = {}
    for n, j in zip(names, jobs):
        if n not in FITS: missing[n] = j
    if missing: PENDING[:] = list(missing.values()); raise NeedFits()
    return [dict(FITS[n]) if FITS[n] else None for n in names]


def pending():
    """The fits the last request stopped for: [[histogram, shift], ...]."""
    return json.dumps([[np.asarray(y).tolist(), float(s)] for y, s in PENDING])


def fitted(text):
    """Results of the pending fits, in their order."""
    while len(FITS) > 6000: FITS.pop(next(iter(FITS)))
    for job, r in zip(PENDING, json.loads(text)): FITS[_name(job)] = r
    PENDING.clear()


fitpool.fit_many = fit_many


# ---------------------------------------------------------------- requests
def call(path, text, say):
    """One request of the page: {'ok': answer}, {'error': message} or {'fits': n}
    when fits have to be done first."""
    body = json.loads(text or '{}')
    try:
        if path == '/api/scan': r = A.do_scan(body, say)
        elif path == '/api/detail': r = A.do_detail(body, say)
        elif path == '/api/wave': r = A.do_wave(body, say)
        elif path in ('/api/state', '/api/open', '/api/params', '/api/clear_cache'): r = A.answer(path, body)
        else: raise ValueError(f'unknown request {path}')
        return json.dumps(dict(ok=A.finite(r)), default=float)
    except NeedFits: return json.dumps(dict(fits=len(PENDING)))
    except ValueError as e: return json.dumps(dict(error=str(e)))
    except Exception as e:                                       # noqa: BLE001  (reported to the page)
        traceback.print_exc(); return json.dumps(dict(error=f'{type(e).__name__}: {e}'))
