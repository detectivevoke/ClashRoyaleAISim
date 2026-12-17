#!/usr/bin/env python3
"""Build the optional C speedups (src/crsim/_cext/speedups.c) in place.

    python tools/build_cext.py          # build src/crsim/_cext/_speedups.<tag>.pyd / .so
    python tools/build_cext.py --clean  # delete the built module (back to pure Python)

Needs a C compiler Python can drive (MSVC Build Tools on Windows, cc elsewhere) and
setuptools; nothing else. The module embeds the SHA-256 of speedups.c, and
crsim._cext refuses it once speedups.c changes, so rebuild after every edit there.
Without the module (or with CRSIM_PURE_PYTHON=1) the engine runs its pure-Python
loops, with identical answers (src/crsim/tests/test_cext.py and
tools/bench_engine.py --hash-only prove it).
"""

import glob
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PKG = os.path.join(_ROOT, "src", "crsim", "_cext")
_BUILD = os.path.join(_ROOT, "build", "crsim_cext")


def built_modules():
    return (glob.glob(os.path.join(_PKG, "_speedups*.pyd"))
            + glob.glob(os.path.join(_PKG, "_speedups*.so")))


def main(argv):
    if "--clean" in argv:
        for path in built_modules():
            os.remove(path)
            print("removed", path)
        return 0
    sys.path.insert(0, os.path.join(_ROOT, "src"))
    # Never load the old module here: on Windows a loaded .pyd cannot be overwritten.
    os.environ["CRSIM_PURE_PYTHON"] = "1"
    from crsim._cext import source_sha256
    from setuptools import Extension, setup

    os.makedirs(_BUILD, exist_ok=True)
    # The hash goes in through a generated header: a quoted string macro does not
    # survive every compiler's command-line quoting.
    with open(os.path.join(_BUILD, "speedups_hash.h"), "w") as f:
        f.write('#define CRSIM_SOURCE_SHA256 "%s"\n' % source_sha256())
    args = ["/O2"] if sys.platform == "win32" else ["-O2"]
    started = time.time()
    cwd = os.getcwd()
    os.chdir(_PKG)
    try:
        setup(name="crsim_cext_speedups",
              ext_modules=[Extension("_speedups", ["speedups.c"], include_dirs=[_BUILD],
                                     extra_compile_args=args)],
              script_args=["-q", "build", "--build-base", _BUILD, "build_ext", "--inplace",
                           "--build-temp", _BUILD])
    finally:
        os.chdir(cwd)
    print("built %s in %.1f s" % (", ".join(built_modules()), time.time() - started))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
