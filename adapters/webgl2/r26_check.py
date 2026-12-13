"""Reuse R25 ordering and retention with the R26 art pair and extra early sweep."""

from .r25_check import run
from .r26 import Turn
from adapters.loco.r26_art import bind

if __name__ == "__main__":
    run(turn=Turn, bind=bind)
