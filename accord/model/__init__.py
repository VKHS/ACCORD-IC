"""Model definition of ACCORD-IC: the Stable Base Engine (SBE) and the relation path.

``spec`` is plain Python and always importable. The torch / Brevitas modules (``sbe``, ``relation``,
``network``) import their frameworks lazily and are the part of the repository that has not been
executed in the environment it was written in (see docs/VERIFICATION.md).
"""
