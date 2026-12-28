"""Build a monochrome body pose from locally installed FOIT art channels."""

import hashlib


class PosePreview:
    def __init__(self, reader, folder, character, expected_hash):
        self.reader = reader
        self.cache = {}
        member = f"characters/{character}"
        foit = reader.first_asset(
            folder, ["characters-foits.gfs", "characters-foits-retail.gfs"], member + ".foit"
        )
        if hashlib.sha256(foit).hexdigest() != expected_hash:
            raise ValueError("Game data changed since the move catalog was opened")
        self.art = {5: reader.first_asset(
            folder, ["characters-art.gfs", "characters-art-retail.gfs"], member + ".art"
        )}
        try:
            alternate = reader.first_asset(
                folder, ["characters-art-pt.gfs", "characters-art-pt-retail.gfs"], member + ".art-pt"
            )
            self.art.update({4: alternate, 6: alternate})
        except ValueError:
            pass
        self.records, offset = reader.frame_table(foit, len(self.art[5]))
        self.moves, _ = reader.read_move_table(
            reader.Cursor(foit, offset), len(foit), len(self.records)
        )

    def body_ref(self, hit):
        refs = hit.get("spriteRefs", [])
        if len(refs) >= 2 and refs[1]:
            return refs[1]
        if hit["entityPath"] or hit["frame"] is None:
            return 0
        animation = self.moves[hit["stateId"]]
        for frame in reversed(animation[:hit["frame"] + 1]):
            if frame["sprites"][1]:
                return frame["sprites"][1]
        return 0

    def picture(self, ref):
        if ref not in self.cache:
            if len(self.cache) >= 64:
                self.cache.pop(next(iter(self.cache)))
            self.cache[ref] = self.decode_pose(ref)
        return self.cache[ref]

    def decode_pose(self, ref):
        if not 1 <= ref <= len(self.records):
            return None
        record = self.records[ref - 1]
        if self.reader.frame_support_reason(record, self.art):
            return None
        pixels = set()
        for slot, info in enumerate(record["layers"][:2]):
            if info is None or not info[2]:
                continue
            cols, _, _, tiles, channels = self.reader.stored_layer(info, self.art[record["bank"]])
            stride = len(tiles) * 16
            bands = self.reader.unpack(channels[2], stride * 16)
            shades = self.reader.unpack(channels[1], stride * 16)
            layer_x, layer_y = record["offsets"][slot]
            for index, tile in enumerate(tiles):
                tx = layer_x + (tile % cols) * 16
                ty = layer_y + (tile // cols) * 16
                for y in range(16):
                    start = y * stride + index * 16
                    for x in range(16):
                        if bands[start + x] or shades[start + x] >> 5:
                            pixels.add((tx + x, ty + y))
        if not pixels:
            return None
        left, right = min(x for x, _ in pixels), max(x for x, _ in pixels)
        top, bottom = min(y for _, y in pixels), max(y for _, y in pixels)
        step = max(1, (right-left+175)//175, (bottom-top+127)//127)
        reduced = {((x-left)//step, (y-top)//step) for x, y in pixels}
        width, height = (right-left)//step+1, (bottom-top)//step+1
        foreground, background = bytes((225, 228, 236)), bytes((32, 35, 42))
        return (f"P6\n{width} {height}\n255\n".encode("ascii")
                + b"".join(foreground if (x, y) in reduced else background
                           for y in range(height) for x in range(width)))
