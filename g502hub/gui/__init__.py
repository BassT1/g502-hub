"""The G HUB-style desktop app."""

import linecache


class _LastFew(dict):
    """The source files Python read last. One that's needed again is read again."""

    KEEP = 5

    def __setitem__(self, name, entry):
        super().__setitem__(name, entry)
        for old in list(self)[:-self.KEEP]:
            self.pop(old, None)

    def __missing__(self, name):  # an older linecache looks if a file is there, then takes it: another
        return 0, None, [], name  # thread may have pushed it out in between. A file without lines, then


# PySide6 reads the source of every module imported after it, to see whether that module uses PySide6, and
# Python's linecache keeps each one so that a traceback can quote it: some 150 files and 7 MB, for good. So it
# keeps the last few only; a traceback reads the files it quotes from the disk, as it does without PySide6.
# (linecache.clearcache() once the app has started gives back under half of that: the rest is in pieces by then.)
# `cache` isn't documented, but linecache drops files from it by itself, so its users cope with one that's gone.
# If a later Python keeps them in something else, that stays as it is, and only the memory isn't saved.
if type(getattr(linecache, "cache", None)) is dict:
    linecache.cache = _LastFew()
