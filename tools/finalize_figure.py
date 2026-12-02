import sys
import numpy as np
from PIL import Image

src, out = sys.argv[1], sys.argv[2]
im = Image.open(src).convert('RGBA')
a = np.asarray(im).copy()
alpha = a[..., 3]
h, w = alpha.shape
# baseline band: rows in the bottom 5% that are >70% opaque across the width
frac = (alpha > 8).mean(axis=1)
band = [y for y in range(int(h * 0.95), h) if frac[y] > 0.7]
if band:
    a[min(band):max(band) + 1, :, 3] = 0
    print('baseline rows removed:', min(band), '-', max(band))
alpha = a[..., 3]
ys, xs = np.where(alpha > 8)
box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
im = Image.fromarray(a, 'RGBA').crop(box)
scale = 1000 / im.size[1]
im = im.resize((round(im.size[0] * scale), 1000), Image.LANCZOS)
im.save(out, 'WEBP', quality=90, method=6)
print('saved', out, im.size)
# preview on teal
prev = Image.new('RGBA', im.size, (32, 120, 120, 255))
prev.alpha_composite(im)
prev.convert('RGB').save(out.replace('.webp', '-check.jpg'), quality=88)
