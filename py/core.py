"""Gate scan on measured waveforms.

Every stored pulse of the two ends of a scintillator bar is integrated with each short and each long gate of two
lists, and the neutron-gamma figure of merit of PSD = 1 - Qshort/Qlong is fitted per slice of light.

Sources: a CoMPASS acquisition (CAEN DPP-PSD, ROOT list files with a Samples branch; compass.py), a tree of the
collaboration's acquisition files ("<file>.root#dta" or "#dtb"; ddaq.py).

Everything shown comes from the stored waveforms. The charges and gates stored by the digitizer are not used; of
the list columns only the time stamps (pairing of the two ends) and the flags (dropping saturated, piled-up and
rejected records) are. The light of a pair is sqrt(Q_A*Q_B) of the long-gate sums with the longest long gate of
the scan, the same for all scanned gates, so that a light slice holds the same pairs for all gates; where input
range and charge sensitivity are known it is given in charge channels of the digitizer (light_factors()).

Nothing is written to the acquisitions. Waveforms are read from the files each time and are not copied. Paired list
columns, gate sums, light and fits are cached in the folder cache/ beside this file, kept below CACHE_LIMIT_MB by
removing the files not used for longest."""
import glob, hashlib, json, os, re, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pulse as P                                        # noqa: E402
import compass as C                                      # noqa: E402
import fitpool                                           # noqa: E402
import ddaq as DQ                                        # noqa: E402

CACHE = HERE / 'cache'
SHORT_NS = (20, 30, 40, 50, 60, 70, 80, 100, 120)        # default gate lists, ns
LONG_NS = (100, 150, 200, 250, 300, 450, 550, 700, 850)
PAIR_WINDOW_PS = 20000

CHUNK = 20000


# ---------------------------------------------------------------- reading the ROOT list files
# How the files are read depends on where the code runs; these three are set from outside (browser.py in the page):
# tree_name(path) -> name of the list tree of a CoMPASS file; tree_info(path) -> (entries, length of the first non-empty
# Samples array, 0 without waveforms); samples(file, tree, entries, ns) -> Samples of the given entries (ascending) as an
# int16 array (n, ns), cut or zero padded. compass.read_root and three functions of ddaq are set in the same way.
def _no_reader(*a, **k):
    raise RuntimeError('no reader of ROOT files has been set')


tree_name = tree_info = samples = _no_reader


# ---------------------------------------------------------------- acquisitions and their settings
def is_acquisition(folder):
    p = Path(folder)
    return (p / 'settings.xml').is_file() and (p / 'RAW').is_dir()


def _f(v, default=None):
    try: return float(v)
    except (TypeError, ValueError): return default


def _lead(text):
    """Leading number of a settings token ('0.5', '40_FC_LSB_VPP'), or None."""
    m = re.match(r'\s*([0-9]+(?:\.[0-9]+)?)', text or '')
    return float(m.group(1)) if m else None


def channel_settings(settings, ch):
    s = settings['channels'].get(ch, {}); pol = s.get('SRV_PARAM_CH_POLARITY') or 'POLARITY_NEGATIVE'
    return dict(polarity='positive' if 'POSITIVE' in pol else 'negative', discriminator=(s.get('SRV_PARAM_CH_DISCR_MODE') or '').replace('DISCR_MODE_', ''),
                threshold_lsb=_f(s.get('SRV_PARAM_CH_THRESHOLD')), cfd_fraction=(s.get('SRV_PARAM_CH_CFD_FRACTION') or '').replace('CFD_FRACTLIST_', ''),
                long_ns=_f(s.get('SRV_PARAM_CH_GATE')), short_ns=_f(s.get('SRV_PARAM_CH_GATESHORT')), pre_gate_ns=_f(s.get('SRV_PARAM_CH_GATEPRE')),
                pre_trigger_ns=_f(s.get('SRV_PARAM_CH_PRETRG')), input_range=(s.get('SRV_PARAM_CH_INDYN') or '').replace('INDYN_', '').replace('_VPP', ' Vpp').replace('_', '.'),
                charge_sensitivity=(s.get('SRV_PARAM_CH_ENERGY_COARSE_GAIN') or '').replace('CHARGESENS_', '').replace('_LSB_VPP', '').replace('_', ' ').lower(),
                vpp=_lead(( s.get('SRV_PARAM_CH_INDYN') or '').replace('INDYN_', '').replace('_VPP', '').replace('_', '.')), fc_per_channel=_lead((s.get('SRV_PARAM_CH_ENERGY_COARSE_GAIN') or '').replace('CHARGESENS_', '')))


# Further kinds of acquisition can be added from outside as objects in SOURCES. Such a source holds both ends in every
# record, so there is nothing to pair: claims(path) -> its own name for the acquisition, or None; describe(name) -> as
# describe() below; sig(name) -> identity of the files; pairs(name) -> number of records; waves(name, a, b) ->
# ({channel: raw samples of the records a..b-1}, records to drop); chunk = records read at a time.
SOURCES = []


