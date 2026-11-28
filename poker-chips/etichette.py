#!/usr/bin/env python3
"""Genera il foglio A4 di etichette (adesivi) per le fiche.

Uso:  python3 etichette.py 10            -> etichette/etichette-10.pdf
      python3 etichette.py 10 --copie 40

Stampa al 100% ("dimensioni effettive", NON "adatta alla pagina")
su carta adesiva vinilica lucida. Ritaglio con fustella circolare da 32 mm.
"""
import argparse, math, os
from PIL import Image, ImageDraw, ImageFilter, ImageFont

DPI = 600
MM = DPI / 25.4
ETICH_D = 32.0          # diametro di taglio
BLEED = 0.8             # abbondanza oltre il taglio (mm)
PASSO = 34.0            # passo griglia (mm)
A4 = (210.0, 297.0)
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
FONT_S = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# valore -> (colore chiaro, colore scuro, colore testo)
TAGLI = {
    "5":   ("#dfe8e6", "#7d9a96", "#3d5753"),
    "10":  ("#f6d6cf", "#d2453b", "#7a1a18"),
    "20":  ("#d9e4f2", "#3e64a8", "#1f3567"),
    "50":  ("#fbe0c6", "#e0742c", "#7a3a10"),
    "100": ("#d4efdc", "#2f9a5a", "#145030"),
    "200": ("#fbf2b8", "#d9b72a", "#6b5a10"),
    "500": ("#ecd9f0", "#8e4a9e", "#4a1f55"),
}


def px(mm):
    return int(round(mm * MM))


def disegna_etichetta(valore):
    chiaro, scuro, testo = TAGLI[valore]
    d = px(ETICH_D + 2 * BLEED)
    c = d / 2
    img = Image.new("RGB", (d, d), chiaro)
    dr = ImageDraw.Draw(img)

    # sfondo: gradiente radiale chiaro -> scuro
    for i in range(60, 0, -1):
        t = i / 60
        r = c * t
        col = tuple(int(int(chiaro[k:k+2], 16) * (1 - t**2) + int(scuro[k:k+2], 16) * t**2)
                    for k in (1, 3, 5))
        dr.ellipse([c - r, c - r, c + r, c + r], fill=col)

    # archi decorativi (motivo originale, ispirato alle banconote)
    arco_col = tuple(min(255, int(chiaro[k:k+2], 16) + 10) for k in (1, 3, 5))
    for i in range(7):
        r = px(5 + i * 1.6)
        dr.arc([c - r, c + px(4) - r, c + r, c + px(4) + r], 200, 340,
               fill=arco_col, width=px(0.25))

    # 12 stelle in cerchio
    def stella(x, y, R):
        pts = []
        for k in range(10):
            a = -math.pi / 2 + k * math.pi / 5
            rr = R if k % 2 == 0 else R * 0.42
            pts.append((x + rr * math.cos(a), y + rr * math.sin(a)))
        dr.polygon(pts, fill="#f3c623")
    for k in range(12):
        a = k * math.tau / 12
        stella(c + px(12.2) * math.cos(a), c + px(12.2) * math.sin(a), px(0.9))

    # valore
    dim = {1: 15, 2: 13.5, 3: 10.5}[len(valore)]
    f = ImageFont.truetype(FONT_B, px(dim))
    ombra = Image.new("L", img.size, 0)
    ImageDraw.Draw(ombra).text((c + px(0.35), c + px(0.35)), valore, font=f, anchor="mm", fill=140)
    ombra = ombra.filter(ImageFilter.GaussianBlur(px(0.3)))
    img.paste(Image.new("RGB", img.size, "#000000"), mask=ombra.point(lambda v: v // 3))
    dr = ImageDraw.Draw(img)
    dr.text((c, c), valore, font=f, anchor="mm", fill=testo)

    fs = ImageFont.truetype(FONT_S, px(2.6))
    dr.text((c, c + px(dim * 0.62)), "EURO", font=fs, anchor="mm", fill=testo)

    # anello bianco perimetrale (come sulle fiche originali)
    r_out = px(ETICH_D / 2 + BLEED)
    r_in = px(ETICH_D / 2 - 1.0)
    dr.ellipse([c - r_out, c - r_out, c + r_out, c + r_out], outline="white",
               width=r_out - r_in)

    # maschera circolare
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).ellipse([0, 0, d - 1, d - 1], fill=255)
    return img, m


def foglio(valore, copie):
    W, Hh = px(A4[0]), px(A4[1])
    pagina = Image.new("RGB", (W, Hh), "white")
    dr = ImageDraw.Draw(pagina)
    et, m = disegna_etichetta(valore)
    cols = int((A4[0] - 10) // PASSO)
    rows = int((A4[1] - 20) // PASSO)
    x0 = (A4[0] - cols * PASSO) / 2
    y0 = (A4[1] - 8 - rows * PASSO) / 2 + 8
    n = 0
    for r in range(rows):
        for k in range(cols):
            if n >= copie:
                break
            cx, cy = x0 + PASSO * (k + 0.5), y0 + PASSO * (r + 0.5)
            pagina.paste(et, (px(cx) - et.width // 2, px(cy) - et.height // 2), m)
            rr = px(ETICH_D / 2)
            dr.ellipse([px(cx) - rr, px(cy) - rr, px(cx) + rr, px(cy) + rr],
                       outline="#bbbbbb", width=1)  # linea di taglio
            n += 1
    ft = ImageFont.truetype(FONT_S, px(3))
    dr.text((px(10), px(6)), f"Fiche {valore} EUR - {n} etichette Ø{ETICH_D:.0f} mm - "
            "stampa al 100% (scala reale). Controllo: questa riga di 50 mm ->",
            font=ft, fill="#555555", anchor="lm")
    dr.line([px(150), px(10), px(200), px(10)], fill="black", width=px(0.3))
    os.makedirs("etichette", exist_ok=True)
    out = f"etichette/etichette-{valore}.pdf"
    pagina.save(out, resolution=DPI)
    et.save(f"etichette/anteprima-{valore}.png")
    print(out, f"({n} etichette = {n // 2} fiche)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("valore", choices=TAGLI.keys())
    ap.add_argument("--copie", type=int, default=999)
    a = ap.parse_args()
    foglio(a.valore, a.copie)
