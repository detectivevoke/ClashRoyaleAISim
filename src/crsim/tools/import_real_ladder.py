"""One-shot importer, kept for provenance: it produced tests/data/replays/real_ladder*.

Copies crforge's examples/16.635.8 real_ladder recording (zstd) into the gzip
replay plus scenario/reference JSON that the replay tests read. Nothing imports
or runs it; run it from the repository root only to regenerate those files.
"""
import gzip
import os
import zstandard

src = "cr_reference/crforge/examples/16.635.8/battles/real_ladder"
dst = "src/crsim/tests/data/replays"
os.makedirs(dst, exist_ok=True)
with gzip.open(os.path.join(dst, "real_ladder.jsonl.gz"), "wb", compresslevel=9) as out:
    with zstandard.open(os.path.join(src, "observations.jsonl.zst"), "rb") as stream:
        out.write(stream.read())
for name in ("scenario", "reference"):
    with open(os.path.join(src, name + ".json"), "rb") as inp:
        with open(os.path.join(dst, "real_ladder_" + name + ".json"), "wb") as out:
            out.write(inp.read())
print("wrote real_ladder replay")
for name in os.listdir(dst):
    print(name, os.path.getsize(os.path.join(dst, name)))
