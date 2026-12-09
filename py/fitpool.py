"""The band fits: pulse.two_bands on a PSD projection with the measures of the separation test (the fits of a scan
are several hundred independent least-squares problems)."""
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pulse as P                                        # noqa: E402



def _fit(job):
    """two_bands on one projection; job = (histogram on the bins pulse.PB shifted by `shift`, shift). The fit works
    in a fixed window (PSD 0 to 0.7); the shift moves the window to where the PSD of these gates lies, and is added
    back to the band positions. Adds the dip between the two fitted peaks and their heights."""
    y, shift = job; r = P.two_bands(y)
    if r:
        r['dip'] = dip(r); r['two_peaks'] = bool(r['dip'] > 0); q = r['neutron_over_gamma']; w = float(P.PB[1] - P.PB[0])
        hg = r['events']/(1 + q)*w/(np.sqrt(2*np.pi)*r['sigma_gamma']); hn = r['events']*q/(1 + q)*w/(np.sqrt(2*np.pi)*r['sigma_neutron'])      # peak heights, pairs per bin
        r['height_gamma'] = float(hg); r['height_neutron'] = float(hn); r['height_ratio'] = float(min(hg, hn)/max(hg, hn)) if max(hg, hn) > 0 else 0.0
        r['dip_data'], r['dip_data_sigma'], dg, dn = data_dip(y, r)
        m = [min(a/b, b/a) for a, b in ((hg, dg), (hn, dn)) if a > 0 and b > 0]; r['peak_match'] = float(min(m)) if len(m) == 2 else 0.0      # fitted against counted peak height
    if r and shift: r['gamma'] += shift; r['neutron'] += shift
    if r: r['window'] = [float(P.PB[0] + shift), float(P.PB[-1] + shift)]
    return r


def data_dip(y, r):
    """The dip between the two fitted bands in the histogram itself, with sums over three bins. The peak of each band
    is the highest sum within one width of its fitted centre; the valley is the lowest sum between the two peak
    positions. Returns (1 - valley / lower peak, (lower peak - valley) / sqrt(lower peak + valley), and the two peak
    heights in pairs per bin). A flat-topped peak or a shoulder without a minimum, which two Gaussians describe with
    a dip of their own, has no dip here."""
    w = float(P.PB[1] - P.PB[0]); s3 = np.convolve(np.asarray(y, float), np.ones(3), 'same'); n = len(s3)
    def peak(mu, sig):
        k = int(np.argmin(np.abs(P.PC - mu))); h = max(1, int(round(sig/w))); lo = max(0, k - h)
        return lo + int(np.argmax(s3[lo:min(n - 1, k + h) + 1]))
    kg, kn = peak(r['gamma'], r['sigma_gamma']), peak(r['neutron'], r['sigma_neutron']); hg, hn = float(s3[kg]/3), float(s3[kn]/3)
    if kn - kg < 2: return 0.0, 0.0, hg, hn
    low = float(min(s3[kg], s3[kn])); v = float(s3[kg:kn + 1].min())
    if low <= 0: return 0.0, 0.0, hg, hn
    return float(1 - v/low), float((low - v)/np.sqrt(max(low + v, 1.0))), hg, hn


def dip(r):
    """Depth of the dip between the two peaks of the fitted sum of the two Gaussians, relative to the lower peak; 0 when
    the sum has one peak only. two_bands always places two Gaussians, also under a single peak (a slightly skewed
    band is split in two); its own test (area above 3 %, centres further apart than half a width) accepts that. Two
    bands count as separated here only if their fitted sum shows two peaks."""
    mg, mn, sg, sn, q = r['gamma'], r['neutron'], r['sigma_gamma'], r['sigma_neutron'], r['neutron_over_gamma']
    x = np.linspace(mg - 3*sg, mn + 3*sn, 4000); y = np.exp(-0.5*((x - mg)/sg)**2)/sg + q*np.exp(-0.5*((x - mn)/sn)**2)/sn
    mx = np.nonzero((y[1:-1] > y[:-2]) & (y[1:-1] >= y[2:]))[0] + 1
    if len(mx) < 2: return 0.0
    a, c = mx[0], mx[-1]
    return float(1 - y[a:c + 1].min()/min(y[a], y[c]))


def fit_many(jobs, progress=None):
    """two_bands for a list of (histogram, shift) jobs, one after the other; same order as the input. Where the fits
    can run side by side, this function is replaced from outside (browser.py in the page)."""
    out = []
    for i, job in enumerate(jobs):
        out.append(_fit(job))
        if progress and i % 20 == 0: progress(f'fitting the two bands: {i} / {len(jobs)}')
    return out
