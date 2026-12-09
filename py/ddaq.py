"""Reader of the ROOT files of the collaboration's acquisition system (trees "dta" and "dtb", one per digitizer, with
waveforms: branches channel, timestamp, timestampExtended, time, flags, nSamples, trace1[nSamples]).

An acquisition is one tree of one file, written "<file>.root#<tree>". The two ends of a bar are two channels of
that tree. Their records are paired by their time stamps:
time = timestamp + 2^31 * timestampExtended + time (ticks), mutually unique within +/- 8 ticks, flags == 0 at both
ends. Settings come from "<file>_<tree>.config" beside the file when it exists (polarity, input range, charge
sensitivity, trigger type and threshold). Sample time: 2 ns (CAEN V1730, 500 MS/s; the configuration does not
state it). The start of the pulses in the record and the baseline length are taken from the first records, as is
the polarity when no configuration exists. Files are only read."""
import os, re
from pathlib import Path
import numpy as np

SAMPLE_NS = 2.0
TREES = ('dta', 'dtb')
PAIR_TICKS = 8
SENS_FC = {2.0: (5, 20, 80, 320, 1280, 5120), 0.5: (1.25, 5, 20, 80, 320, 1280)}        # fC per charge channel, by "sensitivity" index
_INFO = {}


def split(path):
    """('<file>.root', '<tree>') of a path of the form <file>.root#<tree>, else None."""
    p = os.path.expanduser(str(path)); m = re.match(r'^(.*\.root)#(\w+)$', p)
    return (m.group(1), m.group(2)) if m and os.path.isfile(m.group(1)) else None


# How the file is read depends on where the code runs; these three are set from outside (browser.py in the page):
# trees_in(file) -> names of the trees with waveforms; table(file, tree, names, entries=0) -> {name: array} of branches
# with one number per entry (the first `entries` if given); read(file, tree, entries, ns) -> trace1 of the given
# entries, in their order, as a uint16 array (n, ns).
def _no_reader(*a, **k):
    raise RuntimeError('no reader of ROOT files has been set')


trees_in = table = read = _no_reader


def sig(path):
    f, t = split(path); s = os.stat(f)
    return [(os.path.basename(f), t, s.st_size, int(s.st_mtime))]


def read_config(file, tree):
    """Per channel the settings of <file>_<tree>.config: {channel: {key: value}}; empty if the file does not exist."""
    cfg = Path(str(file)[:-len('.root')] + f'_{tree}.config'); out = {}; ch = None
    if not cfg.is_file(): return out
    for line in cfg.read_text(errors='replace').splitlines():
        m = re.match(r'^\[channel(\d+)\]', line)
        if m: ch = int(m.group(1)); out[ch] = {}; continue
        if line.startswith('['): ch = None; continue
        m = re.match(r'^(\w+)\s*=\s*([^#\s]*)', line)
        if m and ch is not None: out[ch][m.group(1)] = m.group(2)
    return out


def columns(file, tree, entries=0):
    """channel, time in ticks, flags and nSamples of the tree entries (the first `entries` if given)."""
    d = table(file, tree, ['channel', 'timestamp', 'timestampExtended', 'time', 'flags', 'nSamples'], entries)
    t = d['timestamp'].astype(np.float64) + 2.0**31*d['timestampExtended'].astype(np.float64) + d['time'].astype(np.float64)
    return dict(channel=d['channel'].astype(np.int64), t=t, flags=d['flags'].astype(np.int64), ns=d['nSamples'].astype(np.int64))


def channel_column(file, tree):
    """The channel of every entry (one small branch, so that also a very large file is counted quickly)."""
    return table(file, tree, ['channel'])['channel'].astype(np.int64)


def describe(path):
    """Description in the form core.describe gives for a CoMPASS acquisition."""
    key = (path, tuple(sig(path)[0]))
    if key in _INFO: return _INFO[key]
    file, tree = split(path); chan = channel_column(file, tree); head = columns(file, tree, 20000); cfg = read_config(file, tree); chans = []; base_n = []
    for ch in np.unique(chan):
        idx = np.nonzero(chan == ch)[0]; hn = head['ns'][head['channel'] == ch]; ns = int(np.median(hn)) if len(hn) else int(np.median(head['ns'])); w = read(file, tree, idx[:3000], ns).astype(np.float32); s = w - np.median(w[:, :16], 1)[:, None]
        k = cfg.get(int(ch), {}); pol = {'pos': 'positive', 'neg': 'negative'}.get(k.get('polarity', '')[:3])
        if pol is None: pol = 'positive' if np.percentile(s.max(1), 99) >= np.percentile(-s.min(1), 99) else 'negative'
        s = s if pol == 'positive' else -s; amp = s.max(1); big = amp > max(100.0, float(np.percentile(amp, 50)))
        start = np.argmax(s[big] > 0.1*amp[big][:, None], 1) if big.any() else np.array([ns//4])          # first sample above 10 % of the amplitude
        first = int(np.percentile(start, 2)); base_n.append(int(np.clip(first - 12, 8, 256)))
        try: vpp = float(k.get('dynamicRange', '').rstrip('Vv'))
        except ValueError: vpp = None
        try: fc = float(SENS_FC[vpp][int(k['sensitivity'])])
        except (KeyError, ValueError, IndexError): fc = None
        chans.append(dict(channel=int(ch), records=int(len(idx)), samples=ns, files=[os.path.basename(file)], polarity=pol, discriminator=(k.get('trigger_type') or 'CFD').upper(),
                          threshold_lsb=float(k.get('trigger_threshold') or 20), cfd_fraction=k.get('cfd_fraction') or '25', long_ns=None, short_ns=None, pre_gate_ns=10.0,
                          pre_trigger_ns=float(np.median(start))*SAMPLE_NS, input_range=f'{vpp:g} Vpp' if vpp else '', charge_sensitivity=f'{fc:g} fC' if fc else '', vpp=vpp, fc_per_channel=fc))
    info = dict(path=path, name=f'{Path(file).stem} · {tree}', kind='ddaq', board=f'collaboration DAQ, tree {tree}', bits=14, sample_ns=SAMPLE_NS, baseline_samples=min(base_n) if base_n else 16,
                channels=chans, start=None, real=None, config=bool(cfg))
    while len(_INFO) > 8: _INFO.pop(next(iter(_INFO)))
    _INFO[key] = info
    return info


def pairs(path, cha, chb, match, limit=None):
    """Pairs of the two channels: entries of both ends in the tree, time of the pair, counts. With a limit only the
    start of the tree is read (eight entries per wanted pair)."""
    file, tree = split(path); c = columns(file, tree, 8*int(limit) + 100000 if limit else 0); sel = []
    for ch in (cha, chb):
        idx = np.nonzero(c['channel'] == ch)[0]
        if not len(idx): raise ValueError(f'channel {ch}: no records in {tree}')
        o = np.argsort(c['t'][idx], kind='stable'); sel.append(idx[o])
    a, b = sel; ia, ib = match(c['t'][a], c['t'][b], PAIR_TICKS); ea, eb = a[ia], b[ib]; ok = (c['flags'][ea] == 0) & (c['flags'][eb] == 0)
    t0 = min(c['t'][a[0]], c['t'][b[0]])
    return dict(t=(c['t'][ea[ok]] - t0)*SAMPLE_NS*1e-9, entry0=ea[ok], entry1=eb[ok], raw_pairs=np.array(len(ok)), saturated_pairs=np.array(0), flagged_pairs=np.array(int((~ok).sum())),
                records=np.array([len(a), len(b)]))
