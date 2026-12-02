"""Build realistic degraded test photos from real photographs bundled with scikit-image."""
import sys, numpy as np, cv2
from PIL import Image
from skimage import data
out = sys.argv[1]
rng = np.random.default_rng(1)
def up(im, long=3000):
    h,w = im.shape[:2]; s = long/max(h,w)
    return cv2.resize(im,(int(w*s),int(h*s)),interpolation=cv2.INTER_LANCZOS4)
def save(im, name, **kw):
    im = np.clip(im, 0, 255)
    Image.fromarray(np.clip(im,0,255).astype(np.uint8)).save(f"{out}/{name}", quality=93, **kw)
ast = data.astronaut().astype(np.float32); cof = data.coffee().astype(np.float32)
cat = data.chelsea().astype(np.float32); rkt = data.rocket().astype(np.float32)
# 1 portrait: underexposed (-1.3EV) with warm tungsten cast
lin = (ast/255)**2.2 * 0.4 * np.array([1.25,1.0,0.7]); save(up((lin**(1/2.2))*255), "portrait_dark_tungsten.jpg")
# 2 coffee: overexposed + cool cast
lin = np.clip((cof/255)**2.2 * 2.2 * np.array([0.8,1.0,1.3]),0,1); save(up((lin**(1/2.2))*255), "product_bright_cool.jpg")
# 3 cat: noisy high-ISO, flat
im = up(cat*0.6+50); im = im + rng.normal(0,14,im.shape); save(im, "pet_noisy_flat.jpg")
# 4 rocket: green cast, low contrast
im = up(rkt*0.7+40)*np.array([0.9,1.08,0.92]); save(im, "landscape_flat_green.jpg")
# 5 blurry version of portrait
im = cv2.GaussianBlur(up(ast),(0,0),9); save(im, "portrait_blurry.jpg")
# 6 near-duplicate of #1 (slightly shifted/cropped)
lin = (ast/255)**2.2 * 0.42 * np.array([1.25,1.0,0.7]); im = up((lin**(1/2.2))*255)[20:,15:]; save(im, "portrait_dark_tungsten_2.jpg")
# 7 PNG with alpha + 8 16-bit TIFF
a = np.full(ast.shape[:2],255,np.uint8); a[:60,:60]=0
Image.fromarray(np.dstack([(ast*0.7).astype(np.uint8),a])).save(f"{out}/graphic_alpha.png")
t16 = cv2.cvtColor((np.clip(up(cof*0.65),0,255)/255*65535).astype(np.uint16), cv2.COLOR_RGB2BGR); cv2.imwrite(f"{out}/studio_16bit.tif", t16)
# 9 large 24MP wedding-like frame from coffee (bright scene)
im = cv2.resize(cof,(6000,4000),interpolation=cv2.INTER_CUBIC)*0.8+20; save(im, "large_24mp.jpg")
print("ok")
