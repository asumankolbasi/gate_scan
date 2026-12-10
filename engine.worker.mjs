// The analysis inside the browser. Pyodide runs the Python code of the
// interface (py/*.py); JSROOT reads where the baskets of the trees lie; the files
// the user chose are made visible to Python as read-only files (WORKERFS). Nothing is sent anywhere.
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/';
const JSROOT = 'https://cdn.jsdelivr.net/npm/jsroot@7.12.0/modules/';
const SOURCES = ['answers.py', 'backend.py', 'baskets.py', 'browser.py', 'compass.py', 'core.py', 'ddaq.py', 'fitpool.py', 'pulse.py'];
let py, B, root, mounted = null, count = 0, queue = Promise.resolve();
const VERSION = new URL(import.meta.url).search;
const waiting = new Map();                               // requests that wait for fits done by the page

async function start(say) {
  say('loading Python');
  const {loadPyodide} = await import(PYODIDE + 'pyodide.mjs');
  py = await loadPyodide({indexURL: PYODIDE});
  await py.loadPackage('numpy');
  say('loading the analysis');
  py.FS.mkdirTree('/home/pyodide/gs');
  await Promise.all(SOURCES.map(async n => {
    const r = await fetch(new URL('py/' + n + VERSION, import.meta.url));
    if (!r.ok) throw new Error(`${n}: ${r.status}`);
    py.FS.writeFile('/home/pyodide/gs/' + n, await r.text());
  }));
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide/gs')");
  B = py.pyimport('browser');
  globalThis.window ??= globalThis;                      // JSROOT looks at window when it is loaded
  root = await import(JSROOT + 'io.mjs');
  return true;
}

// Where the baskets of every branch of every tree of a ROOT file lie (highest cycle of each tree).
async function describe(file) {
  const f = await root.openFile(file), keys = new Map(), trees = {};
  for (const k of f.fKeys) if (k.fClassName === 'TTree' && !(keys.get(k.fName)?.fCycle > k.fCycle)) keys.set(k.fName, k);
  for (const k of keys.values()) {
    const t = await f.readObject(k.fName, k.fCycle), branches = {};
    for (const b of t.fBranches?.arr || []) {
      let n = 0; while (n < b.fMaxBaskets && b.fBasketBytes[n] > 0) n++;
      branches[b.fName] = {title: b.fTitle, cls: b._typename, classname: b.fClassName || '', compress: b.fCompress, seek: Array.from(b.fBasketSeek.slice(0, n), Number), nbytes: Array.from(b.fBasketBytes.slice(0, n), Number),
        first: Array.from(b.fBasketEntry.slice(0, n), Number), loose: (b.fBaskets?.arr || []).some(x => x) || (b.fBranches?.arr || []).length > 0};
    }
    trees[k.fName] = {entries: Number(t.fEntries), branches};
  }
  return trees;
}

// Python packages for the compression of a file (zlib is always there): ROOT's number of the method -> package.
const PACKAGES = {2: 'lzma', 4: 'lz4', 5: 'zstandard'}, loaded = new Set();
// alone: the file is what the user opened (not one of several files of a folder), so a file that cannot be read is
// reported in plain words; in a folder such a file is passed over.
async function register(path, file, alone) {
  let trees = {};
  try { trees = await describe(file); }
  catch (e) {
    if (alone) throw new Error(`${file.name}: this file holds no data (${file.size < 100000 ? file.size.toLocaleString('en-US') + ' bytes' : 'its list of contents cannot be read'}). It is empty or was not written to the end.`);
  }
  for (const t of Object.values(trees)) for (const b of Object.values(t.branches)) {
    const name = PACKAGES[Math.floor(b.compress / 100)];
    if (name && !loaded.has(name)) { loaded.add(name); try { await py.loadPackage(name); } catch (e) { /* reading says what is missing */ } }
  }
  if (alone && !Object.values(trees).some(t => t.entries > 0 && t.branches.trace1)) throw new Error(`${file.name}: no waveforms in this file (no dta or dtb tree with records and traces).`);
  B.register(path, JSON.stringify(trees));
}

