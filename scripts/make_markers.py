"""Write src/acr_map_generator/core/markers/*.png: the icons of an exported KMZ (core/kml_edit.location_kml), as rally
stage maps have them: a flag for the start (on green), a chequered flag for the finish and STOP (on red), and the splits'
numbers (on white), each in a disc with a black ring. Drawn as SVG here and turned into PNG: Google My Maps and Google Earth take no SVG icons.

    python scripts/make_markers.py      # needs rsvg-convert (librsvg)
"""

import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "acr_map_generator" / "core" / "markers"
SIZE = 64  # px, drawn at about half of it
INK = "#111"
WHITE = "#fff"
GREEN = "#2e7d32"  # the colours of the route's first and last points in the app (style.css .way)
RED = "#c62828"

BADGE = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<circle cx="32" cy="32" r="30.5" fill="#fff"/>
<circle cx="32" cy="32" r="26.5" fill="{{fill}}" stroke="{INK}" stroke-width="5.5"/>
{{drawing}}
</svg>"""


def flag(cloth: str) -> str:
    pole = f'<path d="M19 17V48" stroke="{WHITE}" stroke-width="3.2" stroke-linecap="round"/>'
    return f'<g transform="rotate(14 32 32)">{pole}{cloth}</g>'


def text(words: str, size: float, y: float, ink: str, narrow: float = 1) -> str:
    return (
        f'<text transform="translate(32 {y}) scale({narrow} 1)" text-anchor="middle" font-family="sans-serif"'
        f' font-weight="700" font-size="{size}" fill="{ink}">{words}</text>'
    )


def chequers() -> str:
    w, h = 27 / 4, 19 / 3
    cells = [(19 + k * w, 17 + r * h) for r in range(3) for k in range(4) if (r + k) % 2 == 0]
    edge = f'<rect x="19.8" y="17.8" width="25.4" height="17.4" fill="{WHITE}" stroke="{WHITE}" stroke-width="1.6"/>'
    return edge + "".join(
        f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{INK}"/>' for x, y in cells
    )


def main() -> None:
    icons = {
        "start": (GREEN, flag(f'<rect x="19" y="17" width="27" height="19" fill="{WHITE}"/>')),
        "finish": (RED, flag(chequers())),
        "stop": (RED, text("STOP", 18, 38.5, WHITE, 0.86)),
    }
    icons |= {f"split{n}": (WHITE, text(str(n), 30, 43, INK)) for n in range(1, 10)}
    OUT.mkdir(exist_ok=True)
    for name, (fill, drawing) in icons.items():
        cmd = ["rsvg-convert", "-w", str(SIZE), "-h", str(SIZE), "-o", str(OUT / f"{name}.png")]
        subprocess.run(cmd, input=BADGE.format(fill=fill, drawing=drawing).encode(), check=True)


if __name__ == "__main__":
    main()
