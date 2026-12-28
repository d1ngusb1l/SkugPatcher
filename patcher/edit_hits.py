"""Browse authored hit evidence and edit a portable hitstun and geometry patch."""

import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from discover_hits import default_reader, discover, load_reader
from pose_preview import PosePreview
from prepare_runner import launch_runner, prepare, refresh, refresh_saved_profile
from stage_stun import stage_selection, valid_rectangle
import hitgrab_model
import props_model
import stun_model

SELECTOR = ("entityPath", "stateId", "state", "frame", "part")
# Group 0 is regression-verified as attack geometry (EVIDENCE.md); the other
# roles are inferred from shape only.
GROUP_NAMES = {0: "attack boxes", 1: "body boxes (likely hurt)", 2: "column box (likely push)"}


def selector(hit):
    result = {key: hit[key] for key in SELECTOR}
    result["entityPath"] = [list(part) for part in result["entityPath"]]
    return result


def identity(hit):
    return json.dumps(selector(hit), sort_keys=True, separators=(",", ":"))


def geometry(hit):
    for sprite in hit.get("spriteGeometry", []):
        for group, boxes in enumerate(sprite["groups"]):
            for box, coords in enumerate(boxes):
                yield (sprite["sprite"], group, box), list(coords)


def entity_key(path):
    return tuple(tuple(part) for part in path)


def entity_label(path):
    return " / ".join(f"{name} (#{index})" if name else f"Child #{index}"
                      for index, name in path) or "Fighter"


def state_key(item):
    return json.dumps([[list(part) for part in item["entityPath"]], item["stateId"]], separators=(",", ":"))


def write_patch(path, document):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8",
                                         suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            json.dump(document, output, indent=2)
            output.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class GeometryDialog:
    def __init__(self, parent, boxes, edits, sprite_uses, on_stage):
        self.window = tk.Toplevel(parent)
        self.window.title("Shared sprite geometry")
        self.boxes = boxes
        self.keys = list(boxes)
        self.edits = edits
        self.sprite_uses = sprite_uses
        self.on_stage = on_stage
        panel = ttk.Frame(self.window, padding=12)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Changes affect every move that uses this sprite.").pack(anchor="w")
        self.choice = ttk.Combobox(panel, state="readonly", values=[
            f"Sprite {sprite} / {GROUP_NAMES.get(group, f'group {group}')} / box {box}"
            for sprite, group, box in self.keys
        ], width=38)
        self.choice.pack(fill="x", pady=6)
        self.choice.bind("<<ComboboxSelected>>", self.select)
        ttk.Label(panel, text="Moves found in this report using this sprite").pack(anchor="w")
        usage_panel = ttk.Frame(panel)
        usage_panel.pack(fill="x", pady=(0, 6))
        self.usage = tk.Listbox(usage_panel, height=3, exportselection=False)
        scrollbar = ttk.Scrollbar(usage_panel, command=self.usage.yview)
        self.usage.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.usage.pack(side="left", fill="x", expand=True)
        self.canvas = tk.Canvas(panel, width=410, height=180, background="#20232a", highlightthickness=0)
        self.canvas.pack(fill="x")
        ttk.Label(panel, text="Original: dashed outline   Proposed: solid outline").pack(anchor="w")
        self.controls = []
        fields = ttk.Frame(panel)
        fields.pack(fill="x", pady=8)
        for column, label in enumerate(("Top", "Bottom", "Left", "Right")):
            ttk.Label(fields, text=label).grid(row=0, column=column, sticky="w")
            field = ttk.Entry(fields, width=12)
            field.grid(row=1, column=column, padx=(0, 4))
            field.bind("<KeyRelease>", lambda _: self.preview())
            field.bind("<Return>", lambda _: self.stage())
            self.controls.append(field)
        ttk.Button(panel, text="Stage shared box", command=self.stage).pack(side="right")
        ttk.Button(panel, text="Restore stock coordinates", command=self.reset).pack(side="left")
        self.choice.current(0)
        self.select()

    def select(self, *_):
        self.key = self.keys[self.choice.current()]
        self.usage.delete(0, "end")
        self.usage.insert("end", *self.sprite_uses[self.key[0]])
        self.fill(self.edits.get(self.key, self.boxes[self.key]))

    def fill(self, coordinates):
        for field, value in zip(self.controls, coordinates):
            field.delete(0, "end")
            field.insert(0, str(value))
        self.preview()

    def values(self):
        try:
            values = [int(field.get(), 10) for field in self.controls]
        except ValueError:
            return None
        return values if valid_rectangle(values) else None

    def preview(self):
        self.canvas.delete("all")
        stock = self.boxes[self.key]
        proposed = self.values()
        boxes = [stock] if proposed is None else [stock, proposed]
        xmin = min(box[2] for box in boxes)
        xmax = max(box[3] for box in boxes)
        ymin = min(box[0] for box in boxes)
        ymax = max(box[1] for box in boxes)
        scale = min(370 / max(1, xmax - xmin), 140 / max(1, ymax - ymin))
        for index, (top, bottom, left, right) in enumerate(boxes):
            self.canvas.create_rectangle(
                20 + (left - xmin) * scale, 20 + (top - ymin) * scale,
                20 + (right - xmin) * scale, 20 + (bottom - ymin) * scale,
                outline="white" if index == 0 else "#ffd166", width=2,
                dash=(5, 3) if index == 0 else (),
            )

    def stage(self):
        value = self.values()
        if value is None:
            messagebox.showerror("Invalid coordinates", "Enter ordered integer coordinates.", parent=self.window)
            return
        self.on_stage(self.key, value)
        self.window.destroy()

    def reset(self):
        self.fill(self.boxes[self.key])


