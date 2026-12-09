"""Pulse processing and the two-band fit of the gate scan.

process()    baseline, trigger, short- and long-gate sums of sampled, positive-going waveforms
two_bands()  two Gaussians on a PSD projection and the figure of merit of their separation"""
import numpy as np

PB = np.arange(0.0, 0.7, 0.004)                          # PSD bins of the projections that are fitted
PC = 0.5*(PB[1:] + PB[:-1])


def process(w, baseline_samples, mode, pre_gate, short_gate, long_gate, cfd_fraction=0.5, threshold=0.0, min_amp=0.0):
    """Per waveform (rows of w): baseline, noise, amplitude, trigger time and the short- and long-gate sums.
    Trigger: mode 'led' = first rising crossing of a fixed threshold after the baseline samples (leading edge);
    mode 'cfd' = last rising crossing of cfd_fraction x amplitude before the peak (constant fraction); both linearly
    interpolated between samples. The gates open pre_gate samples before the sample that follows the crossing.
    valid: a crossing was found, the amplitude reaches min_amp, the long sum is positive and the long gate fits."""
    w = np.asarray(w, np.float32); n, ns = w.shape; rows = np.arange(n)
    base = w[:, :baseline_samples].mean(1); noise = w[:, :baseline_samples].std(1)
    s = w - base[:, None]
    pk = np.argmax(s, 1); amp = s[rows, pk]
    level = cfd_fraction*amp if mode == 'cfd' else np.full(n, threshold, np.float32)
    above = s >= level[:, None]
    rising = above[:, 1:] & ~above[:, :-1]
    j = np.arange(ns - 1)
    if mode == 'cfd':
        rising &= j[None, :] < pk[:, None]
        found = rising.any(1); jc = (ns - 2) - np.argmax(rising[:, ::-1], 1)      # last crossing before the peak
    else:
        rising &= j[None, :] >= baseline_samples - 1
        found = rising.any(1); jc = np.argmax(rising, 1)                          # first crossing
    jc = np.where(found, jc, 0)
    y0 = s[rows, jc]; y1 = s[rows, np.minimum(jc + 1, ns - 1)]
    frac = np.where(y1 > y0, (level - y0)/np.maximum(y1 - y0, 1e-6), 0.0)
    t = np.where(found, jc + np.clip(frac, 0, 1), np.nan)
    g0 = np.clip(jc + 1 - pre_gate, 0, ns); gs = np.minimum(g0 + short_gate, ns); gl = np.minimum(g0 + long_gate, ns)
    cs = np.zeros((n, ns + 1)); np.cumsum(s, 1, out=cs[:, 1:])
    qs = cs[rows, gs] - cs[rows, g0]; ql = cs[rows, gl] - cs[rows, g0]
    valid = found & (amp >= min_amp) & (ql > 0) & ((gl - g0) == long_gate)
    return dict(baseline=base, noise=noise, amp=amp, peak=pk, t=t, qshort=qs, qlong=ql, valid=valid)


def gauss(x, a, m, s): return a*np.exp(-0.5*((x - m)/s)**2)
def gauss2(x, a1, m1, s1, a2, m2, s2): return gauss(x, a1, m1, s1) + gauss(x, a2, m2, s2)


def two_bands(y):
    """Two Gaussians on a PSD projection (histogram on the bins PB). The lower band is called gamma, the upper
    neutron. Seeds: the main peak and a second peak at fixed offsets on either side; the lowest chi-square wins.
    Returns None for fewer than 300 entries or when no fit converges. FoM = distance of the band centres over the sum
    of their full widths at half maximum. resolved: the smaller band holds more than 3 % of the area of the larger
    one and the centres are further apart than half of the smaller width."""
    from scipy.optimize import curve_fit                 # here, not at the top: process() alone needs numpy only
    y = y.astype(float)
    if y.sum() < 300: return None
    ys = np.convolve(y, np.ones(3)/3, 'same'); i = int(np.argmax(ys)); m = PC[i]
    k0 = k1 = i
    while k0 > 0 and ys[k0 - 1] > 0.5*ys[i]: k0 -= 1
    while k1 < len(ys) - 1 and ys[k1 + 1] > 0.5*ys[i]: k1 += 1
    s = max(2*min(m - PC[k0], PC[k1] - m)/2.3548, 0.004); sg = np.sqrt(np.maximum(y, 1)); best = None
    for d in (-0.10, -0.07, -0.05, -0.035, -0.025, 0.025, 0.035, 0.05, 0.07, 0.10):
        j = int(np.argmin(np.abs(PC - (m + d))))
        try: p, _ = curve_fit(gauss2, PC, y, [ys[i], m, s, max(ys[j], 1.0), m + d, s], sigma=sg, bounds=([0, 0, 0.002, 0, 0, 0.002], [np.inf, 0.7, 0.2, np.inf, 0.7, 0.2]))
        except Exception: continue
        chi = float((((y - gauss2(PC, *p))/sg)**2).sum())
        if best is None or chi < best[0]: best = (chi, p)
    if best is None: return None
    chi, p = best; a = sorted([(p[1], abs(p[2]), p[0]), (p[4], abs(p[5]), p[3])]); (mg, sg_, ag), (mn, sn, an) = a
    area_g, area_n = ag*sg_, an*sn
    resolved = bool(min(area_g, area_n) > 0.03*max(area_g, area_n) and (mn - mg) > 0.5*min(sg_, sn))
    return dict(gamma=mg, neutron=mn, sigma_gamma=sg_, sigma_neutron=sn, fom=float((mn - mg)/(2.3548*(sg_ + sn))), neutron_over_gamma=float(area_n/area_g),
                chi2=chi, ndf=int(len(PC) - 6), resolved=resolved, events=int(y.sum()))
