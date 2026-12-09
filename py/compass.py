"""Reader of CAEN CoMPASS list-mode output (DPP-PSD): ROOT list files, settings.xml and run.info.

A CoMPASS acquisition is a folder with settings.xml, run.info and RAW/; the list files are
DataR_CH<n>@<board>_<serial>_<name>.root (or SDataR_...), one per channel, with the tree Data_R and the branches
Channel, Timestamp [ps], Energy, EnergyShort, Flags and Samples (when waveforms were stored). Nothing is written
to the files."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np

ROOT_BRANCHES = {'Board': 'board', 'Channel': 'channel', 'Timestamp': 't_ps', 'Energy': 'energy',
                 'EnergyShort': 'energy_short', 'Flags': 'flags'}
ROOT_TREES = ('Data_R', 'Data_F', 'data', 'Data')
FILE_RE = re.compile(r'^(?:(?P<pre>S?Data(?P<stage>[RF]?))_)?(?:CH(?P<ch>\d+)(?:@(?P<board>[A-Za-z0-9]+)(?:_(?P<serial>\d+))?)?_)?'
                     r'(?P<run>.+)\.(?P<ext>csv|root|bin)$', re.IGNORECASE)
# Flag bits that make a record unusable for charge analysis (CoMPASS user manual UM5960): fake event 0x8, saturating
# inside the gate 0x80, input saturating 0x400, pile-up 0x8000, fake events 0x80000 / 0x100000 / 0x200000.
BAD_FLAGS = 0x8 | 0x80 | 0x400 | 0x8000 | 0x80000 | 0x100000 | 0x200000


def _norm(name):
    return re.sub(r'[\s_]', '', name).lower()


def list_columns(branches, path, name):
    """Which branches of a list tree hold the list columns: {branch: column}."""
    by_norm = {_norm(b): b for b in branches}
    found = {}
    for k, v in ROOT_BRANCHES.items():
        b = by_norm.get(_norm(k)) or (by_norm.get('timestamp') if v == 't_ps' else None)
        if b is None:
            raise ValueError(f'{path}: tree {name} lacks a branch for {k}; branches are {branches}')
        found[b] = v
    return found


def read_root(path, limit=0, tree=None):
    """CoMPASS ROOT list file -> dict of int64 arrays (board, channel, t_ps, energy, energy_short, flags), the first
    `limit` records if given. Set from outside, as the readers of core.py."""
    raise RuntimeError('no reader of ROOT files has been set')


def list_files(folder):
    """CoMPASS list files in a run folder (e.g. RAW/ or FILTERED/), keyed by channel; -1 = all channels in one file."""
    out = {}
    for p in sorted(Path(folder).iterdir()):
        m = FILE_RE.match(p.name)
        if m and (m['pre'] or m['ch']) and not p.name.startswith('._'):
            out.setdefault(int(m['ch']) if m['ch'] else -1, []).append(p)
    return out


def unwrap(t_ps, period_ps=(1 << 48) * 1000, tol=0.01):
    """Undo timetag roll-overs within one channel (file order). Returns (t_ps, n_wraps, n_other_backsteps).

    A backward step is treated as a roll-over only if its size is within ``tol`` of ``period_ps``.
    The default period is 2**48 x 1000 ps.
    """
    t = np.asarray(t_ps, np.int64).copy()
    d = np.diff(t)
    back = np.nonzero(d < 0)[0]
    wraps = back[np.abs(-d[back] - period_ps) < tol * period_ps]
    for i in wraps:
        t[i + 1:] += period_ps
    return t, int(len(wraps)), int(len(back) - len(wraps))


def match(ta, tb, w):
    """Mutually unique pairs |ta - tb| <= w between two sorted time arrays."""
    lo = np.searchsorted(tb, ta - w, 'left')
    hi = np.searchsorted(tb, ta + w, 'right')
    nb = np.searchsorted(ta, tb + w, 'right') - np.searchsorted(ta, tb - w, 'left')
    ia = np.nonzero(hi - lo == 1)[0]
    ib = lo[ia]
    keep = nb[ib] == 1
    return ia[keep], ib[keep]


def _value(v):
    if v is None:
        return None
    inner = v.find("value")
    return (inner if inner is not None else v).text


def read_settings(path):
    """settings.xml -> {'board': {...}, 'channels': {ch: {key: value}}} with per-channel overrides resolved."""
    root = ET.parse(path).getroot()
    board = root.find('board')
    info = {t: (board.findtext(t) or '').strip() for t in ('modelName', 'serialNumber', 'adcBitCount', 'sampleTime',
                                                          'dppType', 'connectionType', 'channelCount')}
    defaults = {e.findtext('key'): _value(e.find('value')) for e in board.find('parameters').findall('entry')}
    channels = {}
    for ch in board.findall('channel'):
        idx = int(ch.findtext('index'))
        vals = dict(defaults)
        values = ch.find('values')
        if values is not None:
            vals.update({e.findtext('key'): _value(e.find('value')) for e in values.findall('entry')})
        channels[idx] = vals
    saving = root.find('eventSavingEnabled')
    info['eventSavingEnabled'] = saving.text if saving is not None else None
    return {'board': info, 'channels': channels}


def read_runinfo(path):
    out = {}
    for line in Path(path).read_text(errors='replace').splitlines():
        k, sep, v = line.partition('=')
        if sep:
            out[k.strip()] = v.strip()
    return out
