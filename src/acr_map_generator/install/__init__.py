"""Install (the app's step 7): build the ACR mod from the stages' Stage IRs with the bundled builder (builder/, ACR
Extra Stages) and install it into the game, next to the other stage mods. The builder's own scripts do the work, run
with PowerShell 7, as README.md "Building into ACR" does by hand:

1. scripts/gen-ir-spec.ps1: the stage's spec from its Stage IR's stage.json, with the location row from the
   project's name (the template: by the stage's surface; the sky: the sun of the stage's own place, from its start;
   the weather: the game region of the project's [location] weather, else of its climate, weather.py).
   It is written to <work>/acr/install/pending/<id>.json first.
2. mods/additive/build.ps1 -SkipRegistry: the stage's container (<work>/acr/additive/dist/zz_acrmg_s_<id>_P.*) from
   that spec, which then goes to <work>/acr/specs-ir/<id>.json. So a spec in specs-ir is always the one its container
   was built from: a build that fails or is stopped leaves the stage's spec there as it was (or none).
3. scripts/install-ir-stages.ps1: one registry (the menu tables) for every spec in specs-ir with its container,
   stacked on the other stage mods, verified, then linked into the game's ~mods with the containers. The game must be
   closed.

Uninstall takes the stage's spec and container away and installs the rest again (none left: -Uninstall).

The builder's work folder (Settings, else ACRXS_WORK) is the user's to choose, with no default: it must be on the game's
drive (the builder hard-links the game's files) and outside the app's own folder, which is read only. It holds
retoc and acr-mappings (work/bin/bin), the usmap of the game's build (work/mappings) and the host level extracted from
the game (work/acr/legacy-vanilla); `requirements` checks them, and the app can make the last two (`fix_job`).

The package, by what it does:
- folders: where things are (the game, the work folder and the specs, containers and state in it, ~mods);
- stage_spec: a stage's spec (its ACR id, menu row, sky, weather, road look, gen-ir-spec.ps1's arguments);
- needs: what the builder needs (Install's checklist);
- status: what is installed, and whether it is out of date (by the Stage IR's content) or its Stage IR is gone;
- jobs: the install, uninstall, check and fix jobs that run the builder.

Each module calls the others through their module (folders.work_dir()), so a test replaces a function in the module
that has it (monkeypatch.setattr(install.folders, "work_dir", ...)).
"""

from .folders import (
    BUILDER,
    CONTENT_ROOT,
    PREFIX,
    WORK_NOT_CHOSEN,
    container,
    content_dir,
    credits_file,
    dist_dir,
    game_dir,
    in_app_folder,
    mods_dir,
    pending_dir,
    require_work,
    same_drive,
    specs_dir,
    state_path,
    work_dir,
    work_problem,
)
from .jobs import (
    InstallJob,
    _decode,
    check_job,
    clash,
    environment,
    fix_job,
    install_job,
    keep_spec,
    lost_ir,
    pwsh,
    pwsh_call,
    uninstall_job,
    write_credits,
)
from .needs import GAME_EXES, LEGACY_MARK, dotnet_sdk, game_running, ready, requirements, usmap
from .stage_spec import (
    AUTO_STYLE,
    SKY_DAY,
    acr_id,
    ir_folder,
    ir_head,
    looks_used,
    menu_name,
    road_look,
    road_style,
    road_styles,
    set_road_look,
    sky_date,
    sky_time_zone,
    spec_args,
    spec_options,
    stage_sky,
    start_geo,
    start_min_width,
)
from .status import (
    BUILDER_SOURCES,
    builder_content,
    installed_with,
    ir_changed,
    ir_content,
    ir_record,
    lost_stages,
    menu_location,
    read_state,
    stage_states,
)

__all__ = [
    "AUTO_STYLE",
    "BUILDER",
    "BUILDER_SOURCES",
    "CONTENT_ROOT",
    "GAME_EXES",
    "LEGACY_MARK",
    "PREFIX",
    "SKY_DAY",
    "WORK_NOT_CHOSEN",
    "InstallJob",
    "_decode",
    "acr_id",
    "builder_content",
    "check_job",
    "clash",
    "container",
    "content_dir",
    "credits_file",
    "dist_dir",
    "dotnet_sdk",
    "environment",
    "fix_job",
    "game_dir",
    "game_running",
    "in_app_folder",
    "install_job",
    "installed_with",
    "ir_changed",
    "ir_content",
    "ir_folder",
    "ir_head",
    "ir_record",
    "keep_spec",
    "looks_used",
    "lost_ir",
    "lost_stages",
    "menu_location",
    "menu_name",
    "mods_dir",
    "pending_dir",
    "pwsh",
    "pwsh_call",
    "read_state",
    "ready",
    "require_work",
    "requirements",
    "road_look",
    "road_style",
    "road_styles",
    "same_drive",
    "set_road_look",
    "sky_date",
    "sky_time_zone",
    "spec_args",
    "spec_options",
    "specs_dir",
    "stage_sky",
    "stage_states",
    "start_geo",
    "start_min_width",
    "state_path",
    "uninstall_job",
    "write_credits",
    "usmap",
    "work_dir",
    "work_problem",
]
