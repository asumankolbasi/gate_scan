'use strict';
// The requests of app.js go to a worker that runs the
// analysis in this browser (engine.worker.mjs), the fits to several fit workers (fit.worker.mjs). The files the user
// chooses are read where they are; nothing is uploaded.
const VERSION = new URL(document.currentScript.src).search;      // '?v=…' of the published copy: workers and Python files are loaded with it, so that a new version is not mixed with cached files of the one before
class Engine {
  constructor(say) {
    this.calls = new Map(); this.n = 0; this.fitters = [];
    this.worker = new Worker('engine.worker.mjs' + VERSION, {type: 'module'});
    this.worker.onmessage = ev => this.receive(ev.data);
    this.worker.onerror = ev => { for (const c of this.calls.values()) c.reject(new Error(ev.message || 'the analysis could not be started in this browser')); this.calls.clear(); };
    this.ready = this.send('start', {}, say);
  }

  send(type, data, say) {
    return new Promise((resolve, reject) => { const id = ++this.n; this.calls.set(id, {resolve, reject, say}); this.worker.postMessage({id, type, ...data}); });
  }

  receive(m) {
    const c = this.calls.get(m.id);
    if (m.fits) {
      this.fit(m.fits, c && c.say).then(results => this.worker.postMessage({type: 'fitted', id: m.id, results}), e => this.worker.postMessage({type: 'fitted', id: m.id, error: e.message}));
      return;
    }
    if (!c) return;
    if (m.progress !== undefined) { if (c.say) c.say(m.progress); return; }
    this.calls.delete(m.id);
    if (m.error !== undefined) c.reject(new Error(m.error)); else c.resolve(m.result);
  }

  // The requests of the page, by their paths.
  call(path, body, say) {
    if (path === '/api/pick') return this.pick(body && body.folder, say);     // at once: a file dialog opens only from the click itself
    return this.ready.then(() => this.send('call', {path, body}, say)).then(r => { if (path === '/api/state') r.picker = true; return r; });
  }

  // The dialog of the browser: for files (a ROOT file of the
  // acquisition system and its .config files) or for a folder (a CoMPASS acquisition). The browser hands over the
  // files of a chosen folder for reading only; its dialog may call that "upload", nothing is sent.
  pick(folder, say) {
    return new Promise(resolve => {
      const inp = document.getElementById(folder ? 'folderpick' : 'filepick'); inp.value = '';
      inp.oncancel = () => resolve({cancelled: true});
      inp.onchange = () => {
        const files = Array.from(inp.files, f => ({path: f.webkitRelativePath || f.name, file: f}));
        if (!files.length) return resolve({cancelled: true});
        this.warm();
        this.ready.then(() => this.send('open', {files}, say)).then(resolve, e => resolve({error: e.message}));
      };
      inp.click();
    });
  }

  // Fit workers: started when the first file is opened, so that they are loaded when the first scan needs them.
  warm() {
    if (this.fitters.length) return;
    const n = Math.max(1, Math.min(8, (navigator.hardwareConcurrency || 4) - 1));
    for (let i = 0; i < n; i++) {
      const w = new Worker('fit.worker.mjs' + VERSION, {type: 'module'}), f = {worker: w, jobs: new Map(), n: 0};
      f.ready = new Promise((resolve, reject) => {
        w.onerror = ev => reject(new Error(ev.message || 'a fit worker could not be started'));
        w.onmessage = ev => {
          const m = ev.data;
          if (m.ready) return resolve();
          if (m.failed) return reject(new Error(m.failed));
          const j = f.jobs.get(m.id); f.jobs.delete(m.id);
          if (j) { if (m.error !== undefined) j.reject(new Error(m.error)); else j.resolve(m.results); }
        };
      });
      f.ready.catch(() => {});
      f.fit = jobs => new Promise((resolve, reject) => { const id = ++f.n; f.jobs.set(id, {resolve, reject}); w.postMessage({id, jobs}); });
      this.fitters.push(f);
    }
  }

  // jobs: [[histogram, shift], ...] -> results in the same order; every worker takes four at a time.
  async fit(jobs, say) {
    this.warm();
    const results = new Array(jobs.length); let next = 0, done = 0;
    if (say) say(`fitting the two bands: 0 / ${jobs.length} (loading the fit workers)`);
    await Promise.all(this.fitters.map(async f => {
      await f.ready;
      while (next < jobs.length) {
        const a = next; next += 4;
        const r = await f.fit(jobs.slice(a, a + 4));
        r.forEach((x, k) => { results[a + k] = x; }); done += r.length;
        if (say) say(`fitting the two bands: ${done} / ${jobs.length}`);
      }
    }));
    return results;
  }
}
