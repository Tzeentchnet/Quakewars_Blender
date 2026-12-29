"""Import Enemy Territory: QUAKE Wars assets into Blender.

``formats`` holds the parsers and never imports Blender; ``blender`` turns their
results into datablocks. Keeping ``bpy`` out of this module lets the parsers be
used and tested with a plain Python interpreter.
"""


def register() -> None:
    from .blender import registration

    registration.register()


def unregister() -> None:
    from .blender import registration

    registration.unregister()
