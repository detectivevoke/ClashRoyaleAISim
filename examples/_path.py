"""Put the repository's ``src`` on ``sys.path`` so ``import crsim`` works from anywhere.

Every example does ``import _path`` first; nothing needs installing.
"""

import os
import sys

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
