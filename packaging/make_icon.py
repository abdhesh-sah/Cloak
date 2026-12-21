"""Draw a simple padlock icon -> assets/cloak.ico (a placeholder: replace with real art any time)."""

from pathlib import Path

from PIL import Image, ImageDraw

DARK = (40, 48, 64, 255)
GOLD = (245, 166, 35, 255)


def draw(size: int = 256) -> Image.Image:
    s = size / 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    stroke = max(1, int(22 * s))
    d.arc([68 * s, 28 * s, 188 * s, 148 * s], 180, 360, fill=DARK, width=stroke)          # shackle
    d.line([(79 * s, 88 * s), (79 * s, 132 * s)], fill=DARK, width=stroke)
    d.line([(177 * s, 88 * s), (177 * s, 132 * s)], fill=DARK, width=stroke)
    d.rounded_rectangle([44 * s, 120 * s, 212 * s, 232 * s], radius=int(22 * s), fill=GOLD)  # body
    d.ellipse([112 * s, 150 * s, 144 * s, 182 * s], fill=DARK)                               # keyhole
    d.rectangle([122 * s, 174 * s, 134 * s, 206 * s], fill=DARK)
    return img


def main() -> None:
    out = Path(__file__).resolve().parent.parent / "assets" / "cloak.ico"
    out.parent.mkdir(exist_ok=True)
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    draw(256).save(out, format="ICO", sizes=sizes)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
