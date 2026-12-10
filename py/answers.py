"""The answers to the requests of the page: what it sends (acquisition, channels, trigger settings, gates, slices)
turned into calls of core.py, and the results as the page takes them."""
import math, os
from pathlib import Path
import core as G

SCANS = {}                                               # the gate sums of the last scans, for the detail of a cell


def finite(v):
    if isinstance(v, dict): return {k: finite(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)): return [finite(x) for x in v]
    if isinstance(v, float) and not math.isfinite(v): return None
    return v


def parse_list(text, what):
    try: v = sorted({float(x) for x in str(text).replace(';', ',').replace(' ', ',').split(',') if x})
    except ValueError: raise ValueError(f'{what}: numbers separated by commas expected')
    if not v: raise ValueError(f'{what}: empty')
    return v


def parse_slices(text):
    out = []
    for part in str(text or '').replace(';', ',').replace('\n', ',').split(','):
        part = part.strip()
        if not part: continue
        try: lo, hi = (float(x) for x in part.replace('–', '-').split('-'))
        except ValueError: raise ValueError(f'energy slices: "{part}" is not of the form low-high')
        if hi <= lo: raise ValueError(f'energy slices: "{part}" is empty')
        out.append([lo, hi])
    return out


def do_scan(b, say):
    folder = b['folder']; cha, chb = int(b['cha']), int(b['chb'])
    if cha == chb: raise ValueError('choose two different channels for the two ends')
    info = G.describe(folder); p = G.default_params(info, cha, chb)
    trigger_params(b, p); p.update(short_ns=parse_list(b.get('short_ns', ''), 'short gates'), long_ns=parse_list(b.get('long_ns', ''), 'long gates'))
    key, d, info = G.gate_sums(folder, cha, chb, p, say); SCANS[key] = d
    while len(SCANS) > 3: SCANS.pop(next(iter(SCANS)))
    width = float(b.get('slice_width') or 500)
    if width <= 0: raise ValueError('slice width: a positive number expected')
    s = G.summary(key, d, info, cha, chb, p, parse_slices(b.get('slices')), say, width)
    s.update(params={k: p[k] for k in ('mode', 'threshold', 'cfd_fraction', 'pre_gate_ns', 'baseline_samples', 'despike')}, folder=str(folder))
    return s


def trigger_params(b, p):
    """Trigger and gate-start settings of the left panel on top of the defaults of the acquisition."""
    p.update(mode=b.get('mode', p['mode']), threshold=float(b.get('threshold', p['threshold'])), cfd_fraction=float(b.get('cfd_fraction', p['cfd_fraction'])),
             pre_gate_ns=float(b.get('pre_gate_ns', p['pre_gate_ns'])), baseline_samples=int(b.get('baseline_samples', p['baseline_samples'])), despike=bool(b.get('despike', True)))
    if p['mode'] not in ('led', 'cfd'): raise ValueError('trigger: led or cfd')
    if not 0 < p['cfd_fraction'] <= 1: raise ValueError('constant fraction: between 0 and 1')
    if p['baseline_samples'] < 4: raise ValueError('baseline: at least 4 samples')
    m = b.get('max_pairs'); p['max_pairs'] = int(float(m)) if m not in (None, '', 0, '0') else None           # empty: every pair
    if p['max_pairs'] is not None and p['max_pairs'] < 100: raise ValueError('events to read: at least 100, or empty for all')
    return p


def do_wave(b, say):
    folder = b['folder']; cha, chb = int(b['cha']), int(b['chb'])
    if cha == chb: raise ValueError('choose two different channels for the two ends')
    p = trigger_params(b, G.default_params(G.describe(folder), cha, chb))
    if b.get('short_ns'): p['short_ns'] = parse_list(b['short_ns'], 'short gates')               # lists of panel 4: their longest long gate defines the light
    if b.get('long_ns'): p['long_ns'] = parse_list(b['long_ns'], 'long gates')
    p['view_short_ns'] = float(b.get('gate_short_ns') or p['short_ns'][len(p['short_ns'])//2]); p['view_long_ns'] = float(b.get('gate_long_ns') or p['long_ns'][len(p['long_ns'])//2])
    num = lambda k: float(b[k]) if b.get(k) not in (None, '') else None; step = b.get('step', 0)
    return G.pair_view(folder, cha, chb, p, int(b.get('index', 0)), step if step == 'random' else int(step), num('lmin'), num('lmax'), say)


def do_detail(b, say):
    d = SCANS.get(b['key'])
    if d is None:
        f = G.CACHE / f"sums_{Path(str(b['key'])).name}.npz"
        if not f.exists(): raise ValueError('this scan is no longer available; scan again')
        import numpy as np
        d = SCANS[b['key']] = dict(np.load(f))
    slices = [[float(a), float(c)] for a, c in b['slices']]
    return G.detail(d, slices, int(b.get('j', 0)), int(b.get('k', 0)))


def resolve(folder):
    """What the user chose -> (acquisition path, trees or None): a CoMPASS acquisition folder, one of its subfolders
    or files (settings.xml, a list file in RAW), or a ROOT file of the collaboration DAQ (with or without #tree)."""
    folder = os.path.expanduser(str(folder).strip())
    if not folder: raise ValueError('nothing chosen')
    if G._source(folder)[0]: return folder, None
    base = folder.split('#')[0]
    if base.lower().endswith('.root') and os.path.isfile(base):
        trees = G.DQ.trees_in(base)
        if trees: return (folder if '#' in folder else f'{base}#{trees[0]}'), trees
    p = Path(base)
    for q in (p, p.parent, p.parent.parent):                                  # the folder itself, or the acquisition above a chosen file or subfolder
        if G.is_acquisition(q): return str(q), None
    raise ValueError(f'{p.name}: neither a CoMPASS acquisition (a folder with settings.xml and RAW) nor a ROOT file with dta / dtb waveforms')


def answer(path, body):
    """The requests that are answered at once: state, open, params, clear_cache."""
    if path == '/api/state':
        return dict(shorts=list(G.SHORT_NS), longs=list(G.LONG_NS), cache=str(G.CACHE), cache_mb=round(G.cache_size_mb()), cache_limit_mb=G.CACHE_LIMIT_MB)
    if path == '/api/open':
        folder, trees = resolve(body['folder']); base = folder.split('#')[0]
        info = G.describe(folder); wf = [c['channel'] for c in info['channels'] if c['samples'] > 0]
        cha, chb = (wf + wf)[:2] if len(wf) < 2 else ((0, 2) if 0 in wf and 2 in wf else wf[:2]) if wf else (None, None)
        info['defaults'] = G.default_params(info, cha, chb) if len(wf) >= 2 else None; info['pair'] = [cha, chb]
        if trees: info['trees'] = [dict(tree=t, path=f'{base}#{t}') for t in trees]
        return info
    if path == '/api/params': return G.default_params(G.describe(body['folder']), int(body['cha']), int(body['chb']))
    if path == '/api/clear_cache':
        n = 0
        for f in G.CACHE.glob('*'):
            if f.is_file() and f.suffix in ('.npz', '.npy', '.json'): f.unlink(); n += 1
        SCANS.clear()
        return dict(removed=n)
    raise KeyError(path)
