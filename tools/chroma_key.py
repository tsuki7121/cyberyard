import sys
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

# usage: chroma_key.py <green-screen src> <out.webp>
# soft chroma key on green dominance + despill + speck cleanup,
# then bbox-crop and resize to height 1000, same as finalize_figure.py
src, out = sys.argv[1], sys.argv[2]
img = Image.open(src).convert('RGB')
a = np.asarray(img).astype(np.float32)
r, g, b = a[..., 0], a[..., 1], a[..., 2]

# greenness: how much green exceeds the stronger of red/blue
excess = g - np.maximum(r, b)
# excess <= 10 -> fully opaque, >= 55 -> fully transparent, linear between
alpha_f = np.clip((55.0 - excess) / 45.0, 0.0, 1.0)
alpha = (alpha_f * 255).astype(np.uint8)

# despill: pull green back toward max(r,b) in proportion to transparency,
# so semi-transparent edge pixels lose their green fringe
spill = np.maximum(0.0, g - np.maximum(r, b))
g = g - spill * (1.0 - alpha_f)
a[..., 1] = g

# drop specks: keep alpha components at least 0.5% the size of the largest
lab, n = ndimage.label(alpha > 8)
if n > 1:
    sizes = ndimage.sum(alpha > 8, lab, range(1, n + 1))
    keep = [i + 1 for i, s in enumerate(sizes) if s >= 0.005 * sizes.max()]
    alpha = np.where(np.isin(lab, keep), alpha, 0).astype(np.uint8)

rgba = np.dstack([a.astype(np.uint8), alpha])
res = Image.fromarray(rgba, 'RGBA').filter(ImageFilter.GaussianBlur(0.5))

# bbox crop on alpha, resize to height 1000
alpha_np = np.asarray(res)[..., 3]
ys, xs = np.where(alpha_np > 8)
box = (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)
res = res.crop(box)
scale = 1000 / res.size[1]
res = res.resize((round(res.size[0] * scale), 1000), Image.LANCZOS)
res.save(out, 'WEBP', quality=90, method=6)
print('saved', out, res.size)

# check preview on dark background (stage maps are dark at night)
prev = Image.new('RGBA', res.size, (24, 28, 48, 255))
prev.alpha_composite(res)
prev.convert('RGB').save(out.replace('.webp', '-check.jpg'), quality=88)
