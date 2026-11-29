"""PyInstaller entry point for VU3INI MorseMate."""
import sys

from morsemate.app import main

if __name__ == "__main__":
    sys.exit(main())