// files: [{path, file}] as the user chose them -> the path Python opens: the folder of a CoMPASS acquisition (the
// one with settings.xml and RAW), one ROOT file of the collaboration's acquisition system with its .config files, or
// the frame files of one back-end acquisition (<name>_dma0.bin, <name>_dma1.bin, with <name>_meta.json if it exists).
async function open(files, say) {
  if (mounted) { try { py.FS.unmount(mounted); } catch (e) { /* nothing was mounted */ } B.forget(); mounted = null; }
  const settings = files.filter(f => /(^|\/)settings\.xml$/i.test(f.path)); let roots, path;
  if (settings.length > 1) throw new Error('this folder holds several acquisitions; choose the folder of one (the one with settings.xml and RAW)');
  if (settings.length) {
    const top = settings[0].path.replace(/\/?settings\.xml$/i, ''), raw = (top ? top + '/' : '') + 'RAW/';
    files = files.filter(f => f.path === settings[0].path || f.path === (top ? top + '/' : '') + 'run.info' || f.path.startsWith(raw));
    roots = files.filter(f => /\.root$/i.test(f.path) && !f.path.slice(raw.length).includes('/')); path = top;
    if (!roots.length) throw new Error('no ROOT list files in the RAW folder of this acquisition');
  } else if (files.some(f => /_dma\d+\.bin$/i.test(f.path)) && !files.some(f => f.path.includes('/'))) {
    const bins = files.filter(f => /_dma\d+\.bin$/i.test(f.path)), names = new Set(bins.map(f => f.path.replace(/_dma\d+\.bin$/i, '')));
    if (names.size > 1) throw new Error('these frame files belong to several acquisitions; choose the files of one (<name>_dma0.bin, <name>_dma1.bin, <name>_meta.json)');
    files = files.filter(f => f.path.startsWith([...names][0] + '_')); roots = []; path = bins[0].path;
  } else {
    roots = files.filter(f => /\.root$/i.test(f.path));
    if (files.some(f => f.path.includes('/'))) throw new Error('no settings.xml in this folder: choose the folder of a CoMPASS acquisition (the one with settings.xml and RAW)');
    if (roots.length !== 1) throw new Error('choose one ROOT file of the acquisition system together with its .config files, or the .bin frame files of one back-end acquisition');
    path = roots[0].path;
  }
  const dir = `/data/${++count}`; py.FS.mkdirTree(dir);
  py.FS.mount(py.FS.filesystems.WORKERFS, {blobs: files.map(f => ({name: f.path, data: f.file}))}, dir); mounted = dir;
  for (const [i, f] of roots.entries()) { say(`reading the trees of the file${roots.length > 1 ? `s: ${i + 1} / ${roots.length}` : ''}`); await register(`${dir}/${f.path}`, f.file, !settings.length); }
  return {path: path ? `${dir}/${path}` : dir};
}

// One request of the page. When fits are needed the page does them and the request is repeated.
async function call(id, path, body, say) {
  for (;;) {
    const r = JSON.parse(B.call(path, JSON.stringify(body ?? {}), say));
    if ('ok' in r) return r.ok;
    if (r.error !== undefined) throw new Error(r.error);
    const results = await new Promise((resolve, reject) => { waiting.set(id, {resolve, reject}); self.postMessage({id, fits: JSON.parse(B.pending())}); });
    B.fitted(JSON.stringify(results));
  }
}

self.onmessage = ev => {
  const m = ev.data;
  if (m.type === 'fitted') { const w = waiting.get(m.id); waiting.delete(m.id); if (w) m.error !== undefined ? w.reject(new Error(m.error)) : w.resolve(m.results); return; }
  queue = queue.then(async () => {                       // one request at a time
    const say = t => self.postMessage({id: m.id, progress: String(t)});
    try {
      const result = m.type === 'start' ? await start(say) : m.type === 'open' ? await open(m.files, say) : await call(m.id, m.path, m.body, say);
      self.postMessage({id: m.id, result});
    } catch (e) { self.postMessage({id: m.id, error: String(e.message || e).trim().split('\n').pop()}); }
  });
};
