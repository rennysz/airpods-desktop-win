# 生成应用图标 app.ico（多尺寸）
from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# 圆角方块底：Win11 蓝渐变
grad = Image.new("RGBA", (S, S))
gd = ImageDraw.Draw(grad)
top = (76, 194, 255)
bot = (0, 90, 170)
for y in range(S):
    t = y / (S - 1)
    gd.line([(0, y), (S, y)], fill=(
        int(top[0] + (bot[0] - top[0]) * t),
        int(top[1] + (bot[1] - top[1]) * t),
        int(top[2] + (bot[2] - top[2]) * t), 255))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
img.paste(grad, (0, 0), mask)

W = (255, 255, 255, 255)
# 两只耳机：上方椭圆耳塞 + 竖柄
for cx in (S * 0.365, S * 0.635):
    r = S * 0.105
    cy = S * 0.355
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=W)
    d.rounded_rectangle([cx - S * 0.042, cy + S * 0.05, cx + S * 0.042, cy + S * 0.36],
                        radius=S * 0.042, fill=W)

# 底部电池胶囊（充电盒电量示意）
bx0, by0, bx1, by1 = S * 0.22, S * 0.745, S * 0.78, S * 0.845
d.rounded_rectangle([bx0, by0, bx1, by1], radius=(by1 - by0) / 2,
                    outline=(255, 255, 255, 230), width=int(S * 0.022))
d.rounded_rectangle([bx1 + S * 0.012, (by0 + by1) / 2 - S * 0.018,
                     bx1 + S * 0.032, (by0 + by1) / 2 + S * 0.018],
                    radius=S * 0.01, fill=(255, 255, 255, 230))
d.rounded_rectangle([bx0 + S * 0.035, by0 + S * 0.018, bx0 + (bx1 - bx0) * 0.62, by1 - S * 0.018],
                    radius=(by1 - by0) / 2 - S * 0.018, fill=(255, 255, 255, 255))

img.save("app.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
img.resize((256, 256), Image.LANCZOS).save("app_icon_256.png")
print("icon ok")