// One of the fit workers of the page: the two-band fits (pulse.py, fitpool.py) in Pyodide.
const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v314.0.8/full/';
const ready = (async () => {
  const {loadPyodide} = await import(PYODIDE + 'pyodide.mjs');
  const py = await loadPyodide({indexURL: PYODIDE});
  await py.loadPackage(['numpy', 'scipy']);
  py.FS.mkdirTree('/home/pyodide/gs');
  for (const n of ['pulse.py', 'fitpool.py']) {
    const r = await fetch(new URL('py/' + n + new URL(import.meta.url).search, import.meta.url));
    if (!r.ok) throw new Error(`${n}: ${r.status}`);
    py.FS.writeFile('/home/pyodide/gs/' + n, await r.text());
  }
  py.runPython(`
import sys, json
sys.path.insert(0, '/home/pyodide/gs')
import numpy as np, fitpool
import scipy.optimize
def fit(text): return json.dumps([fitpool._fit((np.array(y), s)) for y, s in json.loads(text)], default=float)
`);
  return py.globals.get('fit');
})();
ready.then(() => self.postMessage({ready: true}), e => self.postMessage({failed: String(e.message || e)}));

self.onmessage = async ev => {
  try { const fit = await ready; self.postMessage({id: ev.data.id, results: JSON.parse(fit(JSON.stringify(ev.data.jobs)))}); }
  catch (e) { self.postMessage({id: ev.data.id, error: String(e.message || e).trim().split('\n').pop()}); }
};
