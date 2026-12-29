"""Annie: aim the air Sagan Beam (j.SaganBeam) up or down (preset kind ``beam-aim``, experimental).

The direction held as the charge ends picks the angle: up and up-back ``angle``, up-forward ``diagonal``, forward or
nothing straight, down-forward and down the same below. With ``steering``, holding a punch turns her by one ``step``
every ``stepTicks`` ticks toward the angle of the held direction (nothing held: she keeps the angle). Steering can
also come from a change of its own (kind ``beam-steering``), which only does something together with ``beam-aim``.

How the pieces turn:

* Annie. v122 (ARTROTATION, degrees, positive = counterclockwise facing right) turns her art around her origin, the
  feet. Every angle shows sprite copies whose art offset, named points and hurtboxes are moved so that the result
  turns around her body centre (named point ce5d0cb3, which her stock poses carry). Her origin never moves, so walls,
  floor and pushbox behave as in stock. The states carry the stock tag that clears v122 when they are left early.
* The beam (child 21) and its stars (child 20) are placed around the same centre and turned with v122. The stock beam
  is stretched before it is turned. It glides: it follows her angle by step/stepTicks degrees each tick, on its own
  cosine and sine (v168, v170), so steering moves it evenly between her poses.
* The hits. Stock sends an invisible object (child 22) down the beam every 3 ticks, 180 px per tick, with one 240 px
  long box. Boxes cannot be turned, so each angle has its own state with the object's speed along the beam and a
  sprite copy whose boxes fill the turned rectangle in horizontal strips. Straight shots use the stock state.

Variables on Annie during the beam: v171 = 1 on the instant frame that may leave a pose, v173/v174 = cosine and sine
of the angle. On children of an aimed beam v173 = 1.

The after-images of a super are drawn by the engine, which forgets the angle: mod/shadow_rotation.lua fixes that.
"""

import math
import struct

import sprite_boxes as sb
import state_append as sa
from build_stitch import C, E, V

ASSIGN, ADD, SUB, MUL = 1, 2, 3, 4
MAX, MIN = 11, 12
EQUAL, NOT_EQUAL = 18, 21
SKIP, ROTATION, GATE, COS, SIN = 58, 122, 171, 173, 174
AIMED, RADIUS, LAST_X, LAST_Y, TEMP, TEMP2 = 173, 174, 171, 172, 175, 176
BEAM_COS, BEAM_SIN, TURN, SHRINK = 168, 170, 174, 146    # on the beam
CENTRE = bytes.fromhex("ce5d0cb3")
RESET_TAG = bytes.fromhex("a2205aea")          # ResetArtRotationOnExit
STARTUP, LOOP, END = "j.SaganBeam_Startup_2nd", "j.SaganBeam_Loop", "j.SaganBeam_End"
FX, BEAM, HIT = 20, 21, 22
SPEED, HIT_X, HIT_Y, BEAM_X, BEAM_Y = 180, 50, 152, 152, 153
HIT_SPRITE, HIT_BOX = 1428, (-48, 35, 0, 240)
HIT_SCALES = (1.2, 2.7)                        # v165 of the object's first tick and of the rest
STRIP = 42
PHASES = ("a", "b", "c")
STARS = ((0, 1), (0, 2), (330, 2), (660, 2), (990, 2))
# Which share of the angle each pose of the wind-up and of the ending shows.
FIRE_POSES = {10: 1 / 3, 12: 2 / 3, 15: 1, 16: 1}
END_POSES = {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 7: 2 / 3, 9: 1 / 3, 11: 0}
STOCK_SHAPE = [
    [(0, None), (549, 5), (550, 4), (0, None), (551, 2), (0, None), (551, 5), (552, 24), (0, None), (0, None), (553, 2),
     (0, None), (553, 2), (0, None), (0, None), (554, 3), (554, 1), (0, None)],
    [(0, None), (555, 4), (556, 4), (557, 4), (558, 4), (0, None)],
    [(0, None), (556, 4), (557, 4), (558, 4), (559, 4), (560, 4), (0, None), (561, 4), (0, None), (562, 4), (0, None),
     (563, 4)]]
