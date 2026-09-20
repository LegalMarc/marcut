"""Probe registry: one owner per metadata surface, for inspect and scrub alike.

See ``docs/design/metadata_inventory_v2.md`` and ``docs/adr/0001-metadata-probe-registry.md``.
Import ``base`` for the vocabulary and ``registry`` for ``REGISTRY``; the
per-surface modules (``docprops``, ``settings_part``, ``story``, ``container``,
``styles``, ``media``) are assembled by the registry and are not usually
imported directly.
"""
