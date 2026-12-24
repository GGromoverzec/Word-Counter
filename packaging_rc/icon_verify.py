"""Strict comparison of the actual PE group-icon resources and canonical ICO."""
from pathlib import Path
import struct

SIZES = (16, 24, 32, 48, 64, 128, 256)


def ico_frames(path):
    data = Path(path).read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(SIZES))
    frames = {}
    for i in range(count):
        width, height, colors, reserved, planes, depth, n, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + i * 16)
        size = width or 256
        assert (height or 256) == size and size in SIZES and size not in frames
        assert (colors, reserved, planes, depth) == (0, 0, 1, 32)
        image = data[offset:offset+n]
        assert len(image) == n
        head, w, h, color_planes, bits, compression = struct.unpack_from("<IiiHHI", image)
        assert (head, w, h, color_planes, bits, compression) == (40, size, size*2, 1, 32, 0)
        xor = size*size*4
        and_mask = ((size+31)//32)*4*size
        assert len(image) == 40 + xor + and_mask
        assert all(alpha == 255 for alpha in image[43:40+xor:4])
        assert not any(image[40+xor:])
        frames[size] = image
    assert tuple(sorted(frames)) == SIZES
    return frames


def verify_pe_icon(executable, source):
    import pefile
    frames = ico_frames(source)
    pe = pefile.PE(str(executable), fast_load=True)
    try:
        pe.parse_data_directories(
            directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        images = {}
        groups = []
        for kind in pe.DIRECTORY_ENTRY_RESOURCE.entries:
            if kind.id not in (3, 14):  # RT_ICON / RT_GROUP_ICON
                continue
            for resource in kind.directory.entries:
                for lang in resource.directory.entries:
                    location = lang.data.struct
                    data = pe.get_data(location.OffsetToData, location.Size)
                    if kind.id == 3:
                        images.setdefault(resource.id, []).append(data)
                    else:
                        groups.append(data)
        assert groups, "No application icon group in PE"
        # Every group must be the canonical Signal icon, never a second fallback.
        for group in groups:
            reserved, kind, count = struct.unpack_from("<HHH", group)
            assert (reserved, kind, count) == (0, 1, len(SIZES))
            seen = set()
            for i in range(count):
                b_w, b_h, colors, reserved, planes, depth, n, res_id = struct.unpack_from(
                    "<BBBBHHIH", group, 6 + i*14)
                size = b_w or 256
                assert (b_h or 256) == size and size not in seen
                assert size in frames and (planes, depth) == (1, 32) and n == len(frames[size])
                assert frames[size] in images[res_id], f"Wrong embedded icon pixels at {size}px"
                seen.add(size)
            assert tuple(sorted(seen)) == SIZES
        return tuple(sorted(frames))
    finally:
        pe.close()