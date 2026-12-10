"""Extend the 2022 (STEAM) Ubuntu-Title face with the Latin-1 accented letters of the 2024 (DUB) face.

Both faces are read from the user's own game files at patch time (a .ufont is a plain TrueType
file); no outline data is stored in this repository.

Existing glyph records, advances, kerning and vertical metrics of the 2022 face are left untouched.
Each new glyph = exact copy of the 2022 base letter outline + the accent outline of the matching 2024
glyph, scaled by the measured 2024->2022 size ratio and placed at the same offset from the letter that
the 2024 face uses (anchored on the letter's horizontal centre and top edge).
"""
import io, logging, math, unicodedata, statistics
from array import array
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph, GlyphCoordinates
from fontTools.ttLib.tables import ttProgram
from fontTools.agl import UV2AGL
from fontTools.misc.roundTools import otRound
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.pens.cu2quPen import Cu2QuPen
import pathops

ACCENT_YMIN = 400          # 2024 face: a contour starting above this is an accent, not part of the letter
DOT_YMIN = 500             # 2022 face: the dot of i / I
CEDILLA_MARGIN = 6         # 2024 units: how far the cut line sits inside the letter stroke (overlap for the union)

def contours_of(font, gname):
    """[[(x, y, on_curve), ...], ...] of a simple glyph."""
    glyf = font["glyf"]; g = glyf[gname]
    if g.isComposite(): raise ValueError(f"{gname} is composite")
    coords, ends, flags = g.getCoordinates(glyf)
    out, start = [], 0
    for e in ends:
        out.append([(coords[i][0], coords[i][1], flags[i] & 1) for i in range(start, e + 1)]); start = e + 1
    return out

def bbox(contours):
    xs = [p[0] for c in contours for p in c]; ys = [p[1] for c in contours for p in c]
    return min(xs), min(ys), max(xs), max(ys)

def area(c):
    return sum(c[i][0] * c[(i + 1) % len(c)][1] - c[(i + 1) % len(c)][0] * c[i][1] for i in range(len(c))) / 2

def make_glyph(glyf, contours):
    g = Glyph(); g.numberOfContours = len(contours)
    pts = [(p[0], p[1]) for c in contours for p in c]
    g.coordinates = GlyphCoordinates(pts)
    g.flags = array("B", [p[2] for c in contours for p in c])
    ends, n = [], 0
    for c in contours: n += len(c); ends.append(n - 1)
    g.endPtsOfContours = ends
    g.program = ttProgram.Program(); g.program.fromBytecode(b"")
    bp = BoundsPen(None); g.draw(bp, glyf)          # true outline extents, rounded outwards like the 2022 records
    g.xMin, g.yMin = math.floor(bp.bounds[0]), math.floor(bp.bounds[1])
    g.xMax, g.yMax = math.ceil(bp.bounds[2]), math.ceil(bp.bounds[3])
    return g

def notch_vertex(contour):
    """The single sharp concave corner made of three consecutive on-curve points: where the cedilla meets the letter."""
    hits = []
    n = len(contour)
    for i in range(n):
        a, b, c = contour[i - 1], contour[i], contour[(i + 1) % n]
        if a[2] and b[2] and c[2]:
            v1 = (b[0] - a[0], b[1] - a[1]); v2 = (c[0] - b[0], c[1] - b[1])
            cosang = (v1[0] * v2[0] + v1[1] * v2[1]) / (math.hypot(*v1) * math.hypot(*v2))
            if cosang < 0.5: hits.append(b)
    if len(hits) != 1: raise ValueError(f"expected exactly one notch vertex, found {hits}")
    return hits[0]

def build_font(steam_font: bytes, dub_font: bytes, log=lambda *a: None) -> tuple[bytes, int]:
    """steam_font / dub_font: the two .ufont files as bytes. Returns (extended 2022 face, number
    of glyphs added). `log` receives one detail line per new glyph."""
    # In the 2022 face the glyf table is 4 bytes longer than its loca table says; fontTools logs a
    # warning about that every time the table is read. It is a quirk of the original file, not a
    # problem of this build, so the warning is silenced here.
    glyf_log = logging.getLogger("fontTools.ttLib.tables._g_l_y_f")
    level = glyf_log.level
    glyf_log.setLevel(logging.ERROR)
    try:
        return _build(steam_font, dub_font, log)
    finally:
        glyf_log.setLevel(level)