def _source(path):
    for s in SOURCES:
        name = s.claims(path)
        if name: return s, name
    return None, None


def describe(folder):
    """Settings and record counts of the channels that have list files in RAW/ (CoMPASS), or of the channels of a
    tree of a collaboration file (ddaq.describe)."""
    src, name = _source(folder)
    if src: return src.describe(name)
    if DQ.split(folder): return DQ.describe(os.path.expanduser(str(folder)))
    folder = Path(folder).expanduser()
    if not is_acquisition(folder): raise ValueError(f'{folder}: not a CoMPASS acquisition folder (settings.xml and RAW/ expected)')
    st = C.read_settings(folder / 'settings.xml'); files = {ch: [p for p in ps if p.suffix.lower() == '.root'] for ch, ps in C.list_files(folder / 'RAW').items()}
    files = {ch: ps for ch, ps in files.items() if ps and ch >= 0}
    if not files: raise ValueError(f'{folder.name}: no per-channel ROOT list files in RAW/ (DataR_CH<n>@... .root)')
    chans = []; dt = _f(st['board'].get('sampleTime'), 2000.0)/1000.0
    for ch, ps in sorted(files.items()):
        n = 0; ns = 0
        for p in ps:
            k, m = tree_info(p); n += k; ns = max(ns, m)
        chans.append(dict(channel=ch, records=n, samples=ns, files=[p.name for p in ps], **channel_settings(st, ch)))
    info = C.read_runinfo(folder / 'run.info') if (folder / 'run.info').is_file() else {}
    return dict(path=str(folder), name=folder.name, kind='compass', board=st['board'].get('modelName'), bits=int(_f(st['board'].get('adcBitCount'), 14)), sample_ns=dt, channels=chans,
                start=info.get('time.start'), real=info.get('time.real'))


def _sig(folder, chans):
    """Identity of the list files of the two channels: names, sizes and modification times."""
    src, name = _source(folder)
    if src: return src.sig(name)
    if DQ.split(folder): return DQ.sig(folder)
    files = C.list_files(Path(folder) / 'RAW'); rows = []
    for ch in chans:
        for p in files.get(ch, []):
            if p.suffix.lower() == '.root': s = p.stat(); rows.append((p.name, s.st_size, int(s.st_mtime)))
    return rows


def _key(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:14]


# ---------------------------------------------------------------- pairs of the two ends
def _first(out, n):
    """The first n pairs of a pairs dictionary (per-pair arrays cut, counters kept)."""
    m = len(out['t'])
    return out if not n or m <= n else {k: (v[:n] if getattr(v, 'ndim', 0) == 1 and len(v) == m else v) for k, v in out.items()}


def load_pairs(folder, cha, chb, progress=None, limit=None):
    """Pairs of the two ends: time and where each record of the pair is found, with counters. CoMPASS: mutually unique
    within 20 ns, records with a bad flag or zero energy dropped. With a limit only the
    first `limit` pairs are returned, and only the start of the list files is read (four records per wanted pair and
    channel), so that a very large acquisition opens quickly."""
    limit = int(limit) if limit else None; src, name = _source(folder)
    if src:                                                                    # every record is a pair
        n = src.pairs(name); n = min(n, limit) if limit else n
        return dict(t=np.arange(n, dtype=float), raw_pairs=np.array(n), saturated_pairs=np.array(0), records=np.array([n, n]))
    if DQ.split(folder):
        key = CACHE / f"pairs_{_key([os.path.expanduser(str(folder)), cha, chb, _sig(folder, (cha, chb)), 'ddaq2', limit])}.npz"
        if cached(key): return dict(np.load(key))
        if progress: progress('pairing the two channels by their time stamps')
        out = _first(DQ.pairs(os.path.expanduser(str(folder)), cha, chb, C.match, limit), limit); store(key, lambda f: np.savez(f, **out))
        return out
    folder = Path(folder).expanduser(); key = CACHE / f"pairs_{_key([str(folder), cha, chb, _sig(folder, (cha, chb)), 'v2', limit])}.npz"
    if cached(key): return dict(np.load(key))
    files = C.list_files(folder / 'RAW'); cols = []
    for ch in (cha, chb):
        ps = [p for p in files.get(ch, []) if p.suffix.lower() == '.root']
        if not ps: raise ValueError(f'CH{ch}: no ROOT list file in {folder.name}/RAW')
        parts = []; want = 4*limit + 50000 if limit else 0
        for fi, p in enumerate(ps):
            if progress: progress(f'CH{ch}: reading the list columns of {p.name}')
            d = C.read_root(p, limit=want)
            d['file'] = np.full(len(d['t_ps']), fi, np.int64); d['entry'] = np.arange(len(d['t_ps']), dtype=np.int64); parts.append(d)
            if limit:
                want -= len(d['t_ps'])
                if want <= 0: break
        d = {k: np.concatenate([q[k] for q in parts]) for k in parts[0]}; d['t_ps'] = C.unwrap(d['t_ps'])[0]
        o = np.argsort(d['t_ps'], kind='stable'); cols.append({k: v[o] for k, v in d.items()})
    a, b = cols; ia, ib = C.match(a['t_ps'], b['t_ps'], PAIR_WINDOW_PS)
    bad = ((a['flags'][ia] & C.BAD_FLAGS) != 0) | ((b['flags'][ib] & C.BAD_FLAGS) != 0); sat = (((a['flags'][ia] | b['flags'][ib]) & (0x80 | 0x400)) != 0)
    ok = (a['energy'][ia] > 0) & (b['energy'][ib] > 0) & ~bad; ia, ib = ia[ok], ib[ok]; t0 = min(a['t_ps'][0], b['t_ps'][0]) if len(a['t_ps']) and len(b['t_ps']) else 0
    out = _first(dict(t=(a['t_ps'][ia] - t0)/1e12, file0=a['file'][ia], entry0=a['entry'][ia], file1=b['file'][ib], entry1=b['entry'][ib],
                      records=np.array([len(a['t_ps']), len(b['t_ps'])]), raw_pairs=np.array(len(ok)), saturated_pairs=np.array(int(sat.sum())), flagged_pairs=np.array(int(bad.sum()))), limit)
    store(key, lambda f: np.savez(f, **out))
    return out


