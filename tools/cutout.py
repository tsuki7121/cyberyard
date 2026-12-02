import sys
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

src, box, out = sys.argv[1], [int(x) for x in sys.argv[2].split(',')], sys.argv[3]
img = Image.open(src).convert('RGB').crop(box)
a = np.asarray(img).astype(int)
near_white = (a[...,0]>232)&(a[...,1]>232)&(a[...,2]>232)
lab, n = ndimage.label(near_white)
border = set(np.unique(np.concatenate([lab[0,:],lab[-1,:],lab[:,0],lab[:,-1]]))) - {0}
bg = np.isin(lab, list(border))
alpha = np.where(bg, 0, 255).astype(np.uint8)
# drop stray opaque specks not connected to the main figure
lab2, n2 = ndimage.label(alpha>0)
if n2 > 1:
    sizes = ndimage.sum(alpha>0, lab2, range(1, n2+1))
    keep = 1 + int(np.argmax(sizes))
    alpha = np.where(lab2==keep, alpha, 0).astype(np.uint8)
rgba = np.dstack([np.asarray(img), alpha])
res = Image.fromarray(rgba, 'RGBA')
res = res.filter(ImageFilter.GaussianBlur(0.6))
res.save(out)
# preview on teal
prev = Image.new('RGBA', res.size, (32,120,120,255))
prev.alpha_composite(res)
prev.convert('RGB').save(out.replace('.png','-preview.jpg'), quality=88)
print('saved', out, res.size)