def _build(steam_font, dub_font, log):
    A = TTFont(io.BytesIO(steam_font)); D = TTFont(io.BytesIO(dub_font))
    R = TTFont(io.BytesIO(steam_font))      # read-only copy: base outlines are read from here so A's own glyph records stay raw/untouched
    A.recalcBBoxes = False; A.recalcTimestamp = False
    ca, cd = A.getBestCmap(), D.getBestCmap()
    glyfA = A["glyf"]; hmtxA = A["hmtx"]
    head0 = (A["head"].xMin, A["head"].yMin, A["head"].xMax, A["head"].yMax)

    # measured size ratio between the two faces (letter heights of the plain base letters)
    ratios = []
    for ch in "aceinou":
        ba = bbox([c for c in contours_of(R, ca[ord(ch)]) if bbox([c])[1] < DOT_YMIN])
        bd = bbox([c for c in contours_of(D, cd[ord(ch)]) if bbox([c])[1] < ACCENT_YMIN])
        ratios.append((ba[3] - ba[1]) / (bd[3] - bd[1]))
    s = statistics.median(ratios)
    log(f"scale 2024->2022 = {s:.4f}  (per letter: {[round(r, 4) for r in ratios]})")

    targets = [cp for cp in sorted(cd) if 0xC0 <= cp <= 0xFF and unicodedata.decomposition(chr(cp))]
    order = A.getGlyphOrder()[:]
    new = {}
    for cp in targets:
        ch = chr(cp); dec = unicodedata.normalize("NFD", ch); base, mark = dec[0], dec[1:]
        if cp in ca: raise ValueError(f"U+{cp:04X} already mapped in the 2022 face")
        name = UV2AGL[cp]
        if name in order: raise ValueError(f"glyph name {name} already exists")
        base_name = ca[ord(base)]
        base_all = contours_of(R, base_name)
        base_c = [c for c in base_all if bbox([c])[1] < DOT_YMIN] if base in "iI" else base_all
        sb = bbox(base_c)
        outer_sign = area(max(base_c, key=lambda c: abs(area(c)))) > 0
        dcs = contours_of(D, cd[cp])
        adv = hmtxA[base_name][0]
        if mark == "\u0327":                                   # cedilla: merged with the letter in the 2024 face
            if len(dcs) != 1: raise ValueError(f"{name}: expected one merged contour in the 2024 face")
            db = bbox(dcs)
            # the 2024 glyph is its plain letter moved up, with a diagonal tail replacing the lower-left of the bowl
            plain = bbox(contours_of(D, cd[ord(base)])); letter_bottom = db[3] - (plain[3] - plain[1])
            nx, ny = notch_vertex(dcs[0])[:2]
            p1 = (nx, ny + CEDILLA_MARGIN)                                   # just above the notch
            p2 = ((db[0] + db[2]) / 2 + 70, letter_bottom + 14)               # inside the bottom stroke, right of centre
            ux, uy = p2[0] - p1[0], p2[1] - p1[1]
            src = pathops.Path(); D.getGlyphSet()[cd[cp]].draw(src.getPen())
            half = pathops.Path(); rp = half.getPen()                        # everything below the line p1-p2
            rp.moveTo((p1[0] - 20 * ux, p1[1] - 20 * uy)); rp.lineTo((p2[0] + 20 * ux, p2[1] + 20 * uy))
            rp.lineTo((p2[0] + 20 * ux, -9000)); rp.lineTo((p1[0] - 20 * ux, -9000)); rp.closePath()
            tail = pathops.op(src, half, pathops.PathOp.INTERSECTION, fix_winding=True)
            cxd, cxs = (db[0] + db[2]) / 2, (sb[0] + sb[2]) / 2
            t = (s, 0, 0, s, cxs - cxd * s, sb[3] - db[3] * s)   # centre on the letter, anchor on its top edge
            letter = pathops.Path(); R.getGlyphSet()[base_name].draw(letter.getPen())
            tail_t = pathops.Path(); tail.draw(TransformPen(tail_t.getPen(), t))
            merged = pathops.op(letter, tail_t, pathops.PathOp.UNION, fix_winding=True)
            # sanity: the letter is fully kept, and what was added is one blob below/left of it
            lost = pathops.op(letter, merged, pathops.PathOp.DIFFERENCE, fix_winding=True)
            added = pathops.op(merged, letter, pathops.PathOp.DIFFERENCE, fix_winding=True)
            if abs(lost.area) > 1 or len(list(added.contours)) != 1:
                raise ValueError(f"{name}: unexpected union result (lost area {lost.area}, added contours {len(list(added.contours))})")
            tp = TTGlyphPen(None); merged.draw(Cu2QuPen(tp, max_err=0.5, reverse_direction=False))
            g = tp.glyph()
            coords, ends, flags = g.getCoordinates(glyfA)
            cs, start = [], 0
            for e in ends:
                cs.append([(otRound(coords[i][0]), otRound(coords[i][1]), flags[i] & 1) for i in range(start, e + 1)]); start = e + 1
            if len(cs) != len(base_c): raise ValueError(f"{name}: cedilla did not merge into the letter ({len(cs)} contours)")
            if (area(max(cs, key=lambda c: abs(area(c)))) > 0) != outer_sign: cs = [list(reversed(c)) for c in cs]
            contours = cs
            info = f"cedilla tail of the 2024 glyph, added area {abs(added.area):.0f}, tail bbox {tuple(round(v) for v in added.bounds)}"
        else:
            d_acc = [c for c in dcs if bbox([c])[1] >= ACCENT_YMIN]
            d_base = [c for c in dcs if bbox([c])[1] < ACCENT_YMIN]
            if not d_acc or not d_base: raise ValueError(f"{name}: cannot split accent/letter in the 2024 glyph")
            db = bbox(d_base)
            cxd, cxs = (db[0] + db[2]) / 2, (sb[0] + sb[2]) / 2
            acc = []
            for c in d_acc:
                c2 = [(otRound((x - cxd) * s + cxs), otRound((y - db[3]) * s + sb[3]), on) for x, y, on in c]
                if (area(c2) > 0) != outer_sign: c2.reverse()
                acc.append(c2)
            contours = [list(c) for c in base_c] + acc
            if base in "iI":                                   # narrow letter: keep the 2022 side bearings of i
                lsb0 = hmtxA[base_name][1]; rsb0 = hmtxA[base_name][0] - bbox(base_all)[2]
                bb = bbox(contours); dx = lsb0 - bb[0]
                contours = [[(x + dx, y, on) for x, y, on in c] for c in contours]
                adv = bbox(contours)[2] + rsb0
            ab = bbox(acc)
            info = f"accent bbox {ab}, gap above letter {ab[1] - sb[3]}"
        g = make_glyph(glyfA, contours)
        if not (head0[0] <= g.xMin and head0[1] <= g.yMin and g.xMax <= head0[2] and g.yMax <= head0[3]):
            raise ValueError(f"{name}: bbox {(g.xMin, g.yMin, g.xMax, g.yMax)} leaves the font bbox {head0}")
        if not (0 <= g.xMin and g.xMax <= adv): log(f"   note: {name} ink {g.xMin}..{g.xMax} outside advance 0..{adv}")
        new[name] = (cp, g, adv)
        log(f"U+{cp:04X} {name:12} = {base_name}+2024:{cd[cp]:12} adv={adv} lsb={g.xMin} bbox=({g.xMin},{g.yMin},{g.xMax},{g.yMax}) pts={len(g.coordinates)} cont={g.numberOfContours}  {info}")

    for name, (cp, g, adv) in new.items():
        order.append(name)
    A.setGlyphOrder(order); glyfA.glyphOrder = order
    for name, (cp, g, adv) in new.items():
        glyfA.glyphs[name] = g
        hmtxA.metrics[name] = (adv, g.xMin)
        for sub in A["cmap"].tables:
            if sub.isUnicode(): sub.cmap[cp] = name
    A["OS/2"]                    # load it so usLastCharIndex is refreshed on save
    mp = A["maxp"]
    mp.maxPoints = max(mp.maxPoints, max(len(g.coordinates) for _, g, _ in new.values()))
    mp.maxContours = max(mp.maxContours, max(g.numberOfContours for _, g, _ in new.values()))
    if max(adv for _, _, adv in new.values()) > A["hhea"].advanceWidthMax: raise ValueError("advanceWidthMax exceeded")
    out = io.BytesIO()
    A.save(out)
    log(f"{len(order)} glyphs (+{len(new)})")
    return out.getvalue(), len(new)
