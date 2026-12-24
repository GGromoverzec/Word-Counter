"""Generate the native Signal/01 badge icon from the checked-in SVG.

Pure standard library, no fonts, network, image packages or external tools.
The SVG preserves the existing square masthead mark; small icon strokes use
a minimum of one physical pixel to retain the same shape at 16/24 px.
"""
from pathlib import Path
import argparse
import struct
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def rgb(value):
    assert len(value) == 7 and value[0] == "#"
    return tuple(bytes.fromhex(value[1:]))


def shapes():
    tree = ET.parse(ASSETS / "signal-icon.svg")
    result = []
    for el in tree.getroot():
        tag = el.tag.split("}")[-1]
        if tag == "rect":
            x, y, w, h = (float(el.attrib[k]) for k in ("x", "y", "width", "height"))
            if el.attrib.get("fill") != "none":
                result.append(("fill", (x, y, x+w, y+h), 0, rgb(el.attrib["fill"])))
            if "stroke" in el.attrib:
                result.append(("rect", (x, y, x+w, y+h),
                               float(el.attrib.get("stroke-width", 1)), rgb(el.attrib["stroke"])))
        elif tag == "polyline":
            points = [tuple(map(float, pair.split(","))) for pair in el.attrib["points"].split()]
            segments = []
            for (ax, ay), (bx, by) in zip(points, points[1:]):
                dx, dy = bx-ax, by-ay
                segments.append((ax, ay, dx, dy, dx*dx+dy*dy))
            result.append(("line", segments, float(el.attrib.get("stroke-width", 1)), rgb(el.attrib["stroke"])))
        else:
            raise ValueError("Unexpected SVG shape: " + tag)
    return result


def coverage(kind, coords, hw, x, y):
    if kind == "fill":
        x0, y0, x1, y1 = coords
        return x0 <= x < x1 and y0 <= y < y1
    if kind == "rect":
        x0, y0, x1, y1 = coords
        return (x0-hw <= x <= x1+hw and y0-hw <= y <= y1+hw
                and not (x0+hw < x < x1-hw and y0+hw < y < y1-hw))
    for n, (ax, ay, dx, dy, dist2) in enumerate(coords):
        # Round joints; flat end caps retain the masthead polyline shape.
        t = ((x-ax)*dx + (y-ay)*dy) / dist2
        if (n == 0 and t < 0) or (n == len(coords)-1 and t > 1):
            continue
        t = min(1, max(0, t))
        qx, qy = x-(ax+t*dx), y-(ay+t*dy)
        if qx*qx+qy*qy <= hw*hw:
            return True
    return False


def raster(size):
    art = [(kind, coords, max(width, 32/size)/2 if width else 0, color)
           for kind, coords, width, color in shapes()]
    grid = 4
    offsets = [(a+0.5)/grid for a in range(grid)]
    area = grid * grid
    out = bytearray()
    for row in range(size):
        for col in range(size):
            totals = [0, 0, 0]
            for oy in offsets:
                y = (row+oy)*32/size
                for ox in offsets:
                    x = (col+ox)*32/size
                    # The square graphite field is intentionally opaque,
                    # not an unwanted white fringe against other shell themes.
                    for kind, coords, hw, color in reversed(art):
                        if coverage(kind, coords, hw, x, y):
                            for idx in range(3):
                                totals[idx] += color[idx]
                            break
                    else:
                        raise ValueError("Signal SVG missing background")
            out.extend((*((value+area//2)//area for value in totals), 255))
    return bytes(out)


def png(size, rgba):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind+data))
    rows = b"".join(b"\0"+rgba[y*size*4:(y+1)*size*4] for y in range(size))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def dib(size, rgba):
    # A 32-bit Windows DIB entry with alpha and all-zero 1-bit AND mask.
    # The image field fills the square; no white or black matte is baked in.
    pixels = bytearray()
    for y in range(size-1, -1, -1):
        for x in range(size):
            red, green, blue, alpha = rgba[(y*size+x)*4:(y*size+x+1)*4]
            pixels.extend((blue, green, red, alpha))
    mask = bytes(((size + 31) // 32) * 4 * size)
    head = struct.pack("<IiiHHIIiiII", 40, size, size*2, 1, 32, 0,
                       len(pixels), 0, 0, 0, 0)
    return head + pixels + mask


def ico(frames):
    directory = bytearray(struct.pack("<HHH", 0, 1, len(frames)))
    offset = 6 + len(frames)*16
    payload = bytearray()
    for size, image in frames:
        # All frames are 32-bit DIBs, supported by PyInstaller and Framework64 csc.
        width = size % 256
        directory.extend(struct.pack("<BBBBHHII", width, width, 0, 0, 1, 32, len(image), offset))
        offset += len(image)
        payload.extend(image)
    return bytes(directory + payload)


def artifacts():
    frames = []
    photo = None
    for size in SIZES:
        rgba = raster(size)
        frames.append((size, dib(size, rgba)))
        if size == 32:
            photo = png(size, rgba)
    return {"signal-icon.ico": ico(frames), "signal-icon.png": photo}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Check the existing files, never write")
    args = parser.parse_args()
    for name, data in artifacts().items():
        path = ASSETS / name
        if args.check:
            if path.read_bytes() != data:
                raise SystemExit("Signal asset mismatch: " + name)
        else:
            path.write_bytes(data)
        print(name, len(data), "verified" if args.check else "generated")


if __name__ == "__main__":
    main()