class Editor:
    def __init__(self, window, report, reader=None, game=None):
        self.window = window
        self.report = report
        self.reader = reader
        self.game = game
        self.pose_source = None
        self.pose_image = None
        self.hits = {identity(hit): hit for hit in report["hits"]}
        self.spawn_sources = {}
        for spawn in report.get("spawnEvidence", []):
            child = spawn.get("zeroBasedChildCandidate")
            if child:
                self.spawn_sources.setdefault(entity_key(child), set()).add(spawn["state"])
        self.edits = {}
        self.imported = {}
        self.reactions = {}
        self.imported_reactions = {}
        self.box_edits = {}
        # state key -> (follow-up target, cases) staged here, or raw imported
        # (contactEdits, transitionInserts) kept as they were.
        self.hitgrabs = {}
        self.imported_grabs = {}
        # hit key -> {property: value}, or raw imported (fieldEdits, scriptEdits)
        self.props = {}
        self.imported_props = {}
        self.grab_source = None
        self.boxes = dict(item for hit in self.hits.values() for item in geometry(hit))
        self.rows = []
        self.active = None
        window.title(f"SkugPatcher — {report['character']}")
        window.geometry("860x700" if game else "860x560")
        layout = ttk.Frame(window, padding=12)
        layout.pack(fill="both", expand=True)
        ttk.Label(layout, text="Search move, entity or candidate spawning move").pack(anchor="w")
        self.query = tk.StringVar()
        search_row = ttk.Frame(layout)
        search_row.pack(fill="x", pady=(2, 8))
        search = ttk.Entry(search_row, textvariable=self.query)
        search.pack(side="left", fill="x", expand=True)
        ttk.Label(search_row, text="Show").pack(side="left", padx=(8, 4))
        self.hit_filter = ttk.Combobox(search_row, state="readonly", width=24, values=(
            "All hits", "Fighter hits", "Projectile and helper hits", "Editable reactions", "Attack boxes",
        ))
        self.hit_filter.current(0)
        self.hit_filter.pack(side="right")
        self.hit_filter.bind("<<ComboboxSelected>>", self.refresh)
        search.focus_set()
        search.bind("<Down>", self.focus_hits)
        self.moves = ttk.Treeview(layout, columns=("entity", "move", "frame", "value", "reaction", "other"),
                                  show="headings")
        for name, label, width in (
            ("entity", "Entity", 140), ("move", "Move state", 170),
            ("frame", "Frame / part", 80), ("value", "Hitstun (word / script)", 150),
            ("reaction", "Reaction", 200), ("other", "Other edits", 150),
        ):
            self.moves.heading(name, text=label)
            self.moves.column(name, width=width)
        self.moves.pack(fill="both", expand=True)
        self.moves.bind("<<TreeviewSelect>>", self.select)
        self.query.trace_add("write", self.refresh)
        self.timeline = tk.Canvas(layout, height=62, background="#20232a", highlightthickness=0)
        self.marker_rows = {}
        self.timeline.pack(fill="x", pady=8)
        self.timeline.bind("<Configure>", lambda _: self.draw())
        self.timeline.bind("<Button-1>", self.select_marker)
        preview = ttk.Frame(layout)
        preview.pack(fill="x", pady=(0, 8))
        if self.game is not None:
            self.pose_label = ttk.Label(preview, text="Select a hit for a body pose preview.", anchor="center")
            self.pose_label.pack(side="left", fill="x", expand=True)
        self.attack_preview = tk.Canvas(preview, width=300, height=125, background="#20232a", highlightthickness=0)
        self.attack_preview.pack(side="right" if self.game is not None else "left", fill="x", expand=True)
        self.attack_preview.bind("<Configure>", lambda _: self.draw_attack_preview())
        form = ttk.Frame(layout)
        form.pack(fill="x")
        ttk.Label(form, text="Hitstun").pack(side="left")
        self.value = tk.StringVar()
        value_entry = ttk.Entry(form, textvariable=self.value, width=10)
        value_entry.pack(side="left", padx=8)
        value_entry.bind("<Return>", lambda _: self.set_value())
        ttk.Button(form, text="Stage value", command=self.set_value).pack(side="left")
        ttk.Button(form, text="Reset selected hit", command=self.reset).pack(side="left", padx=8)
        ttk.Button(form, text="Export patch", command=self.export_patch).pack(side="right")
        ttk.Button(form, text="Import patch", command=self.import_patch).pack(side="right", padx=8)
        reaction_form = ttk.Frame(layout)
        reaction_form.pack(fill="x", pady=(8, 0))
        self.reaction_choices = {}
        self.reaction_options = [stun_model.reaction_label(v) for v in stun_model.REACTIONS]
        for slot, text in ((1, "Reaction on grounded opponent"), (0, "on airborne opponent")):
            ttk.Label(reaction_form, text=text).pack(side="left", padx=(0 if slot else 8, 4))
            choice = ttk.Combobox(reaction_form, state="disabled", values=self.reaction_options, width=22)
            choice.pack(side="left")
            self.reaction_choices[slot] = choice
        ttk.Button(reaction_form, text="Stage reaction", command=self.set_reaction).pack(side="right")
        grab_form = ttk.Frame(layout)
        grab_form.pack(fill="x", pady=(8, 0))
        ttk.Label(grab_form, text="Hitgrab into").pack(side="left")
        self.grab_choice = ttk.Combobox(grab_form, state="disabled", width=26)
        self.grab_choice.pack(side="left", padx=4)
        self.grab_cases = {}
        for case, text in (("grounded", "grounded opponent"), ("airborne", "airborne opponent")):
            variable = tk.BooleanVar(value=case == "grounded")
            ttk.Checkbutton(grab_form, text=text, variable=variable).pack(side="left", padx=4)
            self.grab_cases[case] = variable
        ttk.Button(grab_form, text="Stage hitgrab", command=self.set_hitgrab).pack(side="right")
        prop_form = ttk.Frame(layout)
        prop_form.pack(fill="x", pady=(8, 0))
        ttk.Label(prop_form, text="Property").pack(side="left")
        self.prop_keys = list(props_model.PROPERTIES)
        self.prop_choice = ttk.Combobox(prop_form, state="readonly", width=34,
                                        values=[props_model.label(k) for k in self.prop_keys])
        self.prop_choice.current(0)
        self.prop_choice.pack(side="left", padx=4)
        self.prop_choice.bind("<<ComboboxSelected>>", lambda _: self.show_property())
        self.prop_value = tk.StringVar()
        prop_entry = ttk.Entry(prop_form, textvariable=self.prop_value, width=10)
        prop_entry.pack(side="left", padx=4)
        prop_entry.bind("<Return>", lambda _: self.set_property())
        self.prop_stock = tk.StringVar()
        ttk.Label(prop_form, textvariable=self.prop_stock).pack(side="left", padx=4)
        ttk.Button(prop_form, text="Stage property", command=self.set_property).pack(side="right")
        self.status = tk.StringVar(value="Select a hit to see its authored stun and reaction values.")
        actions = ttk.Frame(layout)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Button(actions, text="Edit selected hit geometry", command=self.edit_geometry).pack(side="left")
        ttk.Button(actions, text="Save to autoload profile…", command=self.save_profile).pack(side="left", padx=8)
        if self.game is not None:
            self.archive_button = ttk.Button(actions, text="Create test archive…", command=self.create_archive)
            self.archive_button.pack(side="right")
        ttk.Label(layout, textvariable=self.status).pack(anchor="w", pady=(8, 0))
        self.refresh()

    def refresh(self, *_):
        old = self.active
        query = self.query.get().strip().casefold()
        show = self.hit_filter.get()
        self.moves.delete(*self.moves.get_children())
        self.rows = []
        for key, hit in self.hits.items():
            if ((show == "Fighter hits" and hit["entityPath"])
                    or (show == "Projectile and helper hits" and not hit["entityPath"])
                    or (show == "Editable reactions" and not stun_model.reaction_slots(hit))
                    or (show == "Attack boxes" and not any(box[1] == 0 for box, _ in geometry(hit)))):
                continue
            entity = entity_label(hit["entityPath"])
            child_label = hit.get("childLabel", "")
            sources = " ".join(self.spawn_sources.get(entity_key(hit["entityPath"]), ()))
            searchable = f"{entity} {child_label} {hit['state']} {sources}".casefold()
            if any(word not in searchable for word in query.split()):
                continue
            frame = "Tick handler" if hit["frame"] is None else str(hit["frame"])
            candidate = stun_model.describe(hit)
            shown = f"{candidate} → {self.edits[key]}" if key in self.edits else candidate
            if key in self.imported:
                shown += " (imported as is)"
            reaction = stun_model.describe_reactions(hit) or "not editable"
            if key in self.reactions:
                staged = ", ".join(f"{stun_model.SLOT_NAMES[s]} → {stun_model.REACTIONS[v][0]}"
                                   for s, v in sorted(self.reactions[key].items()))
                reaction = f"{reaction} ⇒ {staged}"
            if key in self.imported_reactions:
                reaction += " (imported as is)"
            grab = self.hitgrabs.get(state_key(hit))
            if grab:
                reaction += f" ⇒ hitgrab → {grab[0]}"
            elif state_key(hit) in self.imported_grabs:
                reaction += " ⇒ contact/hitgrab edits (imported as is)"
            other = ", ".join(f"{props_model.PROPERTIES[k][0]} {v:g}"
                              for k, v in self.props.get(key, {}).items())
            if key in self.imported_props:
                other = "edits (imported as is)"
            self.moves.insert("", "end", iid=str(len(self.rows)),
                              values=(f"{child_label} · {entity}" if child_label else entity,
                                      hit["state"], f"{frame} / {hit['part']}", shown, reaction, other))
            self.rows.append(key)
        if self.rows:
            row = str(self.rows.index(old) if old in self.rows else 0)
            self.moves.selection_set(row)
            self.moves.focus(row)
        self.select()

    def focus_hits(self, _):
        if self.rows:
            self.moves.focus_set()
        return "break"

    def select(self, *_):
        rows = self.moves.selection()
        self.active = self.rows[int(rows[0])] if rows else None
        if self.active:
            hit = self.hits[self.active]
            stock = stun_model.stock_value(hit)
            self.value.set(self.edits.get(self.active, hit["authoredFields"]["stunCandidate"] if stock is None else stock))
            constants, other = stun_model.stun_writes(hit)
            if constants:
                self.status.set("This hit's script also sets hitstun. Staging changes every value.")
            if other:
                self.status.set("This hit also computes hitstun in its script; the editor cannot change that part.")
            slots = stun_model.reaction_slots(hit)
            for slot, choice in self.reaction_choices.items():
                items = slots.get(slot)
                if not items:
                    choice.set("")
                    choice.state(["disabled"])
                    continue
                choice.state(["!disabled", "readonly"])
                value = self.reactions.get(self.active, {}).get(
                    slot, int(stun_model.bits_float(items[0]["leftBits"])))
                choice.set(stun_model.reaction_label(value))
            targets = self.grab_targets(hit)
            if targets:
                self.grab_choice.configure(values=targets)
                self.grab_choice.state(["!disabled", "readonly"])
                staged = self.hitgrabs.get(state_key(hit))
                prefix = "j." if hit["state"].startswith("j.") else "s."
                preferred = sorted(targets, key=lambda t: (not t.startswith(prefix), "Back" in t, t))
                self.grab_choice.set(staged[0] if staged else preferred[0])
            else:
                self.grab_choice.set("")
                self.grab_choice.state(["disabled"])
        else:
            self.value.set("")
            for choice in self.reaction_choices.values():
                choice.set("")
                choice.state(["disabled"])
            self.grab_choice.set("")
            self.grab_choice.state(["disabled"])
        self.show_property()
        self.draw()
        self.draw_attack_preview()
        if self.game is not None:
            self.draw_pose()

    def draw_pose(self):
        self.pose_image = None
        if self.active is None:
            self.pose_label.configure(image="", text="Select a hit for a body pose preview.")
            return
        try:
            if self.pose_source is None:
                self.pose_source = PosePreview(
                    self.reader, self.game / "data01", self.report["character"], self.report["foitSha256"],
                )
            hit = self.hits[self.active]
            pose = self.pose_source.picture(self.pose_source.body_ref(hit))
            if pose is not None:
                self.pose_image = tk.PhotoImage(master=self.window, data=pose, format="PPM")
        except (OSError, ValueError, tk.TclError):
            pass
        self.pose_label.configure(
            image=self.pose_image or "", compound="top",
            text="Authored body pose" if self.pose_image else "Body pose unavailable for this hit.",
        )

    def draw_attack_preview(self):
        canvas = self.attack_preview
        canvas.delete("all")
        hit = self.hits.get(self.active, {})
        boxes = [(coords, self.box_edits.get(key, coords))
                 for key, coords in geometry(hit) if key[1] == 0]
        if not boxes:
            canvas.create_text(10, 11, anchor="w", fill="white", text="No attack boxes for this hit")
            return
        canvas.create_text(10, 11, anchor="w", fill="white", text="Attack boxes · gold shows staged edits")
        bounds = [rectangle for pair in boxes for rectangle in pair]
        left = min(box[2] for box in bounds)
        top = min(box[0] for box in bounds)
        width = max(box[3] for box in bounds) - left
        height = max(box[1] for box in bounds) - top
        scale = min(max(1, canvas.winfo_width() - 20) / max(1, width), 84 / max(1, height))
        for stock, staged in boxes:
            for box in (stock, staged) if stock != staged else (stock,):
                y1, y2, x1, x2 = box
                canvas.create_rectangle(10 + (x1 - left) * scale, 27 + (y1 - top) * scale,
                                        10 + (x2 - left) * scale, 27 + (y2 - top) * scale,
                                        outline="#ffd166" if box != stock else "white",
                                        dash=(4, 3) if box == stock and stock != staged else ())

    def draw(self):
        self.timeline.delete("all")
        self.marker_rows.clear()
        if not self.active:
            self.timeline.create_text(12, 30, anchor="w", fill="white", text="Select a move to see its hit markers.")
            return
        current = self.hits[self.active]
        frame_rows = {}
        for row, key in enumerate(self.rows):
            hit = self.hits[key]
            if (hit["stateId"] == current["stateId"] and hit["entityPath"] == current["entityPath"]
                    and hit["frame"] is not None):
                frame_rows.setdefault(hit["frame"], []).append(str(row))
        right = max(42, self.timeline.winfo_width() - 24)
        self.timeline.create_text(12, 12, anchor="w", fill="white",
                                  text="Authored hit frames · click a marker to select")
        self.timeline.create_line(18, 36, right, 36, fill="#bfc5d1")
        final_frame = max(frame_rows, default=0)
        for frame, rows in sorted(frame_rows.items()):
            x = 18 + (right - 18) * frame / max(1, final_frame)
            selected = current["frame"] == frame
            tag = f"frame-{frame}"
            self.marker_rows[tag] = rows
            self.timeline.create_line(x, 26, x, 44, width=5 if selected else 3,
                                      fill="#ffd166" if selected else "white", tags=(tag,))
            if selected or frame in (min(frame_rows), final_frame):
                self.timeline.create_text(x, 52, text=str(frame), fill="white", tags=(tag,))
        if current["frame"] is None:
            self.timeline.create_text(18, 51, text="Selected hit belongs to a tick handler",
                                      anchor="w", fill="white")

    def select_marker(self, _):
        rows = next((self.marker_rows[tag] for tag in self.timeline.gettags("current")
                     if tag in self.marker_rows), None)
        if not rows:
            return
        selection = self.moves.selection()
        index = rows.index(selection[0]) + 1 if selection and selection[0] in rows else 0
        row = rows[index % len(rows)]
        self.moves.selection_set(row)
        self.moves.focus(row)
        self.moves.see(row)
        self.moves.focus_set()

    def set_value(self):
        if self.active is None:
            return
        try:
            value = int(self.value.get(), 10)
            if not 0 <= value <= 65535:
                raise ValueError
        except ValueError:
            self.status.set("Enter a whole number between 0 and 65535.")
            return
        self.imported.pop(self.active, None)
        hit = self.hits[self.active]
        if stun_model.patch_entries(hit, selector(hit), value) == ([], []):
            self.edits.pop(self.active, None)
        else:
            self.edits[self.active] = value
        self.refresh()
        self.status.set(f"{len(self.edits)} staged edits. Export to save them.")

    def has_edits(self):
        return bool(self.edits or self.box_edits or self.reactions or self.hitgrabs or self.imported_grabs
                    or self.props or self.imported_props)

    def show_property(self):
        if self.active is None:
            self.prop_value.set("")
            self.prop_stock.set("")
            return
        hit = self.hits[self.active]
        key = self.prop_keys[self.prop_choice.current()]
        stock = props_model.stock_value(hit, key)
        staged = self.props.get(self.active, {}).get(key)
        self.prop_value.set("" if staged is None and stock is None else f"{staged if staged is not None else stock:g}")
        self.prop_stock.set(f"stock: {props_model.describe(hit, key)}")

    def set_property(self):
        if self.active is None:
            return
        hit = self.hits[self.active]
        key = self.prop_keys[self.prop_choice.current()]
        try:
            value = float(self.prop_value.get())
            if value != value or abs(value) == float("inf"):
                raise ValueError("Enter a number.")
            fields, scripts = props_model.entries(hit, selector(hit), key, value)
        except ValueError as error:
            self.status.set(str(error) if str(error) else "Enter a number.")
            return
        self.imported_props.pop(self.active, None)
        staged = self.props.setdefault(self.active, {})
        if fields or scripts:
            staged[key] = value
        else:
            staged.pop(key, None)
        if not staged:
            self.props.pop(self.active)
        self.refresh()
        self.status.set(f"{props_model.label(key)} staged for {hit['state']}.")

    def load_grab_source(self):
        """FOIT bytes and grab follow-ups; needs the game folder."""
        if self.grab_source is None and self.game is not None and self.reader is not None:
            character = self.report["character"]
            foit = self.reader.first_asset(self.game / "data01", ["characters-foits.gfs",
                                           "characters-foits-retail.gfs"], f"characters/{character}.foit")
            art = self.reader.first_asset(self.game / "data01", ["characters-art.gfs",
                                          "characters-art-retail.gfs"], f"characters/{character}.art")
            if hashlib.sha256(foit).hexdigest() != self.report["foitSha256"]:
                raise ValueError("The game's character data differs from this report.")
            follow_ups, _ = hitgrab_model.follow_ups(self.reader, foit, len(art), list(self.hits.values()))
            self.grab_source = (foit, len(art), follow_ups)
        return self.grab_source

    def grab_targets(self, hit):
        try:
            source = self.load_grab_source()
        except (OSError, ValueError):
            return []
        if source is None:
            return []
        return sorted(source[2].get(entity_key(hit["entityPath"]), {}))

    def state_hits(self, hit):
        return [item for item in self.hits.values()
                if item["entityPath"] == hit["entityPath"] and item["stateId"] == hit["stateId"]]

    def grab_entries(self, key):
        if key in self.imported_grabs:
            return self.imported_grabs[key]
        target, cases = self.hitgrabs[key]
        foit, art_size, follow_ups = self.load_grab_source()
        hit = next(item for item in self.hits.values() if state_key(item) == key)
        follow_up = follow_ups[entity_key(hit["entityPath"])][target]
        return hitgrab_model.hitgrab_patch(self.reader, foit, art_size, self.state_hits(hit), follow_up, cases)

    def set_hitgrab(self):
        if self.active is None:
            self.status.set("Select a hit to stage a hitgrab.")
            return
        if self.grab_choice.instate(["disabled"]):
            if self.game is None:
                self.status.set("Open the character from a game folder to find its throw follow-ups.")
            else:
                self.status.set("No supported throw follow-up was found in the selected hit's entity table.")
            return
        hit = self.hits[self.active]
        cases = [case for case, variable in self.grab_cases.items() if variable.get()]
        key = state_key(hit)
        previous = self.hitgrabs.get(key), self.imported_grabs.pop(key, None)
        self.hitgrabs[key] = (self.grab_choice.get(), cases)
        try:
            contacts, inserts = self.grab_entries(key)
        except (OSError, ValueError) as error:
            self.hitgrabs.pop(key)
            if previous[0]:
                self.hitgrabs[key] = previous[0]
            if previous[1]:
                self.imported_grabs[key] = previous[1]
            self.status.set(str(error))
            return
        self.refresh()
        self.status.set(f"Hitgrab staged: {len(contacts)} contact codes, "
                        f"{len(inserts)} inserted follow-up. Verified in game for Filia s.RH only.")

    def set_reaction(self):
        if self.active is None:
            return
        hit = self.hits[self.active]
        staged = {}
        for slot, choice in self.reaction_choices.items():
            if choice.instate(["disabled"]) or choice.current() < 0:
                continue
            value = list(stun_model.REACTIONS)[choice.current()]
            if stun_model.reaction_entries(hit, selector(hit), slot, value):
                staged[slot] = value
        self.imported_reactions.pop(self.active, None)
        if staged:
            self.reactions[self.active] = staged
        else:
            self.reactions.pop(self.active, None)
        self.refresh()
        self.status.set("Reaction staged. Only constants the move already sets are changed.")

    def reset(self):
        self.edits.pop(self.active, None)
        self.imported.pop(self.active, None)
        self.reactions.pop(self.active, None)
        self.imported_reactions.pop(self.active, None)
        if self.active is not None:
            self.props.pop(self.active, None)
            self.imported_props.pop(self.active, None)
            self.hitgrabs.pop(state_key(self.hits[self.active]), None)
            self.imported_grabs.pop(state_key(self.hits[self.active]), None)
        self.refresh()
        self.status.set(f"{len(self.edits)} staged edits.")

    def edit_geometry(self):
        if self.active is None:
            self.status.set("Select a hit with sprite geometry.")
            return
        boxes = dict(geometry(self.hits[self.active]))
        if not boxes:
            self.status.set("No explicit sprite geometry was found for this hit.")
            return
        sprites = {sprite for sprite, _, _ in boxes}
        uses = {sprite: set() for sprite in sprites}
        for hit in self.hits.values():
            label = f"{entity_label(hit['entityPath'])} · {hit['state']}"
            for geometry_entry in hit.get("spriteGeometry", []):
                sprite = geometry_entry["sprite"]
                if sprite in uses:
                    uses[sprite].add(label)
        GeometryDialog(self.window, boxes, self.box_edits,
                       {sprite: sorted(labels) for sprite, labels in uses.items()}, self.stage_box)

    def stage_box(self, key, value):
        if value == self.boxes[key]:
            self.box_edits.pop(key, None)
        else:
            self.box_edits[key] = value
        self.draw_attack_preview()
        self.status.set(f"{len(self.box_edits)} shared sprite box edits staged.")

    def patch_document(self):
        edits, scripts = [], []
        for key, value in self.edits.items():
            hit = self.hits[key]
            if key in self.imported:
                words, assignments = self.imported[key]
            else:
                words, assignments = stun_model.patch_entries(hit, selector(hit), value)
            edits += words
            scripts += assignments
        for key, slots in self.reactions.items():
            hit = self.hits[key]
            if key in self.imported_reactions:
                scripts += self.imported_reactions[key]
                continue
            for slot, value in sorted(slots.items()):
                scripts += stun_model.reaction_entries(hit, selector(hit), slot, value)
        patch = {"version": 1, "foitSha256": self.report["foitSha256"], "edits": edits}
        fields = []
        for key in sorted({*self.props, *self.imported_props}):
            if key in self.imported_props:
                fields += self.imported_props[key][0]
                scripts += self.imported_props[key][1]
                continue
            hit = self.hits[key]
            for prop, value in self.props[key].items():
                items = props_model.entries(hit, selector(hit), prop, value)
                fields += items[0]
                scripts += items[1]
        if scripts:
            patch["scriptEdits"] = scripts
        if fields:
            patch["fieldEdits"] = fields
        contacts, inserts = [], []
        for key in sorted({*self.hitgrabs, *self.imported_grabs}):
            items = self.grab_entries(key)
            contacts += items[0]
            inserts += items[1]
        if contacts:
            patch["contactEdits"] = contacts
        if inserts:
            patch["transitionInserts"] = inserts
        if self.box_edits:
            patch["boxEdits"] = [
                {"sprite": key[0], "group": key[1], "box": key[2], "scope": "shared-sprite",
                 "expected": self.boxes[key], "value": value}
                for key, value in self.box_edits.items()
            ]
        return patch

    def export_patch(self):
        if not self.has_edits():
            self.status.set("Stage an edit before exporting.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON patch", "*.json")])
        if not path:
            return
        try:
            write_patch(Path(path), self.patch_document())
        except OSError as error:
            messagebox.showerror("Export failed", str(error))
            return
        self.status.set(f"Exported {len(self.edits)} hitstun, {len(self.reactions)} reaction "
                        f"and {len(self.box_edits)} box edits.")

    def save_profile(self):
        if not self.has_edits():
            self.status.set("Stage an edit before saving to a profile.")
            return
        folder = filedialog.askdirectory(parent=self.window, title="Choose an autoload profile folder")
        if not folder:
            return
        character = self.report["character"]
        if (not isinstance(character, str) or not character.isascii()
                or not character.isalnum() or character.lower() != character):
            messagebox.showerror("Invalid character", "Use a report with a valid character asset name.",
                                 parent=self.window)
            return
        destination = Path(folder) / character / "editor.json"
        disabled = destination.with_name("editor.json.off")
        if not destination.exists() and disabled.is_file():
            destination = disabled
        if destination.exists() and not messagebox.askokcancel(
            "Replace profile edits", f"Replace the saved {character} editor patch in this profile?",
            parent=self.window,
        ):
            return
        try:
            destination.parent.mkdir(exist_ok=True)
            write_patch(destination, self.patch_document())
        except OSError as error:
            messagebox.showerror("Could not save profile", str(error), parent=self.window)
            return
        state = "disabled" if destination == disabled else "enabled"
        self.status.set(f"Saved {character}/{destination.name} as {state} in the selected profile.")

    def create_archive(self):
        if not self.has_edits():
            self.status.set("Stage an edit before creating an archive.")
            return
        path = filedialog.asksaveasfilename(
            parent=self.window, title="Create a new test archive",
            initialfile="characters-foits-test.gfs", defaultextension=".gfs",
            filetypes=[("Skullgirls archive", "*.gfs")],
        )
        if not path:
            return
        self.status.set("Creating test archive…")
        self.archive_button.state(["disabled"])
        self.window.update_idletasks()
        try:
            stage_selection(self.reader, self.game / "data01",
                            [(self.report["character"], self.patch_document())], Path(path), True)
        except (OSError, TypeError, ValueError) as error:
            self.status.set("Archive creation failed.")
            messagebox.showerror("Could not create archive", str(error), parent=self.window)
            return
        finally:
            self.archive_button.state(["!disabled"])
        self.status.set("Test archive created for an isolated runner.")

    def import_patch(self):
        path = filedialog.askopenfilename(filetypes=[("JSON patch", "*.json")])
        if not path:
            return
        try:
            patch = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            required = {"version", "foitSha256", "edits"}
            if (not isinstance(patch, dict) or not required <= patch.keys() <= required | {
                    "boxEdits", "scriptEdits", "contactEdits", "transitionInserts", "fieldEdits"}
                    or type(patch["version"]) is not int or patch["version"] != 1
                    or patch.get("foitSha256") != self.report["foitSha256"]):
                raise ValueError("This patch targets a different format or character data.")
            box_edits = patch.get("boxEdits", [])
            script_edits = patch.get("scriptEdits", [])
            contact_edits = patch.get("contactEdits", [])
            inserts = patch.get("transitionInserts", [])
            if (not all(isinstance(items, list) for items in (
                    patch["edits"], box_edits, script_edits, contact_edits, inserts))
                    or not (patch["edits"] or box_edits or script_edits or contact_edits or inserts
                            or patch.get("fieldEdits"))):
                raise ValueError("The patch must contain at least one edit.")
            # Grab contact codes and inserted follow-ups are kept exactly as
            # imported, grouped by move state; the stager validates them.
            grabs = {}
            for index, items in ((0, contact_edits), (1, inserts)):
                for item in items:
                    if (not isinstance(item, dict) or not isinstance(item.get("entityPath"), list)
                            or type(item.get("stateId")) is not int):
                        raise ValueError("The patch contains an invalid hitgrab entry.")
                    grabs.setdefault(state_key(item), ([], []))[index].append(item)
            grouped = {}
            props = {}
            if not isinstance(patch.get("fieldEdits", []), list):
                raise ValueError("The patch contains an invalid field edit.")
            for kind, items, fields in (
                (0, patch["edits"], {*SELECTOR, "expected", "value"}),
                (1, script_edits, {*SELECTOR, "slot", "expression", "destination", "expectedBits", "valueBits"}),
            ):
                for edit in items:
                    if not isinstance(edit, dict) or set(edit) != fields:
                        raise ValueError("The patch contains an invalid edit.")
                    key = identity(edit)
                    if key not in self.hits:
                        raise ValueError("A hit in this patch is missing from the report.")
                    bucket = kind
                    if kind == 1 and edit["destination"] == stun_model.REACTION_VARIABLE:
                        bucket = 2
                    elif kind == 1 and edit["destination"] in props_model.VARIABLES:
                        props.setdefault(key, ([], []))[1].append(edit)
                        continue
                    elif kind == 1 and edit["destination"] != stun_model.STUN_VARIABLE:
                        raise ValueError("The patch edits a script value this editor does not support.")
                    grouped.setdefault(key, ([], [], []))[bucket].append(edit)
            for edit in patch.get("fieldEdits", []):
                if not isinstance(edit, dict) or set(edit) != {*SELECTOR, "field", "expected", "value"}:
                    raise ValueError("The patch contains an invalid field edit.")
                key = identity(edit)
                if key not in self.hits:
                    raise ValueError("A hit in this patch is missing from the report.")
                props.setdefault(key, ([], []))[0].append(edit)
            edits, imported, reactions, imported_reactions = {}, {}, {}, {}
            for key, (words, assignments, reaction_edits) in grouped.items():
                hit = self.hits[key]
                if reaction_edits:
                    slots = stun_model.staged_reactions(hit, reaction_edits)
                    reactions[key] = slots
                    regenerated = [entry for slot, value in sorted(slots.items())
                                   for entry in stun_model.reaction_entries(hit, selector(hit), slot, value)]
                    if regenerated != reaction_edits:
                        imported_reactions[key] = reaction_edits
                if not (words or assignments):
                    continue
                hit = self.hits[key]
                if len(words) > 1 or len({(e["slot"], e["expression"]) for e in assignments}) != len(assignments):
                    raise ValueError(f"{hit['state']} appears twice in the patch.")
                value = stun_model.staged_value(hit, words, assignments)
                edits[key] = value
                if (words, assignments) != stun_model.patch_entries(hit, selector(hit), value):
                    imported[key] = (words, assignments)
            boxes = {}
            for edit in box_edits:
                if (not isinstance(edit, dict) or set(edit) != {
                        "sprite", "group", "box", "scope", "expected", "value"
                } or edit["scope"] != "shared-sprite"):
                    raise ValueError("The patch contains an invalid box edit.")
                key = tuple(edit[field] for field in ("sprite", "group", "box"))
                if (any(type(n) is not int for n in key) or key not in self.boxes or key in boxes
                        or edit["expected"] != self.boxes[key] or not valid_rectangle(edit["value"])):
                    raise ValueError("A box is missing, duplicated, or has invalid coordinates.")
                boxes[key] = edit["value"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            messagebox.showerror("Import failed", str(error))
            return
        if self.has_edits() and not messagebox.askokcancel(
                "Replace staged edits", "Replace current staged edits with this patch?"):
            return
        self.edits = edits
        self.imported = imported
        self.reactions = reactions
        self.imported_reactions = imported_reactions
        self.box_edits = boxes
        self.hitgrabs = {}
        self.imported_grabs = grabs
        self.props = {}
        self.imported_props = props
        self.refresh()
        self.status.set(f"Imported {len(edits)} hitstun, {len(reactions)} reaction, {len(boxes)} box "
                        f"and {len(grabs)} contact/hitgrab edits, {len(props)} hits with other edits.")


class ProfilePatches:
    def __init__(self, parent, folder, characters):
        self.folder = folder
        self.characters = characters
        self.window = tk.Toplevel(parent)
        self.window.title("Profile patches")
        panel = ttk.Frame(self.window, padding=12)
        panel.pack(fill="both", expand=True)
        self.list = ttk.Treeview(panel, columns=("patch", "state"), show="headings", selectmode="browse")
        self.list.heading("patch", text="Patch")
        self.list.heading("state", text="Status")
        self.list.column("patch", width=300)
        self.list.column("state", width=100)
        self.list.pack(fill="both", expand=True)
        self.list.bind("<Return>", lambda _: self.toggle())
        ttk.Button(panel, text="Enable or disable selected patch", command=self.toggle).pack(anchor="w", pady=(8, 0))
        self.status = tk.StringVar(value="Changes apply when you next refresh or launch the runner.")
        ttk.Label(panel, textvariable=self.status).pack(anchor="w", pady=(6, 0))
        self.refresh()

    def refresh(self, selected=None):
        self.paths = {}
        self.list.delete(*self.list.get_children())
        for character in sorted(self.characters):
            directory = self.folder / character
            if not directory.is_dir():
                continue
            for path in sorted(directory.iterdir()):
                name = path.name.casefold()
                if not path.is_file() or not name.endswith((".json", ".json.off")):
                    continue
                enabled = name.endswith(".json")
                row = self.list.insert("", "end", values=(
                    str(path.relative_to(self.folder)), "Enabled" if enabled else "Disabled",
                ))
                self.paths[row] = (path, enabled)
                if path == selected:
                    self.list.selection_set(row)
                    self.list.focus(row)

    def toggle(self):
        selection = self.list.selection()
        if not selection:
            self.status.set("Select a patch to enable or disable.")
            return
        path, enabled = self.paths[selection[0]]
        target = path.with_name(path.name + ".off") if enabled else path.with_suffix("")
        try:
            if target.exists():
                raise FileExistsError(f"{target.name} already exists.")
            path.rename(target)
            self.refresh(target)
        except OSError as error:
            self.status.set(str(error))
            return
        self.status.set(f"{'Disabled' if enabled else 'Enabled'} {target.name} for the next launch.")


class GameBrowser:
    def __init__(self, window, reader, game=None):
        self.window = window
        self.reader = reader
        self.windows = {}
        self.characters = dict(reader.PLAYABLE_CHARACTERS)
        window.title("SkugPatcher")
        panel = ttk.Frame(window, padding=12)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Skullgirls game folder").grid(row=0, column=0, sticky="w")
        self.game = tk.StringVar(value=str(game) if game else "")
        ttk.Entry(panel, textvariable=self.game, width=54).grid(row=1, column=0, sticky="ew")
        ttk.Button(panel, text="Browse…", command=self.choose_folder).grid(row=1, column=1, padx=8)
        ttk.Label(panel, text="Character").grid(row=2, column=0, pady=(10, 0), sticky="w")
        self.character = ttk.Combobox(panel, values=tuple(self.characters), state="readonly")
        self.character.grid(row=3, column=0, sticky="ew")
        self.character.current(0)
        self.character.bind("<Return>", lambda _: self.open_character())
        self.open_button = ttk.Button(panel, text="Open move editor", command=self.open_character)
        self.open_button.grid(row=3, column=1, padx=8)
        self.status = tk.StringVar()
        ttk.Label(panel, textvariable=self.status).grid(row=4, column=0, columnspan=2, pady=(8, 0), sticky="w")
        self.prepare_button = ttk.Button(panel, text="Prepare local runner from profile…", command=self.prepare_runner)
        self.prepare_button.grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.refresh_button = ttk.Button(panel, text="Refresh a closed local runner…",
                                         command=lambda: self.prepare_runner(reload_existing=True))
        self.refresh_button.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.launch_button = ttk.Button(panel, text="Refresh and launch local runner…",
                                        command=lambda: self.prepare_runner(reload_existing=True, launch=True))
        self.launch_button.grid(row=7, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(panel, text="Launch with saved profile…", command=self.launch_saved_profile).grid(
            row=8, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(panel, text="Manage profile patches…", command=self.manage_profile).grid(
            row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))
        panel.columnconfigure(0, weight=1)
        if game is not None:
            self.window.after_idle(self.open_character)

    def choose_folder(self):
        path = filedialog.askdirectory(parent=self.window)
        if path:
            self.game.set(path)

    def manage_profile(self):
        folder = filedialog.askdirectory(parent=self.window, title="Choose an autoload profile folder")
        if folder:
            ProfilePatches(self.window, Path(folder), self.characters.values())

    def launch_saved_profile(self):
        runner = filedialog.askdirectory(parent=self.window, title="Choose a closed prepared runner")
        if not runner:
            return
        destination = Path(runner)
        self.status.set("Applying saved profile…")
        self.window.update_idletasks()
        try:
            refresh_saved_profile(self.reader, destination)
            launch_runner(destination)
        except (OSError, ValueError, TypeError) as error:
            self.status.set("Could not launch the saved profile.")
            messagebox.showerror("Could not launch runner", str(error), parent=self.window)
            return
        self.status.set(f"Launched local runner: {destination.name}")

    def prepare_runner(self, reload_existing=False, *, launch=False):
        game = self.game.get().strip()
        if not game:
            self.status.set("Choose your SkullLoader game folder.")
            return
        profile = filedialog.askdirectory(parent=self.window, title="Choose the enabled profile")
        if not profile:
            return
        if reload_existing:
            runner = filedialog.askdirectory(parent=self.window, title="Choose a prepared runner with the game closed")
            if not runner:
                return
            destination = Path(runner)
        else:
            parent = filedialog.askdirectory(parent=self.window, title="Choose a parent folder for the new runner")
            if not parent:
                return
            name = simpledialog.askstring("New runner", "Runner folder name", initialvalue="skug-local",
                                          parent=self.window)
            if not name:
                return
            if not name.isascii() or not name.replace("-", "").replace("_", "").isalnum():
                self.status.set("Use letters, numbers, hyphens or underscores for the runner folder.")
                return
            destination = Path(parent) / name
        self.prepare_button.state(["disabled"])
        self.refresh_button.state(["disabled"])
        self.launch_button.state(["disabled"])
        self.status.set("Preparing the local runner…")
        self.window.update_idletasks()
        try:
            operation = refresh if reload_existing else prepare
            operation(self.reader, Path(game), Path(profile), destination)
        except (OSError, ValueError, TypeError) as error:
            self.status.set("Runner preparation failed.")
            messagebox.showerror("Could not prepare runner", str(error), parent=self.window)
            return
        finally:
            self.prepare_button.state(["!disabled"])
            self.refresh_button.state(["!disabled"])
            self.launch_button.state(["!disabled"])
        self.status.set(f"Local runner ready: {destination.name}")
        if launch:
            try:
                launch_runner(destination)
            except (OSError, ValueError) as error:
                messagebox.showerror("Could not launch runner", str(error), parent=self.window)
                return
            self.status.set(f"Launched local runner: {destination.name}")
            return
        messagebox.showinfo("Local runner prepared", f"Open SkullGirls.exe for offline testing in:\n{destination}",
                            parent=self.window)

    def open_character(self):
        raw_path = self.game.get().strip()
        if not raw_path:
            self.status.set("Choose your Skullgirls game folder.")
            return
        game = Path(raw_path).resolve()
        character = self.characters[self.character.get()]
        key = (game, character)
        existing = self.windows.get(key)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_set()
            return
        self.status.set(f"Reading {self.character.get()} moves…")
        self.open_button.state(["disabled"])
        self.window.update_idletasks()
        try:
            report = discover(self.reader, game, character, None, True, True)
        except (OSError, TypeError, ValueError) as error:
            self.status.set("Could not read this character.")
            messagebox.showerror("Could not open moves", str(error), parent=self.window)
            return
        finally:
            self.open_button.state(["!disabled"])
        child = tk.Toplevel(self.window)
        self.windows[key] = child
        Editor(child, report, self.reader, game)
        child.focus_set()
        self.status.set(f"Opened {self.character.get()} with {len(report['hits'])} authored hit records.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", nargs="?", type=Path, help="Optional JSON from discover_hits.py")
    parser.add_argument("--game", type=Path, help="Preselect a Skullgirls installation")
    parser.add_argument("--launch-runner", type=Path, metavar="DIRECTORY",
                        help="Apply a prepared runner's saved profile and launch Skullgirls")
    parser.add_argument("--reader", type=Path, default=default_reader())
    args = parser.parse_args()
    if args.launch_runner is not None:
        if args.report or args.game:
            parser.error("--launch-runner cannot be combined with a report or --game")
        try:
            refresh_saved_profile(load_reader(args.reader), args.launch_runner)
            launch_runner(args.launch_runner)
        except (OSError, ValueError, TypeError) as error:
            parser.exit(1, f"Could not launch the saved profile: {error}\n")
        return
    if args.report and args.game:
        parser.error("Choose either a discovery report or a game directory")
    try:
        report = json.loads(args.report.read_text(encoding="utf-8-sig")) if args.report else None
        reader = load_reader(args.reader) if args.report is None else None
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.report and (not isinstance(report, dict) or report.get("format") != "skug-authored-hit-evidence"
                        or report.get("version") != 1):
        parser.error("Expected a version 1 authored hit evidence report")
    try:
        window = tk.Tk()
    except tk.TclError as error:
        parser.exit(1, f"Could not start the editor. Use Python with working Tcl/Tk. {error}\n")
    if args.report:
        Editor(window, report)
    else:
        GameBrowser(window, reader, args.game)
    window.mainloop()


if __name__ == "__main__":
    main()
