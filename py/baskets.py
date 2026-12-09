"""Branches of a ROOT TTree read with numpy, without ROOT (used where ROOT cannot run: in the browser).

A branch is described by where its baskets lie in the file: dict(seek, nbytes, first, dtype, counted) with the file
position and the length of every basket (TBranch::fBasketSeek, fBasketBytes), the first entry of every basket and,
as last element, the number of entries (fBasketEntry), the numpy type of the leaf (big endian, as stored) and
whether the leaf is an array counted by another leaf ("trace1[nSamples]/s"); for an array stored as an object, 'skip'
is the number of bytes before its elements (TArrayS, the Samples of CoMPASS: four bytes with the length). That
description is read from the file by other code (JSROOT in the browser); this module reads and decodes the baskets
themselves.

Handled: branches with one leaf of a simple number type, single or as a counted array, and branches of TArrayS, in
files written without compression or with zlib, LZMA, LZ4 or Zstandard. Files are only read."""
import struct
import numpy as np

LEAF_TYPES = {'B': '>i1', 'b': '>u1', 'S': '>i2', 's': '>u2', 'I': '>i4', 'i': '>u4', 'L': '>i8', 'l': '>u8', 'G': '>i8', 'g': '>u8', 'F': '>f4', 'D': '>f8', 'O': '?'}
_KEY = struct.Struct('>ihiIhh')                          # TKey: fNbytes, version, fObjlen, fDatime, fKeylen, fCycle
_TAIL = struct.Struct('>Hiiii')                          # TBasket, at the end of the key: fVersion, fBufferSize, fNevBufSize, fNevBuf, fLast (then one flag byte)


def leaf_dtype(title):
    """numpy type and 'counted' of a leaf from the title of its branch ('time/F', 'trace1[nSamples]/s')."""
    name, _, code = title.partition('/'); code = code or 'F'
    if code[0] not in LEAF_TYPES: raise ValueError(f'{title}: leaf type {code} is not handled')
    return LEAF_TYPES[code[0]], '[' in name


def inflate(buf, size):
    """Content of a compressed ROOT record: blocks with a header of nine bytes (two letters for the method, one byte,
    compressed and uncompressed length in three bytes each, little endian)."""
    out = []; i = 0; got = 0
    while got < size:
        tag = bytes(buf[i:i + 2]); c = int.from_bytes(buf[i + 3:i + 6], 'little'); u = int.from_bytes(buf[i + 6:i + 9], 'little'); blk = bytes(buf[i + 9:i + 9 + c])
        if tag == b'ZL':
            import zlib; out.append(zlib.decompress(blk))
        elif tag == b'XZ':
            import lzma; out.append(lzma.decompress(blk))
        elif tag == b'ZS':
            import zstandard; out.append(zstandard.ZstdDecompressor().decompress(blk, max_output_size=u))
        elif tag == b'L4':
            import lz4.block; out.append(lz4.block.decompress(blk[8:], uncompressed_size=u))     # eight bytes of checksum first
        else: raise ValueError(f'compression {tag!r} of this ROOT file is not handled')
        if len(out[-1]) != u: raise ValueError('a compressed block of the ROOT file has the wrong length')
        i += 9 + c; got += u
    return b''.join(out)


def basket(f, seek, nbytes):
    """One basket: (bytes of the entries, byte position of every entry or None, number of entries). The positions end
    with the length of the data."""
    f.seek(int(seek)); raw = f.read(int(nbytes))
    if len(raw) != nbytes: raise ValueError('the ROOT file ends inside a basket (file not complete?)')
    nb, _, objlen, _, keylen, _ = _KEY.unpack_from(raw, 0); _, _, _, nev, last = _TAIL.unpack_from(raw, keylen - _TAIL.size - 1)
    if nb != nbytes: raise ValueError('a basket of the ROOT file is not where the tree says it is')
    data = raw[keylen:] if nbytes - keylen == objlen else inflate(memoryview(raw)[keylen:], objlen)
    border = last - keylen
    if border >= objlen: return data[:objlen], None, nev
    off = np.frombuffer(data, '>i4', offset=border)[1:].astype(np.int64) - keylen; off = off[:nev + 1].copy()
    if len(off) < nev + 1: off = np.append(off, border)
    off[-1] = border
    return data[:border], off, nev


def _baskets(br, entries):
    """Numbers of the baskets that hold the given entries (sorted)."""
    return np.searchsorted(np.asarray(br['first'][1:]), entries, 'right')


def column(f, br, limit=0):
    """A branch with one number per entry -> array of the first `limit` entries (0: all)."""
    n = int(br['first'][-1]); n = min(n, int(limit)) if limit else n; parts = []; dt = np.dtype(br['dtype'])
    for k in range(len(br['seek'])):
        if br['first'][k] >= n: break
        data, _, nev = basket(f, br['seek'][k], br['nbytes'][k]); parts.append(np.frombuffer(data, dt, count=nev))
    out = np.concatenate(parts) if parts else np.zeros(0, dt)
    if len(out) < n: raise ValueError('fewer entries in the baskets than the tree states')
    return out[:n].astype(dt.newbyteorder('='))


def rows(f, br, entries, ns):
    """A branch with a counted array per entry -> array (len(entries), ns) of the given entries in the given order,
    cut or zero padded to ns elements."""
    entries = np.asarray(entries, np.int64); dt = np.dtype(br['dtype']); out = np.zeros((len(entries), ns), dt.newbyteorder('=')); order = np.argsort(entries, kind='stable'); ent = entries[order]
    if len(ent) and (ent[0] < 0 or ent[-1] >= br['first'][-1]): raise ValueError('entry outside the tree')
    which = _baskets(br, ent); skip = int(br.get('skip', 0)); item = dt.itemsize
    for k in np.unique(which):
        sel = np.nonzero(which == k)[0]; data, off, nev = basket(f, br['seek'][k], br['nbytes'][k]); local = ent[sel] - int(br['first'][k])
        if off is None: raise ValueError('a counted array without entry positions is not handled')
        if len(local) and local.max() >= nev: raise ValueError('fewer entries in a basket than the tree states')
        size = np.diff(off[:nev + 1]); length = (size[local] - skip)//item
        if (size == size[0]).all() and (length >= ns).all():                  # every entry of the basket has the same length: one block
            block = np.frombuffer(data, np.uint8, count=nev*int(size[0]), offset=int(off[0])).reshape(nev, int(size[0]))[local, skip:skip + ns*item]
            out[order[sel]] = np.ascontiguousarray(block).view(dt)
        else:
            for i, s, m in zip(order[sel], off[local] + skip, np.clip(length, 0, ns)): out[i, :m] = np.frombuffer(data, dt, count=int(m), offset=int(s))
    return out


def first_length(f, br, limit=50):
    """Number of elements of the first non-empty array among the first `limit` entries (0: none)."""
    skip = int(br.get('skip', 0)); item = np.dtype(br['dtype']).itemsize; seen = 0
    for k in range(len(br['seek'])):
        if seen >= limit: break
        _, off, nev = basket(f, br['seek'][k], br['nbytes'][k])
        if off is None: return 0
        n = (np.diff(off[:nev + 1])[:limit - seen] - skip)//item; seen += nev
        if (n > 0).any(): return int(n[n > 0][0])
    return 0
