"""Override hooks-contrib's ``hook-workflow.py`` for this project's ``workflow``.

``pyinstaller-hooks-contrib`` ships a hook for an unrelated third-party
``workflow`` distribution that calls ``copy_metadata('workflow')`` and fails
because this repository's root ``workflow.py`` is a local module with no
distribution metadata. The spec puts this directory first in ``hookspath`` so
this no-op hook wins.
"""
