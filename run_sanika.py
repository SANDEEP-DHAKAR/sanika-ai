"""Start file for the packaged .exe. During development use: python -m app.main"""

import multiprocessing
import sys

from app.main import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
