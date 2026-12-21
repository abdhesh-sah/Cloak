"""PyInstaller entry point.

PyInstaller runs this file as a plain script, so it must use an absolute import
(the package's own modules use relative imports and cannot be the entry script).
"""

import sys

from cloak.gui import main

if __name__ == "__main__":
    sys.exit(main())
