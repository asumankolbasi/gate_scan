'use strict';
const $ = id => document.getElementById(id);
const S = {info: null, res: null, tab: 'scan', wave: null, sel: null, detail: null, busy: false};
const fmt = (v, n = 2) => v == null || !isFinite(v) ? '–' : Number(v).toFixed(n);
const num = v => Number(v).toLocaleString('en-US');
const g = v => String(Number(Number(v).toPrecision(6)));
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const mix = (a, b, t) => { const p = rgb(a), q = rgb(b); return `rgb(${p.map((v, i) => Math.round(v + (q[i] - v) * t)).join(',')})`; };

let ENGINE = null;                                        // the analysis in this browser (engine.js); not set where a server answers the requests
async function api(path, body) {
  if (ENGINE) return ENGINE.call(path, body);
  const r = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
async function job(path, body, alive = () => true) {
  if (ENGINE) { const r = await ENGINE.call(path, body, m => { if (alive()) status(m + ' …'); }); return alive() ? r : null; }
  const {job: id} = await api(path, body);
  for (;;) {
    await new Promise(r => setTimeout(r, 400));
    const j = await api('/api/job?id=' + id);
    if (!alive()) return null;                                  // the acquisition was closed: its job finishes on the server, the page no longer follows it
    if (j.state === 'running') { status(j.message + ' …'); continue; }
    if (j.state === 'error') throw new Error(j.message);
    return j.result;
  }
}
function status(msg, error) { const s = $('status'); s.textContent = msg || ''; s.className = error ? 'error' : ''; }
function tip(html, ev) {
  const t = $('tip');
  if (!html) { t.hidden = true; return; }
  t.innerHTML = html; t.hidden = false;
  const w = t.offsetWidth, h = t.offsetHeight;
  t.style.left = Math.min(ev.clientX + 14, innerWidth - w - 8) + 'px';
  t.style.top = (ev.clientY + 16 + h > innerHeight ? ev.clientY - h - 10 : ev.clientY + 16) + 'px';
}

// ---------------------------------------------------------------- controls
async function hasServer() {
  try { const r = await fetch('/api/state'); return r.ok && (r.headers.get('content-type') || '').includes('json'); } catch (e) { return false; }
}
async function init() {
  if (!await hasServer()) {                              // the page as published on the web: the analysis runs in this browser
    status('loading the analysis into this browser …'); $('badge').textContent = 'in this browser · read-only';
    $('openbtn').textContent = 'Open file…'; $('openfolder').hidden = false;       // a browser has one dialog for files and another for folders
    ENGINE = new Engine(m => status(m + ' …'));
  }
  const st = await api('/api/state');
  S.defaults = st; S.slices0 = $('slices').value; $('openbtn').disabled = !st.picker;
  cacheInfo(st);
  modeChanged();
  status(ENGINE ? 'Open file…: a ROOT file of the acquisition system with its .config files, or the .bin frame files of a back-end acquisition. Open folder…: a CoMPASS acquisition.' : st.picker ? 'press Open… to begin' : 'the Open window needs macOS');
}
function cacheInfo(st) { $('cacheinfo').textContent = `Cache: ${st.cache_mb} MB of at most ${g(st.cache_limit_mb)} MB`; }
async function clearCache() { const r = await api('/api/clear_cache', {}); cacheInfo(await api('/api/state')); status(`cache cleared: ${r.removed} files removed`); }
async function pickAndOpen(folder) {
  status('choose in the Open window …'); const r = await (ENGINE ? ENGINE.call('/api/pick', {folder}, m => status(m + ' …')) : api('/api/pick', {}));
  if (r.cancelled) return status('');
  if (r.error) throw new Error(r.error);
  await openAcq(r.path);
}
function closeAcq() {
  // back to the state before anything was opened; files are only read, so there is nothing to save
  S.info = null; S.res = null; S.sel = null; S.detail = null; S.wave = null; S.token = (S.token || 0) + 1; S.wtoken = (S.wtoken || 0) + 1;
  $('acqinfo').innerHTML = ''; $('treebox').hidden = true; $('tree').innerHTML = ''; $('cha').innerHTML = ''; $('chb').innerHTML = '';
  $('results').hidden = true; $('empty').hidden = false; $('wave').hidden = true; $('wempty').hidden = false; $('room').textContent = '';
  $('scan').disabled = true; $('closebtn').disabled = true; tip(null); status('closed; press Open… to begin');
}
async function openAcq(folder) {
  status('reading the settings …'); $('scan').disabled = true;
  let info; try { info = await api('/api/open', {folder}); } catch (e) { $('scan').disabled = !S.info; throw e; }      // a failed opening leaves the acquisition before usable
  S.info = info; S.res = null; S.sel = null; S.detail = null; $('results').hidden = true; $('empty').hidden = false; $('closebtn').disabled = false;      // another acquisition: results of the one before are not kept on screen
  $('treebox').hidden = !(info.trees && info.trees.length > 1); if (info.trees) { $('tree').innerHTML = info.trees.map(t => `<option value="${t.path}">${t.tree}</option>`).join(''); $('tree').value = info.path; }
  const wf = info.channels.filter(c => c.samples > 0);
  $('acqinfo').innerHTML = `<strong>${info.name}</strong> · ${info.board || ''} · ${fmt(info.sample_ns, 3)} ns per sample${info.start ? ' · ' + info.start : ''}${info.real ? ' · ' + info.real : ''}<br>` +
    info.channels.map(c => info.kind === 'ddaq' ? `CH${c.channel}: ${num(c.records)} records, ${c.samples} samples, ${c.polarity}, ${c.input_range}, ${c.charge_sensitivity} per channel, pulses start near ${g(Math.round(c.pre_trigger_ns))} ns`
      : `CH${c.channel}: ${num(c.records)} records, ${c.samples ? c.samples + ' samples' : 'no waveforms'}, ${c.polarity}${c.input_range ? ', ' + c.input_range : ''}`).join('<br>') +
    (info.kind === 'ddaq' && !info.config ? '<br>no configuration file beside the ROOT file: polarity from the data, no charge scale' : '');
  const other = info.kind !== 'compass'; $('despike').disabled = false; $('slices').value = other ? '' : S.slices0; unitLabels(wf.length && wf.every(c => c.fc_per_channel) ? 'ADC ch' : 'LSB·samples');
  $('slicehint').textContent = info.kind === 'compass' ? 'as in the CoMPASS energy spectrum; empty = 500 wide up to the 99 % point'
    : (wf.length && wf.every(c => c.fc_per_channel) ? 'charge channels of the digitizer; ' : 'no charge scale; ') + 'empty = five slices between the 30 % and 99 % points';
  for (const id of ['cha', 'chb']) { $(id).innerHTML = wf.map(c => `<option value="${c.channel}">CH${c.channel}</option>`).join(''); }
  if (wf.length < 2) { status('this acquisition has fewer than two channels with waveforms', true); return; }
  $('cha').value = info.pair[0]; $('chb').value = info.pair[1]; applyDefaults(info.defaults, true);
  $('scan').disabled = false; status('');
  S.wave = null; $('windex').value = 0; $('wave').hidden = true; $('wempty').hidden = false; if (S.tab === 'wave') loadWave(0);
}
function applyDefaults(p, gates) {
  S.params = p;
  $('mode').value = p.mode; $('threshold').value = p.threshold; $('cfd_fraction').value = p.cfd_fraction; $('pre_gate_ns').value = g(p.pre_gate_ns);
  $('baseline_samples').value = p.baseline_samples; $('despike').checked = p.despike;
  if (gates) { $('short_ns').value = p.short_ns.join(', '); $('long_ns').value = p.long_ns.join(', '); }
  $('room').textContent = `Longest gate that fits into the record: about ${Math.floor(p.longest_gate_ns)} ns. The energy of an event, √(QA·QB) of both ends, is integrated over the longest long gate of the list.`;
  modeChanged();
}
async function pairChanged() {
  if (!S.info) return;
  try { applyDefaults(await api('/api/params', {folder: S.info.path, cha: $('cha').value, chb: $('chb').value}), false); } catch (e) { status(e.message, true); }
  S.wave = null; $('windex').value = 0; if (S.tab === 'wave') loadWave(0);
}
function modeChanged() { const led = $('mode').value === 'led'; $('fracbox').style.display = led ? 'none' : ''; }
async function scan() {
  if (S.busy || !S.info) return;
  S.busy = true; $('scan').disabled = true; status('starting …');
  const body = {folder: S.info.path, cha: +$('cha').value, chb: +$('chb').value, mode: $('mode').value, threshold: +$('threshold').value, cfd_fraction: +$('cfd_fraction').value,
    pre_gate_ns: +$('pre_gate_ns').value, baseline_samples: +$('baseline_samples').value, despike: $('despike').checked, short_ns: $('short_ns').value, long_ns: $('long_ns').value,
    slices: $('slices').value, max_pairs: $('max_pairs').value};
  try {
    const mine = S.info, res = await job('/api/scan', body, () => S.info === mine);
    if (S.info !== mine) { S.busy = false; $('scan').disabled = !S.info; return; }          // closed or another acquisition opened meanwhile
    S.res = res; S.sel = null; S.detail = null; render(); status('done'); api('/api/state').then(cacheInfo);
    const b = S.res.best.findIndex(x => x); if (b >= 0) select(b, S.res.best[b][0], S.res.best[b][1]);
  } catch (e) { status(e.message, true); }
  S.busy = false; $('scan').disabled = !S.info;
}

// ---------------------------------------------------------------- results
function render() {
  const r = S.res; $('empty').hidden = true; $('results').hidden = false; $('detail').hidden = true;
  $('title').textContent = `${r.name} · CH${r.channels[0]} + CH${r.channels[1]}`;
  unitLabels(r.unit); renderMaps();
}
function sliceName(s) { return `${num(s[0])}–${num(s[1])} ${S.res.unit}`; }
function unitLabels(unit) { $('sliceunit').textContent = unit; $('wunit').textContent = unit; }
const value = (i, j, k) => S.res.fom[i][j][k];
function renderMaps() {
  const r = S.res, lo = css('--seq-lo'), hi = css('--seq-hi'), ink = css('--ink'), inkHi = css('--seq-ink-hi');
  let vmax = 0;
  r.fom.forEach(m => m.forEach(row => row.forEach(x => { if (x != null && x > vmax) vmax = x; })));
  let h = '';
  r.slices.forEach((s, i) => {
    const b = r.best[i], bt = b ? `best gates ${g(r.shorts_ns[b[1]])} / ${g(r.longs_ns[b[0]])} ns: ${fmt(r.fom[i][b[0]][b[1]])}` : 'bands not separated with any gate pair';
    h += `<div class="card"><h3>${sliceName(s)}</h3><div class="sub">${num(r.events[i])} events · ${bt}</div><div class="hm" style="grid-template-columns:38px repeat(${r.shorts_ns.length},minmax(0,1fr))">`;
    for (let j = r.longs_ns.length - 1; j >= 0; j--) {
      h += `<div class="lab">${g(r.longs_ns[j])}</div>`;
      r.shorts_ns.forEach((sn, k) => {
        if (sn >= r.longs_ns[j]) { h += '<div class="cell off"></div>'; return; }
        const v = value(i, j, k), cls = ['cell']; let style = '', txt = '·';
        if (v == null) cls.push('un');
        else { const t = vmax ? v / vmax : 0; style = `background:${mix(lo, hi, t)};color:${t > 0.55 ? inkHi : ink}`; txt = fmt(v); }
        if (b && b[0] === j && b[1] === k) cls.push('best'); if (S.sel && S.sel[0] === i && S.sel[1] === j && S.sel[2] === k) cls.push('sel');
        h += `<button class="${cls.join(' ')}" style="${style}" data-i="${i}" data-j="${j}" data-k="${k}" aria-label="short ${g(sn)} ns, long ${g(r.longs_ns[j])} ns: ${txt}">${txt}</button>`;
      });
    }
    h += '<div></div>' + r.shorts_ns.map(v => `<div class="lab x">${g(v)}</div>`).join('') + '</div><div class="axis">short gate (ns) → · rows: long gate (ns)</div></div>';
  });
  $('maps').innerHTML = h;
}
async function select(i, j, k) {
  S.sel = [i, j, k]; renderMaps(); await loadDetail();
}
async function loadDetail() {
  const r = S.res, [i, j, k] = S.sel, token = S.token = (S.token || 0) + 1;
  try {
    status('reading the PSD map …');
    const d = await job('/api/detail', {key: r.key, slices: r.slices, j, k}, () => token === S.token);
    if (token !== S.token) return;                       // a later click has replaced this request
    S.detail = d; status(''); renderDetail();
  } catch (e) { if (token === S.token) status(e.message, true); }
}

// ---------------------------------------------------------------- detail: PSD against light, projections
function psdRange(d) {
  const n = d.psd_edges[2], tot = new Array(n).fill(0); let sum = 0;
  for (const row of d.hist) row.forEach((c, b) => { tot[b] += c; sum += c; });
  let acc = 0, a = 0, b = n - 1;
  for (let q = 0; q < n; q++) { acc += tot[q]; if (acc >= 0.002 * sum) { a = q; break; } }
  acc = 0; for (let q = n - 1; q >= 0; q--) { acc += tot[q]; if (acc >= 0.002 * sum) { b = q; break; } }
  const w = (d.psd_edges[1] - d.psd_edges[0]) / n;
  return [Math.max(d.psd_edges[0], d.psd_edges[0] + (a - 6) * w), Math.min(d.psd_edges[1], d.psd_edges[0] + (b + 7) * w)];
}
function ticks(lo, hi, n) {
  const raw = (hi - lo) / n, p = Math.pow(10, Math.floor(Math.log10(raw))), step = [1, 2, 5, 10].map(m => m * p).find(s => s >= raw), out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toPrecision(10));
  return out;
}
function renderDetail() {
  const r = S.res, d = S.detail, [i, j, k] = S.sel; $('detail').hidden = false;
  $('dtitle').textContent = `PSD versus energy · short ${g(r.shorts_ns[k])} ns / long ${g(r.longs_ns[j])} ns`;
  drawMap(); drawProj();
}
function drawMap() {
  const r = S.res, d = S.detail, cv = $('map'), dpr = devicePixelRatio || 1, W = cv.clientWidth, H = 380; cv.width = W * dpr; cv.height = H * dpr;
  const c = cv.getContext('2d'); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H);
  const m = {l: 58, r: 92, t: 12, b: 42}, [y0, y1] = psdRange(d), x0 = d.light_edges[0], x1 = d.light_edges[1], nx = d.light_edges[2], ny = d.psd_edges[2];
  const X = v => m.l + (v - x0) / (x1 - x0) * (W - m.l - m.r), Y = v => H - m.b - (v - y0) / (y1 - y0) * (H - m.t - m.b);
  const dx = (x1 - x0) / nx, dy = (d.psd_edges[1] - d.psd_edges[0]) / ny, lo = css('--seq-lo'), hi = css('--seq-hi'); let vmax = 1;
  for (const row of d.hist) for (const v of row) if (v > vmax) vmax = v;
  const lv = Math.log(vmax + 1);
  d.hist.forEach((row, a) => row.forEach((v, b) => {
    const ya = d.psd_edges[0] + b * dy; if (!v || ya < y0 - dy || ya > y1) return;
    c.fillStyle = mix(lo, hi, Math.log(v + 1) / lv); c.fillRect(X(x0 + a * dx), Y(ya + dy), Math.ceil(X(x0 + dx) - X(x0)) , Math.ceil(Y(ya) - Y(ya + dy)));
  }));
  c.strokeStyle = css('--line'); c.fillStyle = css('--muted'); c.font = '11px -apple-system,sans-serif'; c.lineWidth = 1;
  c.textAlign = 'center'; for (const v of ticks(x0, x1, 8)) { c.beginPath(); c.moveTo(X(v), H - m.b); c.lineTo(X(v), H - m.b + 4); c.stroke(); c.fillText(num(v), X(v), H - m.b + 16); }
  c.textAlign = 'right'; for (const v of ticks(y0, y1, 6)) { c.beginPath(); c.moveTo(m.l - 4, Y(v)); c.lineTo(m.l, Y(v)); c.stroke(); c.fillText(fmt(v, 2), m.l - 7, Y(v) + 4); }
  c.strokeRect(m.l, m.t, W - m.l - m.r, H - m.t - m.b);
  c.textAlign = 'center'; c.fillText(`energy √(QA·QB) (${r.unit})`, m.l + (W - m.l - m.r) / 2, H - 8);
  // colour bar: events per bin, logarithmic, from 1 (bins without events are not drawn) to the fullest bin
  const bx = W - m.r + 14, bw = 12, bh = H - m.t - m.b, lmax = Math.log(vmax), BY = v => H - m.b - (lmax > 0 ? Math.log(v) / lmax : 1) * bh;
  for (let i = 0; i < bh; i++) { c.fillStyle = mix(lo, hi, Math.log(Math.exp((i + 0.5) / bh * lmax) + 1) / lv); c.fillRect(bx, H - m.b - i - 1, bw, 1); }
  c.strokeRect(bx, m.t, bw, bh); c.fillStyle = css('--muted'); c.textAlign = 'left';
  const marks = [vmax]; for (let v = 1; v < vmax; v *= 10) if (BY(v) - BY(vmax) > 13) marks.push(v);
  for (const v of marks) { c.beginPath(); c.moveTo(bx + bw, BY(v)); c.lineTo(bx + bw + 4, BY(v)); c.stroke(); c.fillText(num(v), bx + bw + 7, Math.min(Math.max(BY(v) + 4, m.t + 9), H - m.b)); }
  c.save(); c.translate(W - 6, m.t + bh / 2); c.rotate(-Math.PI / 2); c.textAlign = 'center'; c.fillText('events per bin', 0, 0); c.restore();
  c.save(); c.translate(14, m.t + (H - m.t - m.b) / 2); c.rotate(-Math.PI / 2); c.fillText('PSD = 1 − Qshort / Qlong', 0, 0); c.restore();
  c.setLineDash([3, 4]); c.strokeStyle = css('--muted');
  const edges = new Set(); d.slices.forEach(s => s.light.forEach(v => edges.add(v)));
  for (const v of edges) if (v > x0 && v < x1) { c.beginPath(); c.moveTo(X(v), m.t); c.lineTo(X(v), H - m.b); c.stroke(); }
  c.setLineDash([]);
  d.slices.forEach(s => {
    if (!s.fit || !s.fit.separated) return; const xc = X(0.5 * (s.light[0] + s.light[1]));
    for (const [band, col, off] of [['gamma', css('--s1'), 0], ['neutron', css('--s2'), 0]]) {      // both bands at the centre of the light slice
      const mu = s.fit[band], sg = s.fit['sigma_' + band]; if (mu < y0 || mu > y1) continue;
      c.strokeStyle = css('--surface'); c.lineWidth = 5; c.beginPath(); c.moveTo(xc + off, Y(mu - sg)); c.lineTo(xc + off, Y(mu + sg)); c.stroke();
      c.strokeStyle = col; c.lineWidth = 2; c.beginPath(); c.moveTo(xc + off, Y(mu - sg)); c.lineTo(xc + off, Y(mu + sg)); c.stroke();
      c.fillStyle = col; c.beginPath(); c.arc(xc + off, Y(mu), 5, 0, 2 * Math.PI); c.fill(); c.strokeStyle = css('--surface'); c.lineWidth = 2; c.stroke();
    }
  });
  cv.onmousemove = ev => {
    const b = cv.getBoundingClientRect(), px = ev.clientX - b.left, py = ev.clientY - b.top;
    const lx = x0 + (px - m.l) / (W - m.l - m.r) * (x1 - x0), py_ = y0 + (H - m.b - py) / (H - m.t - m.b) * (y1 - y0);
    const a = Math.floor((lx - x0) / dx), q = Math.floor((py_ - d.psd_edges[0]) / dy);
    if (a < 0 || a >= nx || q < 0 || q >= ny || py_ < y0 || py_ > y1) return tip(null);
    tip(`energy ${num(Math.round(x0 + a * dx))}–${num(Math.round(x0 + (a + 1) * dx))} ${r.unit}<br>PSD ${fmt(d.psd_edges[0] + q * dy, 3)}–${fmt(d.psd_edges[0] + (q + 1) * dy, 3)}<br><strong>${num(d.hist[a][q])} events</strong>`, ev);
  };
  cv.onmouseleave = () => tip(null);
}
function projRange(d, dp) {
  // common PSD range of the projections: the bins of the light slices that hold more than 0.5 % of their slice maximum
  let lo = Infinity, hi = -Infinity;
  for (const s of d.slices) { const top = Math.max(...s.counts); if (!top) continue; s.counts.forEach((c, b) => { if (c > 0.005 * top) { lo = Math.min(lo, s.p0 + b * dp); hi = Math.max(hi, s.p0 + (b + 1) * dp); } }); }
  if (!isFinite(lo)) return psdRange(d);
  const pad = Math.max(0.15 * (hi - lo), 4 * dp); return [lo - pad, hi + pad];
}
function drawProj() {
  const r = S.res, d = S.detail, n = d.psd_edges[2], dp = (d.psd_edges[1] - d.psd_edges[0]) / n, [y0, y1] = projRange(d, dp), W = 360, H = 210, m = {l: 44, r: 18, t: 40, b: 30};
  const X = v => m.l + (v - y0) / (y1 - y0) * (W - m.l - m.r); let h = '';
  d.slices.forEach((s, si) => {
    const f = s.fit, top = Math.max(1, ...s.counts) * 1.12, Y = v => H - m.b - v / top * (H - m.t - m.b); let path = '';
    s.counts.forEach((c, b) => { const a = s.p0 + b * dp; if (a + dp < y0 || a > y1) return; path += `${path ? 'L' : 'M'}${X(Math.max(a, y0)).toFixed(1)},${Y(c).toFixed(1)}L${X(Math.min(a + dp, y1)).toFixed(1)},${Y(c).toFixed(1)}`; });
    let curves = '';
    if (f && f.separated) {
      const ratio = f.neutron_over_gamma, parts = [['gamma', 1 / (1 + ratio), 'var(--s1)'], ['neutron', ratio / (1 + ratio), 'var(--s2)']];
      for (const [band, share, col] of parts) {
        const mu = f[band], sg = f['sigma_' + band]; let pth = '';
        for (let q = 0; q <= 120; q++) { const x = y0 + (y1 - y0) * q / 120, y = f.events * share * dp / (Math.sqrt(2 * Math.PI) * sg) * Math.exp(-0.5 * ((x - mu) / sg) ** 2); pth += `${q ? 'L' : 'M'}${X(x).toFixed(1)},${Y(Math.min(y, top)).toFixed(1)}`; }
        curves += `<path d="${pth}" fill="none" stroke="${col}" stroke-width="2"/>`;
      }
    }
    const xt = ticks(y0, y1, 5).map(v => `<line x1="${X(v)}" x2="${X(v)}" y1="${H - m.b}" y2="${H - m.b + 4}" stroke="var(--line)"/><text x="${X(v)}" y="${H - m.b + 16}" text-anchor="middle">${fmt(v, 2)}</text>`).join('');
    const yt = ticks(0, top, 4).map(v => `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--grid)"/><text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${num(v)}</text>`).join('');
    const sepd = f && f.separated;
    const sub = !f ? 'too few events for a fit' : sepd ? `γ ${fmt(f.gamma, 3)} ± ${fmt(f.sigma_gamma, 3)} · n ${fmt(f.neutron, 3)} ± ${fmt(f.sigma_neutron, 3)} · n/γ ${fmt(f.neutron_over_gamma)}` : f.why;
    const head = `${sliceName(s.light)} · ${f ? (sepd ? 'FoM ' + fmt(f.fom) : 'not separated') : 'no fit'}`;
    h += `<div class="card${S.sel && S.sel[0] === si ? ' selcard' : ''}"><svg viewBox="0 0 ${W} ${H}" data-s="${si}" role="img" aria-label="PSD projection, ${head}">` +      // framed: the light slice of the clicked cell

      `<text x="${m.l}" y="15" style="fill:var(--ink);font-size:13px;font-weight:600">${head}</text><text x="${m.l}" y="31">${sub}</text>${yt}${xt}` +
      `<path d="${path}" fill="none" stroke="var(--ink)" stroke-width="1.3"/>${curves}<line class="cross" x1="0" x2="0" y1="${m.t}" y2="${H - m.b}" stroke="var(--muted)" stroke-dasharray="3 3" visibility="hidden"/>` +
      `<text x="${m.l + (W - m.l - m.r) / 2}" y="${H - 1}" text-anchor="middle">PSD</text></svg></div>`;
  });
  $('proj').innerHTML = h;
  for (const svg of $('proj').querySelectorAll('svg')) {
    const s = d.slices[+svg.dataset.s], cross = svg.querySelector('.cross');
    svg.onmousemove = ev => {
      const b = svg.getBoundingClientRect(), x = (ev.clientX - b.left) / b.width * W, v = y0 + (x - m.l) / (W - m.l - m.r) * (y1 - y0), q = Math.floor((v - s.p0) / dp);
      if (v < y0 || v > y1 || q < 0 || q >= n) { cross.setAttribute('visibility', 'hidden'); return tip(null); }
      cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.setAttribute('visibility', 'visible');
      tip(`PSD ${fmt(s.p0 + q * dp, 3)}–${fmt(s.p0 + (q + 1) * dp, 3)}<br><strong>${num(s.counts[q])} events</strong>`, ev);
    };
    svg.onmouseleave = () => { cross.setAttribute('visibility', 'hidden'); tip(null); };
  }
}
// ---------------------------------------------------------------- waveforms of one pair
function showTab(t) {
  S.tab = t; for (const b of $('tabs').children) b.classList.toggle('active', b.dataset.t === t);
  $('tab-scan').hidden = t !== 'scan'; $('tab-wave').hidden = t !== 'wave';
  if (t === 'wave' && S.info && !S.wave) loadWave(0);
  if (t === 'scan' && S.detail && !$('detail').hidden) drawMap();
}
async function loadWave(step) {
  if (!S.info || $('cha').options.length < 2) return;
  const token = S.wtoken = (S.wtoken || 0) + 1;
  const body = {folder: S.info.path, cha: +$('cha').value, chb: +$('chb').value, mode: $('mode').value, threshold: +$('threshold').value, cfd_fraction: +$('cfd_fraction').value,
    pre_gate_ns: +$('pre_gate_ns').value, baseline_samples: +$('baseline_samples').value, despike: $('despike').checked, index: +$('windex').value || 0, step,
    lmin: $('wlmin').value, lmax: $('wlmax').value, short_ns: $('short_ns').value, long_ns: $('long_ns').value, max_pairs: $('max_pairs').value};
  try {
    status('reading the waveforms …'); const w = await job('/api/wave', body, () => token === S.wtoken);
    if (token !== S.wtoken) return;
    S.wave = w; $('windex').value = w.index; status(''); renderWave();
  } catch (e) { if (token === S.wtoken) status(e.message, true); }
}
function renderWave() {
  const w = S.wave, dt = w.sample_ns; $('wempty').hidden = true; $('wave').hidden = false;
  const filt = w.matching < w.pairs ? ` · ${num(w.position + 1)} of ${num(w.matching)} in the energy range` : '';
  $('wtitle').textContent = `${w.name} · event ${num(w.index)} of ${num(w.pairs)}${filt}`;
  const a = 0, b = w.samples;                                                   // always the whole record
  const fixed = w.ends.some(e => e.restored.length);                          // the legend names only what this pair shows
  $('wlegmain').textContent = 'waveform: baseline removed, pulse positive' + (fixed ? ', samples that were 4096 LSB off corrected' : ''); $('wlegraw').hidden = !fixed;
  $('wlegthr').textContent = w.mode === 'cfd' ? 'constant-fraction level' : 'threshold';
  $('wplots').innerHTML = w.ends.map((e, i) => wavePanel(w, e, i, a, b)).join('');
  for (const svg of $('wplots').querySelectorAll('svg')) {
    const e = w.ends[+svg.dataset.e], cross = svg.querySelector('.cross'), W = 720, ml = 62, mr = 16;
    svg.onmousemove = ev => {
      const bb = svg.getBoundingClientRect(), x = (ev.clientX - bb.left) / bb.width * W, q = Math.round(a - 0.5 + (x - ml) / (W - ml - mr) * (b - a));
      if (q < a || q >= b) { cross.setAttribute('visibility', 'hidden'); return tip(null); }
      const xc = ml + (q - a + 0.5) / (b - a) * (W - ml - mr); cross.setAttribute('x1', xc); cross.setAttribute('x2', xc); cross.setAttribute('visibility', 'visible');
      const st = e.stored && Math.abs(e.stored[q] - e.y[q]) > 1 ? `<br>as stored: ${num(Math.round(e.stored[q]))} LSB (corrected by ${num(Math.round(e.y[q] - e.stored[q]))})` : '';
      tip(`sample ${q} · ${g(q * dt)} ns<br><strong>${num(Math.round(e.y[q]))} LSB</strong>${st}`, ev);
    };
    svg.onmouseleave = () => { cross.setAttribute('visibility', 'hidden'); tip(null); };
  }
  const row = (name, f, pair = '') => `<tr><td>${name}</td>${w.ends.map(e => `<td>${f(e)}</td>`).join('')}<td>${pair}</td></tr>`;
  const trg = w.ends.map(e => e.trigger); unitLabels(w.unit);
  $('wtable').innerHTML = `<tr><th>Quantity</th>${w.ends.map((e, i) => `<th>End ${'AB'[i]} · CH${e.channel}</th>`).join('')}<th>Event (both ends)</th></tr>` +
    row('Baseline (LSB, raw scale)', e => fmt(Math.abs(e.baseline), 1)) + row('Baseline noise, rms (LSB)', e => fmt(e.noise, 1)) + row('Amplitude (LSB)', e => num(Math.round(e.amp))) +
    row('Trigger (ns from record start)', e => e.trigger == null ? 'not found' : fmt(e.trigger * dt, 1), trg[0] != null && trg[1] != null ? `A − B: ${fmt((trg[0] - trg[1]) * dt, 2)} ns` : '') +
    row('Samples corrected (bit 12)', e => e.restored.length ? e.restored.map(r => `${r.sample} (${r.was > e.y[r.sample] ? '−' : '+'}4096)`).join(', ') : 'none') +
    row(`Energy of the event, √(QA·QB) with the long gate of ${g(w.light_gate * dt)} ns (${w.unit})`, e => '', num(Math.round(w.light)));
}
function wavePanel(w, e, i, a, b) {
  const dt = w.sample_ns, W = 720, H = 210, m = {l: 62, r: 16, t: 28, b: 32}, seg = e.y.slice(a, b), was = e.stored ? e.stored.slice(a, b) : [];
  let lo = Math.min(0, ...seg, ...was), hi = Math.max(e.level * 1.5, ...seg, ...was); const pad = 0.08 * (hi - lo || 1); lo -= pad; hi += pad;
  const X = q => m.l + (q - a + 0.5) / (b - a) * (W - m.l - m.r), Y = v => H - m.b - (v - lo) / (hi - lo) * (H - m.t - m.b), cl = (q0, q1) => [Math.max(q0, a), Math.min(q1, b)];
  const span = (q0, q1, fill) => { const [u, v] = cl(q0, q1); return v > u ? `<rect x="${X(u - 0.5)}" y="${m.t}" width="${X(v) - X(u)}" height="${H - m.t - m.b}" fill="${fill}"/>` : ''; };
  let h = `<div class="card"><svg viewBox="0 0 ${W} ${H}" data-e="${i}" role="img" aria-label="Waveform of end ${'AB'[i]}, channel ${e.channel}">`;
  h += `<text x="${m.l}" y="16" style="fill:var(--ink);font-size:13px;font-weight:600">End ${'AB'[i]} · CH${e.channel}</text>`;
  h += `<text x="${m.l + 92}" y="16">amplitude ${num(Math.round(e.amp))} LSB · ${e.trigger == null ? 'no trigger found' : 'trigger at ' + fmt(e.trigger * dt, 1) + ' ns'} · stored polarity ${e.polarity}</text>`;
  h += span(0, w.baseline_samples, 'var(--grid)');
  for (const v of ticks(lo, hi, 5)) h += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="${v === 0 ? 'var(--line)' : 'var(--grid)'}"/><text x="${m.l - 7}" y="${Y(v) + 4}" text-anchor="end">${num(v)}</text>`;
  for (const v of ticks(a * dt, b * dt, 10)) h += `<line x1="${X(v / dt)}" x2="${X(v / dt)}" y1="${H - m.b}" y2="${H - m.b + 4}" stroke="var(--line)"/><text x="${X(v / dt)}" y="${H - m.b + 17}" text-anchor="middle">${g(v)}</text>`;
  h += `<rect x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="none" stroke="var(--line)"/>`;
  if (e.level >= lo && e.level <= hi) h += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(e.level)}" y2="${Y(e.level)}" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="5 4"/><text x="${W - m.r - 5}" y="${Y(e.level) - 5}" text-anchor="end">${w.mode === 'cfd' ? 'constant-fraction level' : 'threshold'} ${num(Math.round(e.level))} LSB</text>`;
  if (w.baseline_samples > a) h += `<text x="${m.l + 5}" y="${m.t + 13}">baseline</text>`;
  const trace = y => { let p = ''; for (let q = a; q < b; q++) p += `${q > a ? 'L' : 'M'}${X(q).toFixed(1)},${Y(y[q]).toFixed(1)}`; return p; };
  if (e.stored) h += `<path d="${trace(e.stored)}" fill="none" stroke="var(--raw)" stroke-width="1.5" stroke-linejoin="round"/>`;
  h += `<path d="${trace(e.y)}" fill="none" stroke="var(--s1)" stroke-width="2" stroke-linejoin="round"/>`;
  if (b - a <= 160) for (let q = a; q < b; q++) h += `<circle cx="${X(q).toFixed(1)}" cy="${Y(e.y[q]).toFixed(1)}" r="2.2" fill="var(--s1)"/>`;
  const shown = e.restored.filter(r => r.sample >= a && r.sample < b);
  for (const r of shown) h += `<circle cx="${X(r.sample)}" cy="${Y(r.was)}" r="4.5" fill="var(--surface)" stroke="var(--raw)" stroke-width="2"/><circle cx="${X(r.sample)}" cy="${Y(e.y[r.sample])}" r="4.5" fill="var(--s1)" stroke="var(--surface)" stroke-width="2"/>`;
  if (e.trigger != null && e.trigger >= a - 0.5 && e.trigger <= b - 0.5) h += `<line x1="${X(e.trigger)}" x2="${X(e.trigger)}" y1="${m.t}" y2="${H - m.b}" stroke="var(--s2)" stroke-width="2"/>`;
  h += `<line class="cross" x1="0" x2="0" y1="${m.t}" y2="${H - m.b}" stroke="var(--muted)" stroke-dasharray="3 3" visibility="hidden"/>`;
  h += `<text x="${m.l + (W - m.l - m.r) / 2}" y="${H - 2}" text-anchor="middle">time from the start of the record (ns)</text><text transform="translate(13 ${m.t + (H - m.t - m.b) / 2}) rotate(-90)" text-anchor="middle">LSB</text></svg></div>`;
  return h;
}