class PairedWaves:
    """Raw samples (int16) of the pairs of one end, read from the ROOT list files when asked for. Nothing is copied to
    disk: a copy of the waveforms was the largest part of the cache (about 2 kB per pair)."""
    def __init__(self, folder, ch, which, pairs, ns):
        self.files = [p for p in C.list_files(Path(folder).expanduser() / 'RAW')[ch] if p.suffix.lower() == '.root']; self.trees = [tree_name(f) for f in self.files]
        self.fidx, self.entry, self.ns, self.ch = pairs[f'file{which}'], pairs[f'entry{which}'], ns, ch

    def read(self, a, b):
        """Pairs a..b-1 -> array (b - a, samples)."""
        fidx, entry = self.fidx[a:b], self.entry[a:b]; out = np.zeros((len(entry), self.ns), np.int16)
        for fi in np.unique(fidx):
            sel = np.nonzero(fidx == fi)[0]; order = sel[np.argsort(entry[sel])]
            out[order] = samples(self.files[int(fi)], self.trees[int(fi)], entry[order], self.ns)
        return out


class TreeWaves:
    """Raw samples of the pairs of one end of a dta/dtb tree, read from the file when asked for."""
    def __init__(self, folder, which, pairs, ns):
        self.file, self.tree = DQ.split(folder); self.entry, self.ns = pairs[f'entry{which}'], ns

    def read(self, a, b):
        return DQ.read(self.file, self.tree, self.entry[a:b], self.ns).astype(np.int32)


def readers(folder, cha, chb, pr, ns):
    if DQ.split(folder): return [TreeWaves(folder, i, pr, ns) for i in (0, 1)]
    return [PairedWaves(folder, ch, i, pr, ns) for i, ch in enumerate((cha, chb))]


# ---------------------------------------------------------------- cache
CACHE_LIMIT_MB = 300.0


def cached(f):
    """True if the cache file exists; marks it as used now, so that prune() removes the files not used for longest."""
    if not f.exists(): return False
    os.utime(f); return True


def cache_size_mb():
    return sum(f.stat().st_size for f in CACHE.glob('*') if f.is_file())/1e6 if CACHE.is_dir() else 0.0


def prune(limit_mb=None):
    """Removes waveform copies of earlier versions and then the cache files not used for longest until the folder is
    below the limit. Everything in the cache can be computed again from the acquisitions."""
    if not CACHE.is_dir(): return 0
    n = 0
    for f in list(CACHE.glob('waves_*.npy')) + list(CACHE.glob('*.tmp.npy')): f.unlink(); n += 1
    files = sorted((f for f in CACHE.glob('*') if f.is_file()), key=lambda f: f.stat().st_mtime); total = sum(f.stat().st_size for f in files)/1e6
    limit = CACHE_LIMIT_MB if limit_mb is None else limit_mb
    for f in files[:-1]:                                                       # the file written last stays
        if total <= limit: break
        total -= f.stat().st_size/1e6; f.unlink(); n += 1
    return n


def store(f, save):
    """Writes a cache file with save(path) and keeps the folder below its limit."""
    CACHE.mkdir(parents=True, exist_ok=True); save(f); prune()


# ---------------------------------------------------------------- gate sums
def restore_bit12(w):
    """Single samples that stand 4096 LSB (bit 12) above or below the mean of both neighbours get the 4096 back, in
    place; returns the number of records changed. Seen in waveforms stored by CoMPASS from a DT5730SB: such samples
    in every pulse above about 4000 LSB, of either sign, at every eighth sample, while the stored charges do not show it."""
    dev = w[:, 1:-1] - 0.5*(w[:, :-2] + w[:, 2:]); up = np.abs(dev - 4096) < 800; dn = np.abs(dev + 4096) < 800
    w[:, 1:-1][up] -= 4096; w[:, 1:-1][dn] += 4096
    return int((up | dn).any(1).sum())


