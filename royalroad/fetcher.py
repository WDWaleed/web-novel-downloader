"""Royal Road HTTP fetching (scaffold).

M4 will add ``fetch_fiction_page`` and ``fetch_chapter_page`` wrappers around
the shared requests retry policy in ``fetcher.py``. Keeping this module separate
lets Royal Road headers, timeouts, and challenge-page handling evolve without
changing the Novelight/Fenrir Realm fetch paths.
"""
