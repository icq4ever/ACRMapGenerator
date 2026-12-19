"""[rock_slopes] in the stage file: which of the steep slopes beside the road are rock (process/rock_slopes.py finds
them) and what the build makes of them. The table's keys, the Terrain step's edits of them (2 · Terrain, Rocky slopes),
kept in its draft until Save, and the rock's materials in the Stage IR.

The app's map shows the rock whatever `enabled` says; the build (export/stage_ir.py) uses it only when that is on, so
the other keys make no step out of date before (build_params)."""

from __future__ import annotations

import json
import tomllib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# How the rock looks: look -> the terrain mesh's materials, mixed in patches. Each material has a Stage IR code of its own,
# which the builder draws with one of the game's textures (ground_look_<code> in its config/visuals.toml). The textures of
# one look have the same mean colour (acr-ref tex-mean), so their patches do not show as blotches.
LOOKS: dict[str, tuple[str, ...]] = {
    "warm": ("ground_rock", "ground_rock_cliff", "ground_rock_surface"),  # grey-tan (Monte Carlo)
    "lichen": ("ground_rock_lichen",),  # darker, grey-brown
}
LOOK_TEXTS = {"warm": "Warm grey rock (three mixed)", "lichen": "Grey-brown rock with lichen"}
# material -> (IR code, ACR physical material), as core/surfaces.py OTHER_MESH_MATERIALS, which has ground_rock
MATERIALS = {
    "ground_rock_cliff": ("GroundRockCliff", "PM_SurfaceRock"),
    "ground_rock_surface": ("GroundRockSurface", "PM_SurfaceRock"),
    "ground_rock_lichen": ("GroundRockLichen", "PM_SurfaceRock"),
}


class RockSlopesConfig(BaseModel):
    """[rock_slopes]: how steep and how high a slope is to be rock, and what the build makes of it."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False  # the build uses it (the map shows it anyway)

    min_slope_deg: float = Field(50.0, ge=35, le=80)  # ground at least this steep can be rock
    min_height_m: float = Field(1.5, ge=0.5, le=10)  # none on a face lower than this
    half_height_m: float = Field(4.0, ge=1, le=40)  # half of the faces this high are rock, more of the higher ones
    seed: int = Field(1, ge=0, le=999_999)  # which of them
    look: Literal["warm", "lichen"] = "warm"  # LOOKS
    relief: Literal["none", "low", "normal", "high"] = "normal"  # how broken up the rock near the road is
    foot_rocks: Literal["none", "few", "normal", "many"] = "normal"  # loose rocks at the foot of the rock
    big_rocks: Literal["none", "few", "normal", "many"] = "normal"  # big rocks standing out of it and under it

    @model_validator(mode="after")
    def _heights(self) -> RockSlopesConfig:
        if self.half_height_m <= self.min_height_m:
            raise ValueError(
                f"half_height_m ({self.half_height_m:g}) must be higher than min_height_m ({self.min_height_m:g})"
            )
        return self


DEFAULTS = RockSlopesConfig().model_dump()
WHERE = {"min_slope_deg", "min_height_m", "half_height_m", "seed"}  # the keys that say which slopes are rock
FOOT_ROCKS: tuple[str, ...] = RockSlopesConfig.model_fields["foot_rocks"].annotation.__args__
BIG_ROCKS: tuple[str, ...] = RockSlopesConfig.model_fields["big_rocks"].annotation.__args__
RELIEF: tuple[str, ...] = RockSlopesConfig.model_fields["relief"].annotation.__args__


def build_params(cfg: RockSlopesConfig | None) -> dict | None:
    """What a step that uses the rock is built from: every key, or None while the build does not use it."""
    return cfg.model_dump() if cfg is not None and cfg.enabled else None


def read(text: str) -> dict:
    """A stage file's [rock_slopes], every key filled with its default."""
    from .stage import StageError

    try:
        return RockSlopesConfig(**(tomllib.loads(text).get("rock_slopes") or {})).model_dump()
    except ValueError as e:
        raise StageError(f"[rock_slopes]: {e}") from None


def set_text(text: str, change: dict) -> str:
    """Stage-file text with some [rock_slopes] keys set (None: back to its default), checked. Only the keys that are
    not their default are written; none, and the table goes."""
    from ..process.route_import import replace_blocks
    from .stage import StageError

    bad = set(change) - set(DEFAULTS)
    if bad:
        raise StageError(f"[rock_slopes]: {', '.join(sorted(bad))} not one of {', '.join(DEFAULTS)}")
    new = read(text) | {k: DEFAULTS[k] if v is None else v for k, v in change.items()}
    try:
        new = RockSlopesConfig(**new).model_dump()
    except ValueError as e:
        raise StageError(f"[rock_slopes]: {e}") from None
    keys = {k: v for k, v in new.items() if v != DEFAULTS[k]}
    if not keys and "rock_slopes" not in tomllib.loads(text):
        return text
    head = "[rock_slopes]  # which steep slopes are rock: 2 · Terrain's Rocky slopes (docs/stage-format.md)\n"
    # JSON's numbers, true / false and quoted words are TOML's too
    block = head + "".join(f"{k} = {json.dumps(v)}\n" for k, v in keys.items()) + "\n" if keys else ""
    return replace_blocks(text, {"rock_slopes": block})


def _bounds(key: str) -> list[float]:
    """[least, most] a key takes (its Field's ge/le)."""
    meta = RockSlopesConfig.model_fields[key].metadata
    return [next(m.ge for m in meta if hasattr(m, "ge")), next(m.le for m in meta if hasattr(m, "le"))]


def settings(stage_id: str) -> dict:
    """The Terrain step's Rocky slopes: the stage's [rock_slopes] (`config`, every key), the `defaults`, the `ranges` of
    the numbers ({key: [least, most]}), the `choices` ({key: {choice: text}}); `file`: it has a stage file (without
    one nothing can be set yet)."""
    from .stage import stage_exists, terrain_text

    has = stage_exists(stage_id)
    return {
        "config": read(terrain_text(stage_id)) if has else dict(DEFAULTS),
        "defaults": dict(DEFAULTS),
        "ranges": {k: _bounds(k) for k, v in DEFAULTS.items() if type(v) in (int, float)},
        "choices": {
            "look": dict(LOOK_TEXTS),
            "relief": {k: k.capitalize() for k in RELIEF},
            "foot_rocks": {k: k.capitalize() for k in FOOT_ROCKS},
            "big_rocks": {k: k.capitalize() for k in BIG_ROCKS},
        },
        "file": has,
    }


def set_settings(stage_id: str, change: dict) -> dict:
    """Set some of a stage's [rock_slopes] keys into its Terrain draft (the stage file on Save, like the step's other
    choices); its settings() after. A stage without a stage file is refused: Fetch writes it first."""
    from .stage import StageError, edit_terrain, stage_exists

    if not stage_exists(stage_id):
        raise StageError("no stage file yet: fetch the stage first (1 · Route), then choose its rocky slopes")
    edit_terrain(stage_id, lambda text: set_text(text, change))
    return settings(stage_id)