KEYS = ("angle", "diagonal", "step", "steering", "stepTicks")


def compile_beam(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Annie against this FOIT")
    if type(preset["steering"]) is not bool:
        raise cp.PresetError("steering must be true or false")
    if any(type(preset[k]) is not int for k in ("angle", "diagonal", "step", "stepTicks")):
        raise cp.PresetError("angle, diagonal, step and stepTicks must be whole numbers")
    top, diagonal, step = preset["angle"], preset["diagonal"], preset["step"]
    if not 3 <= step <= 15 or not 0 < diagonal < top <= 90 or top % step or diagonal % step:
        raise cp.PresetError("angle (up to 90) and the smaller diagonal must be multiples of step (3 to 15)")
    if not 1 <= preset["stepTicks"] <= 4:
        raise cp.PresetError("stepTicks must be 1 to 4")
    return {"edits": [], "stateAppends": [{"kind": "annieBeam", "config": {k: preset[k] for k in KEYS}}]}


def compile_steering(asset, preset):
    import compile_preset as cp
    if asset.sha256 != preset["foitSha256"]:
        raise cp.PresetError("Recheck Annie against this FOIT")
    return {"edits": [], "stateAppends": [{"kind": "annieBeamSteering"}]}


def with_steering(config, appends):
    """The settings of the aimed beam, steered if another chosen change asks for it, whatever their order."""
    asked = any(isinstance(item, dict) and item.get("kind") == "annieBeamSteering" for item in appends)
    return {**config, "steering": True} if asked else config


# --- geometry (y down, as in the sprites) --------------------------------------------------------------------------

def turn(x, y, degrees):
    """(x, y) turned counterclockwise on screen."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return x * c + y * s, -x * s + y * c


def around(x, y, centre, degrees):
    a, b = turn(x - centre[0], y - centre[1], degrees)
    return a + centre[0], b + centre[1]


def turned_boxes(boxes, centre, degrees):
    """Boxes (top, bottom, left, right) turned around ``centre``: long ones are cut into near squares first."""
    out = []
    for top, bottom, left, right in boxes:
        w, h = right - left, bottom - top
        nx, ny = max(1, round(w / max(h, 1))), max(1, round(h / max(w, 1)))
        c2 = math.cos(math.radians(degrees)) ** 2
        pw, ph = w / nx, h / ny
        hw, hh = (pw * c2 + ph * (1 - c2)) / 2, (ph * c2 + pw * (1 - c2)) / 2
        for i in range(nx):
            for j in range(ny):
                x, y = around(left + pw * (i + .5), top + ph * (j + .5), centre, degrees)
                out.append((round(y - hh), round(y + hh), round(x - hw), round(x + hw)))
    return out


def strips(box, degrees):
    """Horizontal strips that fill ``box`` turned around the origin."""
    top, bottom, left, right = box
    corners = [turn(x, y, degrees) for x, y in ((left, top), (right, top), (right, bottom), (left, bottom))]
    edges = list(zip(corners, corners[1:] + corners[:1]))
    low, high = min(y for _, y in corners), max(y for _, y in corners)
    count = max(1, round((high - low) / STRIP))
    out = []
    for i in range(count):
        a, b = low + (high - low) * i / count, low + (high - low) * (i + 1) / count
        y = (a + b) / 2
        xs = [p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]) for p, q in edges
              if p[1] != q[1] and min(p[1], q[1]) <= y <= max(p[1], q[1])]
        out.append((round(a), round(b), round(min(xs)), round(max(xs))))
    return out


# --- sprites ---------------------------------------------------------------------------------------------------------

def _tail(entry):
    """Start of the 40 offset bytes of a sprite entry (the three box groups follow them)."""
    start, end, groups = entry
    return end - sum(2 + 16 * len(g) for g in groups) - 40


def _groups(groups):
    return b"".join(len(g).to_bytes(2, "little") + b"".join(struct.pack("<4i", *b) for b in g) for g in groups)


def _read_groups(foit, entry):
    return [[struct.unpack_from("<4i", foit, o) for o in g] for g in entry[2]]


def centre_of(foit, entry):
    """The body centre of a pose, from its origin."""
    start = entry[0]
    ox, oy = struct.unpack_from("<2i", foit, start)
    for i in range(foit[start + 9]):
        at = start + 10 + 12 * i
        if foit[at:at + 4] == CENTRE:
            x, y = struct.unpack_from("<2i", foit, at + 4)
            return x - ox, y - oy
    raise ValueError("Pose without a centre point")


def turned_pose(foit, entry, degrees):
    """A pose that looks turned around its centre once the engine turns its art around the origin."""
    start, _, _ = entry
    tail = _tail(entry)
    head, offsets = bytearray(foit[start:tail]), list(struct.unpack_from("<10i", foit, tail))
    ox, oy = struct.unpack_from("<2i", foit, start)
    centre = centre_of(foit, entry)
    for i in range(head[9]):
        at = 14 + 12 * i
        x, y = struct.unpack_from("<2i", head, at)
        x, y = around(x - ox, y - oy, centre, degrees)
        struct.pack_into("<2i", head, at, round(x) + ox, round(y) + oy)
    # The engine turns offset d into R d. Wanted: R (d - centre) + centre, so d moves by R^-1 centre - centre.
    bx, by = turn(*centre, -degrees)
    dx, dy = bx - centre[0], by - centre[1]
    if any(offsets[i] for i in (2, 3, 4, 5, 8, 9)):
        raise ValueError("Pose uses layers this move did not have")
    offsets[0] += round(dx)
    offsets[1] += round(dy)
    offsets[6] += round(dx / 8)                 # the small layer is stored at one eighth of the size
    offsets[7] += round(dy / 8)
    boxes = _read_groups(foit, entry)
    boxes[1] = turned_boxes(boxes[1], centre, degrees)
    return bytes(head) + struct.pack("<10i", *offsets) + _groups(boxes)


def hit_sprite(foit, entry, degrees, scale):
    boxes = _read_groups(foit, entry)
    if boxes != [[HIT_BOX], [], []]:
        raise ValueError("The beam's hit box changed")
    top, bottom, left, right = HIT_BOX
    boxes[0] = strips((top * scale, bottom * scale, left, right), degrees)
    return bytes(foit[entry[0]:_tail(entry) + 40]) + _groups(boxes)


# --- script pieces -----------------------------------------------------------------------------------------------------

def _set(pairs):
    return sa.expressions([E(ASSIGN, C(v), C(0), V(n)) for n, v in pairs])


def _kind(kind, number):
    return [kind, number]


ROOT, PARENT = 9, 145                            # operand kinds: the owning fighter, the object that made this one


def _compare(op, left, right):
    """A comparison: the third operand of a stock test is its right side."""
    return E(op, left, C(0), right, True)


def _cond(tests, directions=(9, 10, 10), buttons=(), reads_buttons=False):
    """A one-step condition: tests, a held direction, buttons as (index, code)."""
    codes = [10] * 15
    for index, code in buttons:
        codes[index] = code
    blob = sa.expressions(tests)
    return (bytes.fromhex("010000000100") + bytes([0 if reads_buttons else 4, *directions, 0, 0, 2]) + blob + bytes(codes))


def _goto(target, condition):
    return target.to_bytes(2, "little") + condition


def _instant(template, expr, payload=b"\0"):
    """An instant frame in the style of a stock one."""
    part = dict(template["parts"][0], cond=None, dur=None, expr=sa.join_expressions(_set([(SKIP, 1)]), expr),
                extra=b"", payload=payload)
    return {"sprites": [0, 0, 0], "parts": [part]}


def _spawn(child, x, y, expr=b""):
    return (child.to_bytes(2, "little") + struct.pack("<2i", round(x), round(y))
            + bytes([2 if expr else 0]) + expr)


def _spawns(*items):
    return b"\x02" + b"\x01".join(items) + b"\x00"


def _tagged(header):
    """A state header with the stock tag that clears v122 on the way out."""
    if not header[0] & 2 or header[0] & 12:
        raise ValueError("State header changed")
    if RESET_TAG in header[3:]:
        return header
    return header[:2] + bytes([header[2] + 1]) + header[3:] + RESET_TAG


def _state(foit, span, header, successor, frames, tick, transitions):
    return sa.assemble_state(header, successor, [sa.serialize_frame(f) for f in frames], tick,
                             bytes(foit[span["script"][0]:span["script"][1]]), transitions)


# --- the move ------------------------------------------------------------------------------------------------------------

def _name(prefix, degrees):
    return prefix + ("" if not degrees else f"_{'Up' if degrees > 0 else 'Down'}{abs(degrees)}")


class _Build:
    def __init__(self, reader, foit, art_size, cfg):
        self.reader, self.art_size, self.cfg = reader, art_size, cfg
        self.top, self.step = cfg["angle"], cfg["step"]
        side = cfg["diagonal"]
        # Directions as in the scripts: 0 forward, then on through down (2), back (4) and up (6).
        self.aims = {0: 0, 7: side, 6: self.top, 5: self.top, 1: -side, 2: -self.top, 3: -self.top}
        self.fire = (0, side, -side, self.top, -self.top)
        self.angles = tuple(range(-self.top, self.top + 1, self.step)) if cfg["steering"] else tuple(sorted(self.fire))
        self.data = bytes(foit)
        self.poses, self.hits = {}, {}

    def states(self, child=None):
        tables = sa.table_spans(self.reader, self.data, self.art_size)
        path = () if child is None else next(p for p in tables if len(p) == 1 and p[0][0] == child)
        return {s["name"]: s for s in tables[path]["states"]}

    def frames(self, span):
        return [sa.parse_frame(self.reader, self.data, f) for f in span["frames"]]

    def nearest(self, degrees):
        """An in-between angle, on whole degrees."""
        return int(round(degrees))

    # Sprites first: everything else refers to them by number.
    def add_sprites(self):
        root = self.states()
        wanted = []

        def want(sprite, degrees):
            if degrees and (sprite, degrees) not in wanted:
                wanted.append((sprite, degrees))

        startup, loop, end = (self.frames(root[n]) for n in (STARTUP, LOOP, END))
        self.expect(startup, loop, end)
        for a in self.fire:
            for index, part in FIRE_POSES.items():
                want(startup[index]["sprites"][1], self.nearest(a * part))
        for a in self.angles:
            for index in ((1, 2, 3, 4) if a in self.fire else (2, 3, 4)):
                want(loop[index]["sprites"][1], a)
            for index, part in END_POSES.items():
                want(end[index]["sprites"][1], self.nearest(a * part))
        count_field, entries, table_end = sb.sprite_entries(self.reader, self.data, self.art_size)
        blob, number = [], len(entries)
        for sprite, degrees in wanted:
            number += 1
            self.poses[sprite, degrees] = number
            blob.append(turned_pose(self.data, entries[sprite - 1], degrees))
        for a in self.angles:
            for scale in HIT_SCALES if a else ():
                number += 1
                self.hits[a, scale] = number
                blob.append(hit_sprite(self.data, entries[HIT_SPRITE - 1], a, scale))
        self.centre = centre_of(self.data, entries[loop[2]["sprites"][1] - 1])
        self.data = sa.replace_spans(self.reader, self.data, self.art_size, [
            (count_field, count_field + 4, number.to_bytes(4, "little")), (table_end, table_end, b"".join(blob))])

    @staticmethod
    def expect(startup, loop, end):
        shape = [[(f["sprites"][1], f["parts"][0]["dur"]) for f in x] for x in (startup, loop, end)]
        if shape != STOCK_SHAPE:
            raise ValueError("The air beam's frames changed")

    def posed(self, frame, degrees):
        sprite = frame["sprites"][1]
        return {"sprites": [frame["sprites"][0], self.poses[sprite, degrees] if degrees else sprite, frame["sprites"][2]],
                "parts": [dict(p) for p in frame["parts"]]}

    @staticmethod
    def plus(frame, expr):
        frame = {"sprites": list(frame["sprites"]), "parts": [dict(p) for p in frame["parts"]]}
        frame["parts"][0]["expr"] = sa.join_expressions(frame["parts"][0]["expr"], expr)
        return frame

    def direction(self, a):
        return round(math.cos(math.radians(a)), 9), round(math.sin(math.radians(a)), 9)

    def held(self, wanted):
        """The held directions whose angle passes ``wanted``, in groups of the three a condition can name."""
        codes = [d for d, a in self.aims.items() if wanted(a)]
        return [(codes[i:i + 3] + [10, 10])[:3] for i in range(0, len(codes), 3)]

    def placed(self, x, up, a):
        """A point given from her origin (x forward, up), turned around her centre: (x, y down)."""
        return around(x, -up, self.centre, a)

    def loop_tick(self, span, a):
        """The stock tick script; the hit object starts around the centre and flies along the beam."""
        data = self.data
        if not a:
            return bytes(data[span["tick"][0]:span["tick"][1]])
        parts, _ = sa.parse_parts(self.reader, data, span["tickParts"])
        old = _spawns(_spawn(HIT, HIT_X, -HIT_Y, _set([(158, SPEED)])))
        if parts[0]["payload"] != old:
            raise ValueError("The beam's hit spawn changed")
        c, s = self.direction(a)
        x, y = self.placed(HIT_X, HIT_Y, a)
        parts[0] = dict(parts[0], payload=_spawns(_spawn(HIT, x, y, _set(
            [(158, SPEED * c), (159, SPEED * s), (168, self.hit_id(a))]))))
        return bytes(data[span["tick"][0]:span["tickParts"]]) + sa.serialize_parts(parts)

    def hit_id(self, a):
        return 1 + [x for x in self.angles if x].index(a)

    def add_root_states(self):
        root = self.states()
        startup, loop, end = root[STARTUP], root[LOOP], root[END]
        sf, lf, ef = self.frames(startup), self.frames(loop), self.frames(end)
        head = lambda s: bytes(self.data[s["start"]:s["headerEnd"]])
        trans = lambda s: [bytes(self.data[a:b]) for a, b in s["transitions"]]
        plain = lambda s: bytes(self.data[s["tick"][0]:s["tick"][1]])
        order = [("fire", a) for a in self.fire] + [("first", a) for a in self.fire]
        order += [(p, a) for a in self.angles for p in PHASES] + [("end", a) for a in self.angles]
        ids = {key: len(root) + i for i, key in enumerate(order)}
        prefix = {"fire": "j.SaganBeam_Fire", "first": "j.SaganBeam_LoopIn", "end": "j.SaganBeam_AimEnd",
                  "a": "j.SaganBeam_LoopA", "b": "j.SaganBeam_LoopB", "c": "j.SaganBeam_LoopC"}
        end_id = list(root).index(END)
        stock_loop = trans(loop)
        if int.from_bytes(stock_loop[-1][:2], "little") != end_id or len(stock_loop) != len(trans(startup)) + 1:
            raise ValueError("The air beam's exits changed")
        states = []
        for key, a in order:
            c, s = self.direction(a)
            aim = [(ROTATION, a), (COS, c), (SIN, s)]
            if key == "fire":
                tween = [self.nearest(a * p) for p in (1 / 3, 2 / 3)]
                bx, by = self.placed(BEAM_X, BEAM_Y, a)
                # The orb bursting into sparkles is drawn from her feet: turn it and bring it back around the centre.
                ox, oy = around(0, 0, self.centre, tween[1])
                sparkle = _spawns(_spawn(FX, ox, oy, _set([(168, 4)] + ([(ROTATION, tween[1])] if a else []))))
                beam = _spawns(_spawn(BEAM, bx, by, _set(
                    [(AIMED, 1), (ROTATION, a), (BEAM_COS, c), (BEAM_SIN, s), (LAST_X, bx - self.centre[0]), (LAST_Y, self.centre[1] - by)])))
                f9 = self.plus(sf[9], _set([(ROTATION, tween[0])]))
                if f9["parts"][0]["payload"] != _spawns(_spawn(FX, 0, 0, _set([(168, 4)]))) \
                        or sf[14]["parts"][0]["payload"] != _spawns(_spawn(BEAM, BEAM_X, -BEAM_Y)):
                    raise ValueError("The air beam's effects changed")
                f9["parts"][0]["payload"] = sparkle
                f14 = self.plus(sf[14], _set(aim))
                f14["parts"][0]["payload"] = beam
                frames = [f9, self.posed(sf[10], tween[0]), self.plus(sf[11], _set([(ROTATION, tween[1])])),
                          self.posed(sf[12], tween[1]), sf[13], f14, self.posed(sf[15], a), self.posed(sf[16], a), sf[17]]
                body = _state(self.data, startup, _tagged(head(startup)), ids["first", a], frames, plain(startup),
                              trans(startup))
            elif key == "end":
                frames, last = [], a
                for index, frame in enumerate(ef):
                    if index in END_POSES:
                        now = self.nearest(a * END_POSES[index])
                        if now != last:
                            frames[-1] = self.plus(frames[-1], _set([(ROTATION, now)]))
                            last = now
                        frame = self.posed(frame, now)
                    elif index == 0:
                        frame = self.plus(frame, _set(aim))
                    frames.append(frame)
                body = _state(self.data, end, _tagged(head(end)), int.from_bytes(
                    self.data[end["headerEnd"] + 2:end["headerEnd"] + 4], "little"), frames, plain(end), trans(end))
            else:
                index = {"first": 1, "a": 2, "b": 3, "c": 4}[key]
                pose = self.posed(lf[index], a)
                pose["parts"] = pose["parts"][:1]         # 555 also had a part that skips it on later rounds
                stay = self.cfg["stepTicks"] if self.cfg["steering"] and key != "first" else pose["parts"][0]["dur"]
                begin = self.plus(lf[0], _set(aim + [(GATE, 0)]))
                following = {"first": "a", "a": "b", "b": "c", "c": "a"}[key]
                transitions = stock_loop[:-1] + [ids["end", a].to_bytes(2, "little") + stock_loop[-1][2:]]
                pose["parts"][0]["dur"] = 4
                frames = [begin, pose, _instant(lf[5], _set([(GATE, 1)]))]
                if self.cfg["steering"]:
                    if stay < 4:
                        first, rest = self.posed(lf[index], a), self.posed(lf[index], a)
                        first["parts"], rest["parts"] = [dict(first["parts"][0], dur=stay)], [dict(rest["parts"][0], dur=4 - stay)]
                        frames = [begin, first, _instant(lf[5], _set([(GATE, 1)])),
                                  _instant(lf[5], _set([(GATE, 0)])), rest]
                    ready = [_compare(EQUAL, V(GATE), C(1))]
                    for sign in (1, -1):
                        for held in self.held(lambda aim: (aim - a) * sign > 0):
                            for punch in range(3):
                                transitions.append(_goto(ids[following, a + sign * self.step], _cond(
                                    ready, directions=held, buttons=[(punch, 3)], reads_buttons=True)))
                body = _state(self.data, loop, _tagged(head(loop)), ids[following, a], frames, self.loop_tick(loop, a),
                              transitions)
            states.append((_name(prefix[key], a), body))
        self.ids = ids
        # The stock startup keeps its charge, then leaves for the state of the held direction.
        gate = [_compare(EQUAL, V(GATE), C(1))]
        frames = [self.plus(sf[0], _set([(GATE, 0)]))] + sf[1:8] + [self.plus(sf[8], _set([(GATE, 1)]))]
        body = _state(self.data, startup, _tagged(head(startup)), ids["fire", 0], frames, plain(startup), trans(startup) + [
            _goto(ids["fire", a], _cond(gate, directions=held)) for a in self.fire if a
            for held in self.held(lambda aim: aim == a)])
        self.data = sa.append(self.reader, self.data, self.art_size, states, [])
        startup = self.states()[STARTUP]
        self.data = sa.replace_spans(self.reader, self.data, self.art_size, [(startup["start"], startup["end"], body)])

    def add_hit_states(self):
        lay = sb.child_layout(self.reader, self.data, self.art_size, HIT)
        names, span = lay["names"], lay["states"][0]
        if names != ["Beam_Hit", "Beam_Hit_End"]:
            raise ValueError("The beam's hit object changed")
        frames = self.frames(span)
        first, late = (_set([(165, x)]) for x in HIT_SCALES)
        back = sa.expressions([E(SUB, V(160), V(158), V(160))])
        if [f["sprites"][1] for f in frames] != [0, HIT_SPRITE, 0, HIT_SPRITE, 0] \
                or frames[0]["parts"][0]["expr"] != sa.join_expressions(_set([(SKIP, 1)]), first, back) \
                or frames[2]["parts"][0]["expr"] != sa.join_expressions(_set([(SKIP, 1)]), late):
            raise ValueError("The beam's hit object changed")
        trans = [bytes(self.data[a:b]) for a, b in span["transitions"]]
        bodies, extra, go = b"", b"", []
        for a in [x for x in self.angles if x]:
            new = [{"sprites": list(f["sprites"]), "parts": [dict(p) for p in f["parts"]]} for f in frames]
            new[0]["parts"][0]["expr"] = sa.join_expressions(
                _set([(SKIP, 1)]), back, sa.expressions([E(SUB, V(161), V(159), V(161))]))
            new[2]["parts"][0]["expr"] = _set([(SKIP, 1)])
            new[1]["sprites"][1], new[3]["sprites"][1] = (self.hits[a, x] for x in HIT_SCALES)
            bodies += sa.rebuild_state(self.data, span, frames=[sa.serialize_frame(f) for f in new])
            name = _name("Beam_Hit", a).encode()
            extra += bytes([len(name)]) + name
            go.append(_goto(len(names) + len(go), _cond([_compare(EQUAL, V(168), C(self.hit_id(a)))])))
        # A new first frame does nothing: right after it the object leaves for the state of its angle.
        lead = _instant(frames[2], b"")
        stock = sa.rebuild_state(self.data, span, frames=[sa.serialize_frame(f) for f in [lead] + frames],
                                 transitions=go + trans)
        self.data = sa.replace_spans(self.reader, self.data, self.art_size, [
            (span["start"], span["end"], stock),
            (lay["countField"], lay["countField"] + 2, (len(names) + len(go)).to_bytes(2, "little")),
            (lay["statesEnd"], lay["statesEnd"], bodies), (lay["namesEnd"], lay["namesEnd"], extra)],
            allow_new_states=True)

    def add_effects(self):
        """The beam and its stars follow Annie's angle. Nothing changes for the ground version (v173 stays 0)."""
        beam = self.states(BEAM)
        dx, dy = BEAM_X - self.centre[0], BEAM_Y + self.centre[1]      # from the centre, y up
        aimed = _cond([_compare(EQUAL, V(SKIP), C(0)), _compare(NOT_EQUAL, V(AIMED), C(0))])
        # Turn by d = her angle - its angle, at most the glide speed, with cos d = 1 - e*e/2 and sin d = e.
        glide = self.step / self.cfg["stepTicks"]
        cos, sin = V(BEAM_COS), V(BEAM_SIN)
        follow = sa.expressions([
            E(SUB, _kind(ROOT, ROTATION), V(ROTATION), V(TURN)),
            E(MIN, V(TURN), C(glide), V(TURN)), E(MAX, V(TURN), C(-glide), V(TURN)),
            E(ADD, V(ROTATION), V(TURN), V(ROTATION)), E(MUL, V(TURN), C(math.pi / 180), V(TURN)),
            E(MUL, V(TURN), V(TURN), V(SHRINK)), E(MUL, V(SHRINK), C(.5), V(SHRINK)), E(SUB, C(1), V(SHRINK), V(SHRINK)),
            E(MUL, cos, V(TURN), V(TEMP)), E(MUL, sin, V(TURN), V(TEMP2)),
            E(MUL, cos, V(SHRINK), cos), E(SUB, cos, V(TEMP2), cos),
            E(MUL, sin, V(SHRINK), sin), E(ADD, sin, V(TEMP), sin),
            E(MUL, cos, C(dx), V(TEMP)), E(MUL, sin, C(dy), V(TEMP2)), E(SUB, V(TEMP), V(TEMP2), V(TEMP)),
            E(ADD, V(160), V(TEMP), V(160)), E(SUB, V(160), V(LAST_X), V(160)), E(ASSIGN, V(TEMP), C(0), V(LAST_X)),
            E(MUL, sin, C(dx), V(TEMP)), E(MUL, cos, C(dy), V(TEMP2)), E(ADD, V(TEMP), V(TEMP2), V(TEMP)),
            E(ADD, V(161), V(TEMP), V(161)), E(SUB, V(161), V(LAST_Y), V(161)), E(ASSIGN, V(TEMP), C(0), V(LAST_Y))])
        loop, start = beam["Beam_Loop"], beam["Beam_Start"]
        parts, _ = sa.parse_parts(self.reader, self.data, loop["tickParts"])
        tick = parts + [{"cond": aimed, "hdr": [2, 0, 128], "expr": follow, "dur": None, "extra": b"", "payload": b"\0"}]
        frames = self.frames(start)
        stock = _spawns(*[_spawn(FX, x, 0, _set([(168, k)])) for x, k in STARS])
        if frames[2]["parts"][0]["payload"] != stock:
            raise ValueError("The beam's stars changed")
        frames[2]["parts"][0]["payload"] = _spawns(*[_spawn(FX, x, 0, _set([(168, k), (RADIUS, x)])) for x, k in STARS])
        edits = [(loop["start"], loop["end"], sa.rebuild_state(self.data, loop, tick_parts=sa.serialize_parts(tick))),
                 (start["start"], start["end"], sa.rebuild_state(
                     self.data, start, frames=[sa.serialize_frame(f) for f in frames]))]
        stars = self.states(FX)
        cos, sin = _kind(PARENT, BEAM_COS), _kind(PARENT, BEAM_SIN)
        parent_aimed = _cond([_compare(NOT_EQUAL, _kind(PARENT, AIMED), C(0))])
        placed = sa.expressions([
            E(ASSIGN, C(1), C(0), V(AIMED)), E(ASSIGN, _kind(PARENT, ROTATION), C(0), V(ROTATION)),
            E(MUL, cos, V(RADIUS), V(LAST_X)), E(MUL, sin, V(RADIUS), V(LAST_Y)),
            E(ADD, V(160), V(LAST_X), V(160)), E(SUB, V(160), V(RADIUS), V(160)), E(ADD, V(161), V(LAST_Y), V(161))])
        moved = sa.expressions([
            E(ASSIGN, _kind(PARENT, ROTATION), C(0), V(ROTATION)),
            E(MUL, cos, V(RADIUS), V(TEMP)), E(ADD, V(160), V(TEMP), V(160)), E(SUB, V(160), V(LAST_X), V(160)),
            E(ASSIGN, V(TEMP), C(0), V(LAST_X)),
            E(MUL, sin, V(RADIUS), V(TEMP)), E(ADD, V(161), V(TEMP), V(161)), E(SUB, V(161), V(LAST_Y), V(161)),
            E(ASSIGN, V(TEMP), C(0), V(LAST_Y))])
        for kind in ("FrontStars", "LoopStars"):
            first, loop = stars[f"FX_{kind}_Start"], stars[f"FX_{kind}_Loop"]
            frames = self.frames(first)
            frames[0]["parts"].append({"cond": parent_aimed, "hdr": [2, 0, 128], "expr": placed, "dur": None,
                                       "extra": b"", "payload": b"\0"})
            edits.append((first["start"], first["end"], sa.rebuild_state(
                self.data, first, frames=[sa.serialize_frame(f) for f in frames])))
            a, b = loop["tick"]
            if self.data[a:b] != b"\0":
                raise ValueError("The stars already have a tick script")
            tick = b"\x01" + aimed + sa.serialize_parts([{"cond": None, "hdr": [0, 0, 128], "expr": moved, "dur": None,
                                                         "extra": b"", "payload": b"\0"}])
            edits.append((a, b, tick))
        self.data = sa.replace_spans(self.reader, self.data, self.art_size, edits)


def apply(reader, data, art_size, cfg):
    build = _Build(reader, data, art_size, cfg)
    build.add_sprites()
    build.add_root_states()
    build.add_hit_states()
    build.add_effects()
    return build.data
