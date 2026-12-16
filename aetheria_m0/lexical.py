"""Optional in-process segmentation. No downloads, user dictionary or text cache."""
import ctypes as c
from functools import lru_cache
import sys


class _Range(c.Structure):
    _fields_ = [('location', c.c_ulong), ('length', c.c_ulong)]


@lru_cache(maxsize=1)
def _runtime():
    # Use the system framework already shipped on Mac. Keep only method
    # pointers, never an autoreleased object or a tagger holding conversation.
    nl = c.CDLL('/System/Library/Frameworks/NaturalLanguage.framework/NaturalLanguage')
    objc = c.CDLL('/usr/lib/libobjc.A.dylib')
    ptr, index = c.c_void_p, c.c_ulong
    for fn in (objc.sel_registerName, objc.objc_getClass):
        fn.restype = ptr
        fn.argtypes = [c.c_char_p]

    def method(name, result=ptr, *args):
        selector = objc.sel_registerName(name)
        call = c.CFUNCTYPE(result, ptr, ptr, *args)(('objc_msgSend', objc))
        return lambda target, *values: call(target, selector, *values)

    scheme = ptr.in_dll(nl, 'NLTagSchemeLexicalClass')
    new, alloc = method(b'new'), method(b'alloc')
    release, drain = method(b'release', None), method(b'drain', None)
    array = method(b'arrayWithObject:', ptr, ptr)
    string = method(b'stringWithUTF8String:', ptr, c.c_char_p)
    init = method(b'initWithTagSchemes:', ptr, ptr)
    assign = method(b'setString:', None, ptr)
    lookup = method(b'tagAtIndex:unit:scheme:tokenRange:', ptr, index, index, ptr, c.POINTER(_Range))
    value = method(b'UTF8String', c.c_char_p)
    cls = objc.objc_getClass

    def analyze(text):
        pool = new(cls(b'NSAutoreleasePool'))
        tagger = None
        try:
            tagger = init(alloc(cls(b'NLTagger')), array(cls(b'NSArray'), scheme))
            assign(tagger, string(cls(b'NSString'), text.encode()))
            result = []
            i = 0
            # Callers restrict input to BMP letters, so NSRange offsets
            # and Python offsets coincide. Reject incomplete tokenizations.
            while i < len(text):
                span = _Range()
                label = lookup(tagger, i, 0, scheme, c.byref(span))
                if not label or span.location != i or not 0 < span.length <= len(text) - i:
                    return ()
                result.append((text[i:i+span.length], value(label)))
                i += span.length
            return tuple(result)
        finally:
            release(tagger)
            drain(pool)

    return analyze


def words(text):
    if sys.platform == 'darwin' and len(text) <= 120 and text.isalpha() and max(map(ord, text)) <= 65535:
        try:
            return _runtime()(text)
        except (AttributeError, OSError, ValueError):
            pass
    return ()