function exportJson() {
  if (!S.res) return;
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(S.res, null, 1)], {type: 'application/json'}));
  a.download = `gate_scan_${S.res.name}.json`; a.click(); URL.revokeObjectURL(a.href);
}

// ---------------------------------------------------------------- events
const guard = fn => (...a) => Promise.resolve(fn(...a)).catch(e => status(e.message, true));
$('openbtn').onclick = guard(() => pickAndOpen(false)); $('openfolder').onclick = guard(() => pickAndOpen(true));
$('closebtn').onclick = closeAcq;
$('tree').onchange = guard(() => openAcq($('tree').value));
$('cha').onchange = pairChanged; $('chb').onchange = pairChanged;
$('mode').onchange = modeChanged;
$('scan').onclick = scan;
$('clearcache').onclick = guard(clearCache);
$('tabs').onclick = ev => { if (ev.target.dataset.t) showTab(ev.target.dataset.t); };
$('wprev').onclick = () => loadWave(-1); $('wnext').onclick = () => loadWave(1); $('wrand').onclick = () => loadWave('random');
for (const id of ['windex', 'wlmin', 'wlmax']) $(id).onchange = () => loadWave(0);
$('max_pairs').addEventListener('change', () => { if (S.tab === 'wave' && S.wave) { $('windex').value = 0; loadWave(0); } });
for (const id of ['mode', 'threshold', 'cfd_fraction', 'pre_gate_ns', 'baseline_samples', 'despike']) $(id).addEventListener('change', () => { if (S.tab === 'wave' && S.wave) loadWave(0); });
addEventListener('keydown', ev => {
  if (S.tab !== 'wave' || !S.wave || /INPUT|SELECT|TEXTAREA/.test(ev.target.tagName)) return;
  if (ev.key === 'ArrowRight') { ev.preventDefault(); loadWave(1); } else if (ev.key === 'ArrowLeft') { ev.preventDefault(); loadWave(-1); }
});
$('export').onclick = exportJson;
$('maps').onclick = guard(ev => { const b = ev.target.closest('button.cell'); if (b && !b.classList.contains('off')) return select(+b.dataset.i, +b.dataset.j, +b.dataset.k); });
addEventListener('resize', () => { if (S.detail && !$('detail').hidden) drawMap(); });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (S.res) { renderMaps(); if (S.detail) renderDetail(); } if (S.wave) renderWave(); });
init().catch(e => { $('openbtn').disabled = true; $('openfolder').disabled = true; status(e.message, true); });
