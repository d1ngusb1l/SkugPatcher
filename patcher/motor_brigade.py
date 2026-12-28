"""Give only Motor Brigade's last spawn a private H Egret state machine."""
import struct

import foit_structure
import frame_scripts


def apply(reader, data, art_size):
    tables, end = foit_structure.walk(reader, data, art_size)
    root = tables[0]
    fields = root["childOffsetFields"]
    if len(fields) != 69 or end != len(data) or tables[46]["childOffsetFields"]:
        raise ValueError("Unexpected Parasoul child layout")
    sprites, offset = reader.frame_table(data, art_size)
    hits, spawns = [], []
    reader.read_move_table(reader.Cursor(data, offset), end, len(sprites), True,
                           hit_catalog=hits, spawn_catalog=spawns)
    bikes = [s for s in spawns if not s["entityPath"] and s["state"] == "s.Phalanx"
             and s["childSelector"] == 60]
    if [s["frame"] for s in bikes] != [8, 11, 14, 17, 20, 23]:
        raise ValueError("Motor Brigade spawn sequence changed")

    # Children precede the root state names. Append here so existing absolute
    # offsets and all other child selectors stay valid.
    names = b"".join(bytes([len(n)]) + n for s in root["states"]
                     for n in [s["name"].encode()])
    if not data.endswith(names):
        raise ValueError("Unexpected root name table")
    pos = end - len(names)
    start, stop = fields[45:47]
    grab = bytearray(data[start:stop])
    struct.pack_into("<I", grab, 0, pos + struct.unpack_from("<I", data, start)[0] - start)

    # Preserve H contact routes and grab scripts. Use the super's attack ID,
    # strength and float12 on contact, retaining the super spawn's parent v134.
    h, = [s["offset"] for s in hits if s["entityPath"] == ((45, ""),)]
    signatures = {(data[i:i+2], data[i+11:i+16]) for s in hits
                  if s["entityPath"] == ((60, ""),) for i in [s["offset"]]}
    if signatures != {(struct.pack("<H", 28), bytes(5))} or not start <= h < stop:
        raise ValueError("Unexpected bike hit metadata")
    attack, strength = signatures.pop()
    grab[h-start:h-start+2] = attack
    grab[h-start+11:h-start+16] = strength

    parts = frame_scripts.catalog(reader, data, art_size)
    def speed(child):
        expr, = [e for p in parts if p["entityPath"] == ((child, ""),)
                 and p["state"] == "StartState" for e in p["expressions"]
                 if e["destination"] == (1, 158)]
        return expr["leftOffset"]

    src, dst = speed(60), speed(45)
    if data[dst:dst+4] != struct.pack("<f", 31) or data[src:src+4] != struct.pack("<f", 56):
        raise ValueError("Unexpected Egret travel speed")
    grab[dst-start:dst-start+4] = data[src:src+4]
    out = bytearray(data[:pos])
    struct.pack_into("<I", out, fields[0]-4, len(fields)+1)
    out[bikes[-1]["offset"]] = len(fields)
    return bytes(out + grab + names)
