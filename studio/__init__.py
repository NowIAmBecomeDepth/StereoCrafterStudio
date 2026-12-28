"""StereoCrafter Studio -- the Qt Quick (PySide6 + QML) front end.

Built beside the CustomTkinter Studio (the Prototype), which it never modifies. It imports
its toolkit-neutral code (``depthcrafter/*``, parts of ``core``) and keeps
its own settings under ``config/``. The one file the two share on purpose is
``last_jobs.json``: a job finished here is offered to the next stage in either
Studio, which is what lets the stages be ported one at a time.
"""

__version__ = "2.0.0"