def default_params(info, cha, chb):
    """Trigger settings as acquired (channel cha) as starting values, and the default gate lists that fit into the record."""
    c = next(x for x in info['channels'] if x['channel'] == cha); dt = info['sample_ns']; ns = min(x['samples'] for x in info['channels'] if x['channel'] in (cha, chb))
    pre_trg = c['pre_trigger_ns'] or 0.0; room = ns*dt - pre_trg + (c['pre_gate_ns'] or 0.0) - 10*dt          # 10 samples for the walk of the trigger sample
    return dict(mode='cfd' if c['discriminator'] == 'CFD' else 'led', threshold=c['threshold_lsb'] or 100.0, cfd_fraction=(_f(c['cfd_fraction'], 50.0) or 50.0)/100.0,
                pre_gate_ns=c['pre_gate_ns'] or 10.0, baseline_samples=int(info.get('baseline_samples') or max(8, round(pre_trg/dt) - 12)), despike=info.get('kind', 'compass') == 'compass',
                short_ns=[s for s in SHORT_NS if s < room], long_ns=[l for l in LONG_NS if l <= room],
                max_pairs=None, longest_gate_ns=float(room))


def _ends(folder, cha, chb):
    info = describe(folder); chs = {c['channel']: c for c in info['channels']}
    for ch in (cha, chb):
        if ch not in chs: raise ValueError(f'CH{ch}: no list file in this acquisition')
        if chs[ch]['samples'] <= 0: raise ValueError(f'CH{ch}: no waveforms were stored in this acquisition')
    if chs[cha]['samples'] != chs[chb]['samples']: raise ValueError('the two channels have records of different length')
    return info, chs, info['sample_ns'], chs[cha]['samples']


def _trigger(p, dt):
    """Settings of pulse.process that do not depend on the scanned gates, and the reference gates in samples: the
    shortest short gate and the longest long gate of the lists. The long-gate sum with the longest gate is the light."""
    S = lambda v: int(round(v/dt))
    return dict(nb=int(p['baseline_samples']), mode=p['mode'], pre=S(p['pre_gate_ns']), kw=dict(cfd_fraction=p['cfd_fraction'], threshold=p['threshold'], min_amp=p['threshold']),
                ref=(S(min(p['short_ns'])), S(max(p['long_ns']))), despike=bool(p['despike']))


def info_bits(folder):
    return int(describe(folder).get('bits', 14))


def clean_chunks(folder, cha, chb, chs, ns, pr, despike, progress, what):
    """Waveforms of both ends in chunks as pulse.process takes them: bit 12 restored if asked, pulse positive.
    Yields (slice of the pairs, end 0 or 1, waveforms, number of records with a restored sample, pairs to drop or
    None)."""
    n = len(pr['t']); sign = [1.0 if chs[ch]['polarity'] == 'positive' else -1.0 for ch in (cha, chb)]; src, name = _source(folder)
    if src:
        for a in range(0, n, src.chunk):
            if progress: progress(f'{what}: event {a:,} / {n:,}')
            sl = slice(a, min(a + src.chunk, n)); w, bad = src.waves(name, sl.start, sl.stop)
            for i, ch in enumerate((cha, chb)): yield sl, i, sign[i]*w[ch].astype(np.float32), 0, bad
        return
    W = readers(folder, cha, chb, pr, ns); clip = bool(DQ.split(folder)); top = 2**info_bits(folder) - 1
    for a in range(0, n, CHUNK):
        if progress: progress(f'{what}: event {a:,} / {n:,}')
        sl = slice(a, min(a + CHUNK, n))
        for i in (0, 1):
            raw = W[i].read(sl.start, sl.stop); w = raw.astype(np.float32); k = restore_bit12(w) if despike else 0; w *= sign[i]
            yield sl, i, w, k, ((raw.max(1) >= top) | (raw.min(1) <= 0)) if clip else None            # collaboration format: no saturation flag, clipped records are dropped


