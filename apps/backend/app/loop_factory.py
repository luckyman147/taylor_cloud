"""uvicorn `--loop` factory that honors the process event-loop policy.

uvicorn's built-in Windows factory (``uvicorn/loops/asyncio.py``) hardcodes
``ProactorEventLoop`` for in-process runs, but psycopg3's async driver needs
``add_reader()`` — only ``SelectorEventLoop`` provides that. ``app/main.py``
sets ``WindowsSelectorEventLoopPolicy`` at import, yet uvicorn resolves its
loop factory *before* importing the app, so a bare CLI run needs this module
explicitly:

    uv run uvicorn app.main:app --loop app.loop_factory:selector_loop_factory

(Or simply run ``uv run app`` — the console script passes ``loop="none"``
itself — or add ``--reload``, where uvicorn's reloader child already picks
the Selector loop.)
"""

from __future__ import annotations

import asyncio


def selector_loop_factory(use_subprocess: bool = False):
    """Return the loop class the current asyncio policy would create."""
    loop = asyncio.new_event_loop()
    try:
        return type(loop)
    finally:
        loop.close()
