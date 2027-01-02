"""Data sources, one subpackage per data kind. Importing this package registers all providers.

To add a provider: create sources/<kind>/<id>.py with a class exposing `info`, `covers()` and
`fetch()` (see core.registry.Provider), call `register(...)` at module level, and import the
module in sources/<kind>/__init__.py. Automatic selection tries providers with an envelope (national) before
worldwide ones, each group in import order (core/registry.providers).
"""

from . import canopy, groundcover, imagery, landcover, landuse, pointcloud, roads, terrain, treeheight  # noqa: F401