def gate_charges(w, t, shorts, longs, check=False):
    """pulse.process for many gates in one pass. process() is called once, with the shortest short and the longest
    long gate; the sums of the other gates are taken from the same cumulative sum and the same gate start. Returns
    (short sums [n, shorts], long sums [n, longs], valid with every long gate, result of process). The gate start is
    derived from the trigger time of process(); its two sums are compared with those of process() in every chunk, and
    with check=True every gate is compared with its own call of process() (done on the first chunk of every scan)."""
    nb, pre, kw = t['nb'], t['pre'], t['kw']; r = P.process(w, nb, t['mode'], pre, shorts[0], longs[-1], **kw); n, ns = w.shape; rows = np.arange(n)
    s = w - r['baseline'][:, None]; cs = np.zeros((n, ns + 1)); np.cumsum(s, 1, out=cs[:, 1:])                 # as in process()
    span = lambda g, l: cs[rows, np.minimum(g + l, ns)] - cs[rows, g]; found = np.isfinite(r['t'])
    # process(): t = jc + fraction with 0 < fraction <= 1 (jc: last sample below the level), so jc = ceil(t) - 1; no crossing: jc = 0
    jc = np.where(found, np.ceil(np.where(found, r['t'], 1.0)) - 1, 0).astype(np.int64); g0 = np.clip(jc + 1 - pre, 0, ns)
    if not (np.array_equal(span(g0, longs[-1]), r['qlong']) and np.array_equal(span(g0, shorts[0]), r['qshort'])): raise RuntimeError('internal check failed: gate start of the one-pass integration')
    qs = np.stack([span(g0, s_) for s_ in shorts], 1); ql = np.stack([span(g0, l_) for l_ in longs], 1)
    ok = found & (r['amp'] >= kw['min_amp']) & (ql > 0).all(1) & (g0 + longs[-1] <= ns)
    if check:
        for k, s_ in enumerate(shorts):
            if not np.array_equal(P.process(w, nb, t['mode'], pre, s_, longs[-1], **kw)['qshort'], qs[:, k]): raise RuntimeError(f'internal check failed: short gate of {s_} samples differs between one-pass and single-gate integration')
        v = np.ones(n, bool)
        for k, l_ in enumerate(longs):
            q = P.process(w, nb, t['mode'], pre, shorts[0], l_, **kw); v &= q['valid']
            if not np.array_equal(q['qlong'], ql[:, k]): raise RuntimeError(f'internal check failed: long gate of {l_} samples differs between one-pass and single-gate integration')
        if not np.array_equal(v, ok): raise RuntimeError('internal check failed: validity differs between one-pass and single-gate integration')
    return qs, ql, ok, r


def gate_sums(folder, cha, chb, p, progress=None):
    """Per pair: summed short-gate charge of both ends for every short gate, summed long-gate charge for every long
    gate (pulse.process on the stored waveforms), the long-gate sum of each end with the longest gate (light), trigger
    sample, validity. Every pair of the two ends is used."""
    info, chs, dt, ns = _ends(folder, cha, chb); S = lambda v: int(round(v/dt)); shorts = sorted({S(v) for v in p['short_ns']}); longs = sorted({S(v) for v in p['long_ns']})
    if not shorts or not longs: raise ValueError('give at least one short and one long gate')
    if min(shorts) < 1 or max(longs) >= ns: raise ValueError(f'gates must lie between {dt:.3g} ns and the record of {ns*dt:.0f} ns')
    t = _trigger(p, dt)
    ident = dict(folder=str(info['path']), kind=info.get('kind'), sig=_sig(folder, (cha, chb)), cha=cha, chb=chb, mode=t['mode'], thr=p['threshold'], frac=p['cfd_fraction'], pre=t['pre'], nb=t['nb'],
                 despike='bit12' if t['despike'] else '', shorts=shorts, longs=longs, n=p.get('max_pairs') or 'all', v='wave6')
    key = _key(ident); f = CACHE / f'sums_{key}.npz'
    if cached(f): return key, dict(np.load(f)), info
    pr = load_pairs(folder, cha, chb, progress, p.get('max_pairs')); n = len(pr['t'])
    if n == 0: raise ValueError('no events: no records of the two channels within 20 ns of each other')
    qs = np.zeros((n, len(shorts)), np.float32); ql = np.zeros((n, len(longs)), np.float32); ok = np.ones(n, bool); drop = np.zeros(n, bool)
    acc = {k: np.zeros((n, 2), np.float32) for k in ('lq', 'amp', 'trig')}; spikes = [0, 0]; checked = [False, False]
    for sl, i, w, k, bad in clean_chunks(folder, cha, chb, chs, ns, pr, t['despike'], progress, f'integrating {len(shorts) + len(longs)} gates'):
        a, b, v, r = gate_charges(w, t, shorts, longs, check=not checked[i]); checked[i] = True; spikes[i] += k
        qs[sl] += a; ql[sl] += b; ok[sl] &= v; acc['lq'][sl, i] = b[:, -1]; acc['amp'][sl, i] = r['amp']; acc['trig'][sl, i] = r['t']
        if bad is not None: drop[sl] |= bad
    ok &= ~drop
    out = dict(qs=qs, ql=ql, ok=ok, lk=np.array(light_factors(info, cha, chb)[0]), shorts=np.array(shorts), longs=np.array(longs), spikes=np.array(spikes), raw_pairs=pr['raw_pairs'],
               saturated_pairs=np.array(int(drop.sum())) if (_source(folder)[0] or DQ.split(folder)) else pr['saturated_pairs'], records=pr['records'], dt=np.array(dt), **acc)
    store(f, lambda g: np.savez(g, **out))
    return key, out, info


