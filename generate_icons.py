# ============================================================
# generate_icons.py
# Run this ONCE to create the app icons needed for PWA
# pip install Pillow
# python generate_icons.py
# ============================================================

from PIL import Image, ImageDraw
import os

os.makedirs("static/icons", exist_ok=True)

def make_icon(size):
    img = Image.new("RGBA", (size, size), (28, 10, 0, 255))  # #1C0A00
    draw = ImageDraw.Draw(img)

    # Gold circle background
    margin = size // 8
    draw.ellipse(
        [margin, margin, size - margin, size - margin],
        fill=(212, 160, 23, 40),
        outline=(212, 160, 23, 200),
        width=max(1, size // 60)
    )

    # Play triangle
    cx, cy = size // 2, size // 2
    t = size // 3
    draw.polygon(
        [(cx - t // 2, cy - t // 2),
         (cx - t // 2, cy + t // 2),
         (cx + t // 2, cy)],
        fill=(212, 160, 23, 255)
    )

    return img

for sz in [192, 512]:
    icon = make_icon(sz)
    icon.save(f"static/icons/icon-{sz}.png")
    print(f"Created static/icons/icon-{sz}.png")

print("Icons generated successfully!")
