"""Reader of the waveform frames of the NOVO back-end ("<prefix>_dma0.bin", "<prefix>_dma1.bin").

Frame format as documented in core/frame.py of the back-end software, read here without that software: 4096 bytes per frame; byte 0 = 0x55; bytes 32..4079 = 253 blocks of [CH1 x 4, CH0 x 4] samples,
unsigned 16 bit little endian; a sample is a 14-bit two's complement ADC code shifted left by 2 (-8192..8191,
baseline near zero); 1012 samples per channel at 1.3 GS/s (0.769 ns); the trigger sits near sample 500.
Both ends of the bar are in the same frame, so every frame is a pair. Frames are taken in file order (dma0, then
dma1); their time order is not restored, the gate analysis does not need it. Files are only read.

Source() is added to core.SOURCES by browser.py (page) and by local.install() (local interface)."""
import glob, json, os, re
import numpy as np

FRAME, HEADER, NBLK, NS = 4096, 32, 253, 1012
SAMPLE_NS = 1.0/1.3
TRIGGER_SAMPLE = 500
CODE_MAX, CODE_MIN = 8191, -8192
_RE = re.compile(r'^(?P<prefix>.+?)_(?:dma\d+\.bin|meta\.json)$')
_CACHE = {}


def prefix_of(path):
    """Run prefix from a prefix, a .bin file or a meta.json path; None if no frame files belong to it."""
    p = os.path.expanduser(str(path)); m = _RE.match(p)
    if m: p = m['prefix']
    return p if glob.glob(glob.escape(p) + '_dma*.bin') else None


def files(prefix):
    return sorted(glob.glob(glob.escape(prefix) + '_dma*.bin'), key=lambda f: int(re.search(r'_dma(\d+)\.bin$', f).group(1)))


def sig(prefix):
    return [(os.path.basename(f), os.path.getsize(f), int(os.path.getmtime(f))) for f in files(prefix)]


def runs_in(folder):
    """Run prefixes of the frame files that lie directly in a folder."""
    out = set()
    for f in glob.glob(os.path.join(glob.escape(str(folder)), '*_dma*.bin')):
        m = _RE.match(f)
        if m: out.add(m['prefix'])
    return sorted(out)


class Run:
    def __init__(self, prefix):
        self.prefix = prefix; self.paths = files(prefix)
        self.edges = np.concatenate([[0], np.cumsum([os.path.getsize(p)//FRAME for p in self.paths])]).astype(np.int64); self.n = int(self.edges[-1])

    def raw(self, a, b):
        """Frames a..b-1 as bytes (b - a, 4096), read from the files (plain reads: they also work on the read-only
        files of the browser, where a file cannot be mapped into memory)."""
        a, b = max(0, a), min(self.n, b); out = np.empty((b - a, FRAME), np.uint8)
        for k, p in enumerate(self.paths):
            lo, hi = max(a, int(self.edges[k])), min(b, int(self.edges[k + 1]))
            if hi > lo:
                with open(p, 'rb') as f:
                    f.seek((lo - int(self.edges[k]))*FRAME); buf = f.read((hi - lo)*FRAME)
                if len(buf) != (hi - lo)*FRAME: raise ValueError(f'{os.path.basename(p)}: the file ends inside the frames asked for')
                out[lo - a:hi - a] = np.frombuffer(buf, np.uint8).reshape(hi - lo, FRAME)
        return out

    def waves(self, a, b):
        """(codes of CH0, codes of CH1, bad) for frames a..b-1: int16 arrays (n, 1012); bad marks frames with a wrong
        header byte or with a sample at either end of the ADC range in either channel."""
        raw = self.raw(a, b); n = raw.shape[0]
        d = raw[:, HEADER:HEADER + 4*NS].copy().view('<u2').reshape(n, NBLK, 2, 4)
        c1 = np.ascontiguousarray(d[:, :, 0, :].reshape(n, NS)).view(np.int16) >> 2
        c0 = np.ascontiguousarray(d[:, :, 1, :].reshape(n, NS)).view(np.int16) >> 2
        clip = (c0.max(1) >= CODE_MAX) | (c0.min(1) <= CODE_MIN) | (c1.max(1) >= CODE_MAX) | (c1.min(1) <= CODE_MIN)
        return c0, c1, (raw[:, 0] != 0x55), clip


def run(prefix):
    key = (prefix, tuple(map(tuple, sig(prefix))))
    if key not in _CACHE:
        while len(_CACHE) > 4: _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = dict(run=Run(prefix))
    return _CACHE[key]


def describe(prefix):
    """Description in the form core.describe gives for a CoMPASS acquisition. The polarity of each channel is found
    from the first frames (pulse above or below the baseline)."""
    c = run(prefix); r = c['run']
    if 'info' not in c:
        if r.n == 0: raise ValueError(f'{os.path.basename(prefix)}: no frames')
        c0, c1, _, _ = r.waves(0, min(4000, r.n)); pol = []
        for w in (c0, c1):
            s = w.astype(np.float32) - w[:, :450].astype(np.float32).mean(1)[:, None]
            pol.append('positive' if np.percentile(s.max(1), 99) >= np.percentile(-s.min(1), 99) else 'negative')
        meta = {}
        try: meta = json.load(open(prefix + '_meta.json'))
        except (OSError, ValueError): pass
        ch = lambda i: dict(channel=i, records=r.n, samples=NS, files=[os.path.basename(p) for p in r.paths], polarity=pol[i], discriminator='CFD', threshold_lsb=25.0, cfd_fraction='50',
                            long_ns=None, short_ns=None, pre_gate_ns=6*SAMPLE_NS, pre_trigger_ns=TRIGGER_SAMPLE*SAMPLE_NS, input_range='', charge_sensitivity='', vpp=None, fc_per_channel=None)
        c['info'] = dict(path=prefix, name=os.path.basename(prefix), kind='backend', board='NOVO back-end', bits=14, sample_ns=SAMPLE_NS, baseline_samples=450, channels=[ch(0), ch(1)],
                         start=meta.get('name'), real=f"{meta['duration_s']:.0f} s" if 'duration_s' in meta else None)
    return c['info']


class Source:
    """The back-end as a source of core.py: every frame is a record with both ends."""
    chunk = 8192

    def claims(self, path): return prefix_of(path)
    def describe(self, prefix): return describe(prefix)
    def sig(self, prefix): return sig(prefix)
    def pairs(self, prefix): return run(prefix)['run'].n

    def waves(self, prefix, a, b):
        """({channel: codes of the frames a..b-1}, frames to drop: wrong header byte or a sample at either end of the ADC range)."""
        c0, c1, header, clip = run(prefix)['run'].waves(a, b)
        return {0: c0, 1: c1}, header | clip