def wave_light(folder, cha, chb, p, progress=None):
    """Light of every pair from the waveforms: sqrt(Q_A*Q_B) of the long-gate sums with the longest long gate of the
    lists, in the unit of light_factors(); the quantity light_of() takes from a scan, here without a scan (Waveforms tab)."""
    info, chs, dt, ns = _ends(folder, cha, chb); t = _trigger(p, dt)
    f = CACHE / f"light_{_key([str(info['path']), _sig(folder, (cha, chb)), cha, chb, t['mode'], p['threshold'], p['cfd_fraction'], t['pre'], t['nb'], t['despike'], t['ref'], 'channels', p.get('max_pairs')])}.npy"
    if cached(f): return np.load(f)
    pr = load_pairs(folder, cha, chb, progress, p.get('max_pairs')); q = np.zeros((len(pr['t']), 2), np.float32)
    for sl, i, w, _, _ in clean_chunks(folder, cha, chb, chs, ns, pr, t['despike'], progress, 'energy of the events from the waveforms'):
        q[sl, i] = P.process(w, t['nb'], t['mode'], t['pre'], *t['ref'], **t['kw'])['qlong']
    k = light_factors(info, cha, chb)[0]; L = np.sqrt(np.maximum(q[:, 0]*k[0]*q[:, 1]*k[1], 0)).astype(np.float32); store(f, lambda g: np.save(g, L))
    return L


# ---------------------------------------------------------------- one pair: waveforms, trigger, gates
def pair_view(folder, cha, chb, p, index=0, step=0, lmin=None, lmax=None, progress=None):
    """Both waveforms of one pair as pulse.process sees them (bit 12 restored, polarity and baseline removed), with
    the trigger time, the threshold, the gate start and the charges of one pair of gates. step: 0 the pair at or after
    index, +1 / -1 the next / previous pair, 'random'; all within the light range [lmin, lmax) of the waveform light."""
    info, chs, dt, ns = _ends(folder, cha, chb); pr = load_pairs(folder, cha, chb, progress, p.get('max_pairs')); n = len(pr['t'])
    if n == 0: raise ValueError('no events: no records of the two channels within 20 ns of each other')
    L = wave_light(folder, cha, chb, p, progress); m = np.ones(n, bool); lk, unit, _ = light_factors(info, cha, chb)
    if lmin is not None: m &= L >= lmin
    if lmax is not None: m &= L < lmax
    idx = np.nonzero(m)[0]
    if not len(idx): raise ValueError('no event in this energy range')
    if step == 'random': pos = int(np.random.randint(len(idx)))
    elif step == 1: pos = int(np.searchsorted(idx, index, 'right')) % len(idx)
    elif step == -1: pos = (int(np.searchsorted(idx, index, 'left')) - 1) % len(idx)
    else: pos = min(int(np.searchsorted(idx, index, 'left')), len(idx) - 1)
    i = int(idx[pos]); S = lambda v: int(round(v/dt)); pre, sg, lg, nb = S(p['pre_gate_ns']), S(p['view_short_ns']), S(p['view_long_ns']), int(p['baseline_samples'])
    if not 0 < sg < lg < ns: raise ValueError(f'gates: 0 < short < long < record of {ns*dt:g} ns expected')
    kw = dict(cfd_fraction=p['cfd_fraction'], threshold=p['threshold'], min_amp=p['threshold']); ends = []
    for k, ch in enumerate((cha, chb)):
        src, name = _source(folder)
        raw = (src.waves(name, i, i + 1)[0][ch] if src else readers(folder, cha, chb, pr, ns)[k].read(i, i + 1)).astype(np.float32)
        w = raw.copy(); sign = 1.0 if chs[ch]['polarity'] == 'positive' else -1.0
        if p['despike']: restore_bit12(w)
        fixed = np.nonzero(w[0] != raw[0])[0]; w *= sign; r = P.process(w, nb, p['mode'], pre, sg, lg, **kw); base = float(r['baseline'][0]); s = w[0] - base; t = float(r['t'][0]); g0 = None
        if np.isfinite(t):                                                       # gate start of process(): the sample after the crossing minus the pre-gate
            for jc in (int(np.floor(t)), int(np.floor(t)) - 1):
                g = min(max(jc + 1 - pre, 0), ns); q = float(s[g:min(g + lg, ns)].sum())
                if abs(q - float(r['qlong'][0])) <= 1e-3*abs(float(r['qlong'][0])) + 1.0: g0 = g; break
        amp = float(r['amp'][0])
        ends.append(dict(channel=ch, polarity=chs[ch]['polarity'], y=[round(float(v), 2) for v in s], stored=[round(float(v), 2) for v in sign*raw[0] - base] if len(fixed) else None, restored=[dict(sample=int(j), was=round(float(sign*raw[0, j] - base), 2)) for j in fixed],
                         baseline=base, noise=float(r['noise'][0]), amp=amp, peak=int(r['peak'][0]), trigger=t if np.isfinite(t) else None, level=float(p['cfd_fraction']*amp if p['mode'] == 'cfd' else p['threshold']),
                         gate_start=g0, qshort=float(r['qshort'][0]), qlong=float(r['qlong'][0]), valid=bool(r['valid'][0])))
    return dict(name=info['name'], kind=info.get('kind'), index=i, pairs=n, matching=int(len(idx)), position=pos, sample_ns=dt, samples=ns, light=float(L[i]), light_gate=_trigger(p, dt)['ref'][1], factors=lk, unit=unit,
                baseline_samples=nb, pre_gate=pre, short=sg, long=lg, mode=p['mode'], ends=ends)


