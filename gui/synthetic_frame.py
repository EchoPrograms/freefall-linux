import sys

from PIL import Image, ImageDraw

im = Image.new("RGB", (960, 600), "#ffffff")
ImageDraw.Draw(im).rectangle((460, 300, 540, 380), fill="red")
assert sys.argv[1:] == ["--image"]
im.save(sys.stdout.buffer, "PNG")
