"""Rebuild PVLDB figures from the current analysis, separating independent retries."""
import sys
from pvldb_figures import controls

if __name__ == '__main__':
    controls(sys.argv[1])