# ---------------------------------------------------------------- light
def light_factors(info, cha, chb):
    """Per end: factor from a gate sum in LSB x samples to the channels of the CoMPASS energy spectrum, and the unit.
    One LSB x sample is (input range / 2^bits) / 50 ohm x sample time of charge (1.22 fC at 0.5 Vpp, 14 bit, 2 ns);
    CoMPASS divides the charge by the charge sensitivity of the channel (fC per channel). Only these two settings of
    the acquisition are used, not its stored values. Without them the factor is 1 and the unit LSB x samples."""
    c = {x['channel']: x for x in info['channels']}; k = []
    for ch in (cha, chb):
        v, q = c[ch].get('vpp'), c[ch].get('fc_per_channel')
        if not v or not q: return [1.0, 1.0], 'LSB·samples', None
        k.append(v/2**info['bits']/50.0*info['sample_ns']*1e6/q)                  # V / ohm x ns = 1e-9 C = 1e6 fC
    return k, 'ADC ch', [dict(fc_per_lsb_sample=k[i]*c[ch]['fc_per_channel'], fc_per_channel=c[ch]['fc_per_channel'], vpp=c[ch]['vpp']) for i, ch in enumerate((cha, chb))]


def light_of(d):
    """sqrt(Q_A*Q_B) of the long-gate sums of the waveforms with the longest long gate of the scan, in the unit of
    light_factors()."""
    return np.sqrt(np.maximum(d['lq'][:, 0]*d['lk'][0]*d['lq'][:, 1]*d['lk'][1], 0))


def auto_slices(L, width=None):
    """Light slices when none are typed. With a width: slices of that width from 0 up to the first multiple of the
    width above the 99 % point of the light (at most 40). Without: five slices between the 30 % and 99 % points,
    logarithmic, rounded (used when the light is in LSB x samples)."""
    if width:
        n = int(min(max(np.ceil(np.percentile(L, 99)/width), 1), 40))
        return [[float(i*width), float((i + 1)*width)] for i in range(n)]
    lo, hi = np.percentile(L, [30, 99]); e = np.exp(np.linspace(np.log(max(lo, 1)), np.log(max(hi, 2)), 6))
    r = 10**np.floor(np.log10(e[0]) - 1); e = np.unique(np.round(e/r)*r)
    return [[float(a), float(b)] for a, b in zip(e[:-1], e[1:])]


# ---------------------------------------------------------------- figure of merit
def window_shift(psd):
    """Shift of the PSD window of two_bands (fixed bins from 0 to 0.7): zero while the median PSD lies between 0.2
    and 0.5, otherwise the window is centred on the median, in whole bins. Short gates of 20 to 30 ns give PSD values
    of 0.7 to 0.95, which the unshifted window does not hold."""
    if not len(psd): return 0.0
    m = float(np.median(psd)); w = float(P.PB[1] - P.PB[0])
    return 0.0 if 0.2 <= m <= 0.5 or not np.isfinite(m) else w*round((m - 0.35)/w)


def projection(psd):
    """(histogram on the shifted bins, shift) of a set of PSD values: one job of fitpool."""
    sh = window_shift(psd)
    return np.histogram(psd - sh, P.PB)[0], sh


MIN_DIP = 0.10                                           # lowest dip between the two bands in the histogram, as a share of the lower peak
MIN_DIP_SIGMA = 3.0                                      # lowest significance of that dip in the counts
MIN_PEAK_MATCH = 0.5                                     # a fitted peak may differ from the counted peak by a factor of two at most


def judge(r):
    """Marks a two-Gaussian fit as separated or not. Two Gaussians can be laid under any single peak, so a fit counts
    only if (1) the smaller band holds more than 3 % of the area of the larger and the centres are further apart than
    half of the smaller width, (2) the sum of the two Gaussians has two peaks, (3) the histogram itself has a dip of
    at least MIN_DIP of the lower peak between the two band centres (fitpool.data_dip), (4) that dip is significant in
    the counts by at least MIN_DIP_SIGMA, and (5) both fitted peaks agree in height with the peaks of the histogram
    within a factor of two (else the fit does not describe the bands that are there)."""
    if not r: return None
    why = []; q = r['neutron_over_gamma']
    if not (0.03 < q < 1/0.03): why.append('the smaller band holds less than 3 % of the larger')
    if not (r['neutron'] - r['gamma'] > 0.5*min(r['sigma_gamma'], r['sigma_neutron'])): why.append('the bands are closer than half a width')
    if not why and not r['two_peaks']: why.append('one peak only: the fitted sum has no dip')
    if not why and r['dip_data'] < MIN_DIP: why.append(f"one peak only: the histogram has no dip between the fitted bands ({100*max(r['dip_data'], 0):.0f} %, below {100*MIN_DIP:g} %)")
    if not why and r['dip_data_sigma'] < MIN_DIP_SIGMA: why.append(f"the dip between the bands is not significant ({r['dip_data_sigma']:.1f} standard deviations, below {MIN_DIP_SIGMA:g})")
    if not why and r['peak_match'] < MIN_PEAK_MATCH: why.append(f"the fit does not describe the histogram: a fitted peak is {100*r['peak_match']:.0f} % of the counted one (or the reverse)")
    return dict(r, separated=not why, why='; '.join(why))


