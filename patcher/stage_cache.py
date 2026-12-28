"""Content-keyed cache for FOIT walks and frame catalogs while staging.

Every size-changing edit re-walks and re-catalogs the whole FOIT, before and
after, to verify itself; the next edit then walks the same bytes again. Both
results depend only on the bytes, the art size and the reader, so they are
cached by a SHA-1 of the bytes. Each hit returns a fresh copy (unpickled from
a snapshot taken when the result was computed), so a caller that mutates its
result cannot affect another. Output is unchanged: the same functions run on
the same bytes, only fewer times.
"""

import hashlib
import pickle
from collections import OrderedDict

import foit_structure
import frame_scripts

LIMIT = 8
_cache = OrderedDict()
_original = {}


def _cached(name, function):
    def wrapper(reader, foit, art_size):
        key = (name, id(reader), art_size, len(foit), hashlib.sha1(foit).digest())
        if key in _cache:
            _cache.move_to_end(key)
            return pickle.loads(_cache[key])
        result = function(reader, foit, art_size)
        _cache[key] = pickle.dumps(result, pickle.HIGHEST_PROTOCOL)
        while len(_cache) > LIMIT:
            _cache.popitem(last=False)
        return result
    wrapper.__wrapped__ = function
    return wrapper


def enable():
    """Route foit_structure.walk and frame_scripts.catalog through the cache (idempotent)."""
    if _original:
        return
    _original["walk"] = foit_structure.walk
    _original["catalog"] = frame_scripts.catalog
    foit_structure.walk = _cached("walk", foit_structure.walk)
    frame_scripts.catalog = _cached("catalog", frame_scripts.catalog)


def disable():
    if not _original:
        return
    foit_structure.walk = _original.pop("walk")
    frame_scripts.catalog = _original.pop("catalog")
    _cache.clear()