def fom_table(key, d, slices, progress=None):
    """two_bands on every light slice and pair of gates (the fits are cached), then the separation test of judge()."""
    f = CACHE / f'fom_{_key([key, slices, "wave9"])}.json'
    if cached(f): c = json.loads(f.read_text())
    else:
        L = light_of(d); ok = d['ok']; ev = []; jobs = []; hists = []
        for i, (lo, hi) in enumerate(slices):
            sel = ok & (L >= lo) & (L < hi); ev.append(int(sel.sum()))
            for j in range(len(d['longs'])):
                for k in range(len(d['shorts'])):
                    if d['shorts'][k] < d['longs'][j]: jobs.append(f'{i}|{j}|{k}'); hists.append(projection(1 - d['qs'][sel, k]/d['ql'][sel, j]))
        c = dict(fits=dict(zip(jobs, fitpool.fit_many(hists, progress))), events=ev); store(f, lambda g: g.write_text(json.dumps(c, default=float)))
    fits = {name: judge(r) for name, r in c['fits'].items()}; fom = np.full((len(slices), len(d['longs']), len(d['shorts'])), np.nan)
    for name, r in fits.items():
        i, j, k = map(int, name.split('|'))
        if r and r['separated']: fom[i, j, k] = r['fom']
    best = []
    for i in range(len(slices)):
        if np.isfinite(fom[i]).any(): j, k = np.unravel_index(np.nanargmax(fom[i]), fom[i].shape); best.append([int(j), int(k)])
        else: best.append(None)
    return dict(fom=[[[None if not np.isfinite(v) else float(v) for v in row] for row in m] for m in fom], fits=fits, events=c['events'], best=best)


def summary(key, d, info, cha, chb, p, slices, progress=None, width=500.0):
    if not d['ok'].any(): raise ValueError('no event is valid with every gate: the longest gate does not fit into the record after the trigger, or the trigger settings find no pulse')
    dt = float(d['dt']); L = light_of(d); shorts_ns = [float(s*dt) for s in d['shorts']]; longs_ns = [float(l*dt) for l in d['longs']]; ok = d['ok']
    lk, unit, how = light_factors(info, cha, chb)
    if not slices: slices = auto_slices(L[ok], width if how and info.get('kind', 'compass') == 'compass' else None)
    tab = fom_table(key, d, slices, progress)
    return dict(key=key, name=info['name'], kind=info.get('kind'), channels=[cha, chb], sample_ns=dt, shorts_ns=shorts_ns, longs_ns=longs_ns, light_gate_ns=longs_ns[-1],
                slices=slices, unit=unit, light_factors=lk, light_how=how, pairs_used=int(len(ok)), raw_pairs=int(d['raw_pairs']), saturated_pairs=int(d['saturated_pairs']), records=[int(v) for v in d['records']],
                valid_pairs=int(ok.sum()), spikes=[int(v) for v in d['spikes']], limit=p.get('max_pairs'), **tab)


def detail(d, slices, j, k):
    """PSD against light (linear light axis) and the PSD projections of the light slices with their two-band fits,
    for one pair of gates."""
    L = light_of(d); ok = d['ok']; psd = 1 - d['qs'][:, k]/d['ql'][:, j]
    lmax = float(max(s[1] for s in slices)); le = np.linspace(0, lmax, 161); lmin = min(s[0] for s in slices)
    pe = P.PB + window_shift(psd[ok & (L >= lmin) & (L < lmax)]); h = np.histogram2d(L[ok], psd[ok], (le, pe))[0]; rows = []
    for (lo, hi), r in zip(slices, fitpool.fit_many([projection(psd[ok & (L >= lo) & (L < hi)]) for lo, hi in slices])):
        y, sh = projection(psd[ok & (L >= lo) & (L < hi)]); rows.append(dict(light=[lo, hi], counts=y.tolist(), p0=float(P.PB[0] + sh), fit=judge(r)))
    return dict(light_edges=[0, lmax, 160], psd_edges=[float(pe[0]), float(pe[-1]), len(pe) - 1], hist=h.astype(int).tolist(), slices=rows, n=int(ok.sum()))
