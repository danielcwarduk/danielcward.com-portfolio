"""Review camera JPEGs and save their public gallery entries."""
import json
import tkinter as tk
from concurrent.futures import Future
from threading import Thread

from photo_suggestions import MODEL, suggest, warm_model
from datetime import date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp
from tkinter import messagebox, ttk

from PIL import Image, ImageOps, ImageTk
from photo_assets import make_thumbnail

ROOT = Path(__file__).resolve().parents[1]
INBOX = ROOT / "photos-inbox"
GALLERY = ROOT / "src/data/gallery.json"
OUTPUT = ROOT / "public/photos"
THUMBNAILS = OUTPUT / "thumbs"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    pending = path.with_suffix(".json.tmp")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def tag_list(value):
    """Return a clean list while accepting older single-string gallery values."""
    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return list(dict.fromkeys(item.strip() for item in values if isinstance(item, str) and item.strip()))


def selected_tags(widget):
    return [widget.get(index) for index in widget.curselection()]


def set_selected_tags(widget, values):
    selected = set(tag_list(values))
    widget.selection_clear(0, tk.END)
    for index, value in enumerate(widget.get(0, tk.END)):
        if value in selected:
            widget.selection_set(index)


def trash_photo(photo):
    """Keep the files and their catalog record together for recovery."""
    entries = read_json(GALLERY)
    record = next((p for p in entries if p["id"] == photo.stem), None)
    trash = INBOX / ".trash"
    trash.mkdir(exist_ok=True)
    folder = Path(mkdtemp(prefix=photo.stem + "-", dir=trash))
    sources = [p for p in INBOX.iterdir() if p.is_file() and
               p.stem == photo.stem and p.suffix.lower() in {".jpg", ".jpeg"}]
    if record:
        sources.extend(source for source in (
            OUTPUT / (photo.stem + ".jpg"),
            THUMBNAILS / (photo.stem + ".jpg"),
        ) if source.is_file())
    moved = []
    try:
        if record:
            write_json(folder / "gallery-entry.json", {"position": entries.index(record), "photo": record})
        for source in sources:
            if source.is_relative_to(OUTPUT):
                dest = folder / "public" / source.relative_to(OUTPUT)
            else:
                dest = folder / "original" / source.name
            dest.parent.mkdir(exist_ok=True)
            source.rename(dest)
            moved.append((dest, source))
        if record:
            write_json(GALLERY, [p for p in entries if p["id"] != photo.stem])
    except OSError:
        for dest, source in reversed(moved):
            dest.rename(source)
        raise
    return folder


def capture_date(image):
    exif = image.getexif()
    original = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x9003)
    try:
        return datetime.strptime(original, "%Y:%m:%d %H:%M:%S").date().isoformat()
    except (TypeError, ValueError):
        return ""


def save_photo(path, fields):
    fields["category1"] = tag_list(fields.get("category1"))
    fields["category2"] = tag_list(fields.get("category2"))
    if not all(fields[key] for key in ("title", "category1", "category2", "description")):
        raise ValueError("Enter a title, at least one main tag, one subject tag and a description.")
    taxonomy = read_json(ROOT / "src/data/categories.json")
    allowed_main = set(taxonomy["main"])
    if not set(fields["category1"]).issubset(allowed_main):
        raise ValueError("Choose main tags from the approved list.")
    allowed_subjects = {subject for main in fields["category1"] for subject in taxonomy["subject"].get(main, [])}
    if not set(fields["category2"]).issubset(allowed_subjects):
        raise ValueError("Choose subject tags that fit at least one selected main tag.")
    if fields["date"]:
        try:
            fields["date"] = date.fromisoformat(fields["date"]).isoformat()
        except ValueError:
            raise ValueError("Use YYYY-MM-DD for the capture date, or leave it blank.") from None
    else:
        del fields["date"]
    if not fields["alt"]:
        fields["alt"] = fields["description"]

    entries = read_json(GALLERY)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    target = OUTPUT / (path.stem + ".jpg")
    index = next((i for i, item in enumerate(entries) if item["id"] == path.stem), len(entries))
    entry = entries[index].copy() if index < len(entries) else {"id": path.stem}
    if path == target:
        with Image.open(target) as image:
            width, height = image.size
    else:
        with Image.open(path) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            image.save(target.with_suffix(".tmp"), "JPEG", quality=83, optimize=True)
            width, height = image.size
        target.with_suffix(".tmp").replace(target)
    make_thumbnail(target, THUMBNAILS / target.name)
    entry.pop("date", None)
    entry.update(width=width, height=height, **fields)
    entries[index:index + 1] = [entry]
    pending = GALLERY.with_suffix(".json.tmp")
    pending.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(GALLERY)
    return entry


def restore_photo(folder):
    moves = []
    for name, destination in (("original", INBOX), ("public", OUTPUT)):
        for source in (folder / name).rglob("*"):
            if not source.is_file():
                continue
            target = destination / source.relative_to(folder / name)
            if target.exists():
                raise ValueError(f"{target.name} already exists. Restore cancelled.")
            moves.append((source, target))
    metadata = folder / "gallery-entry.json"
    entries = read_json(GALLERY)
    if metadata.exists():
        record = read_json(metadata)
        entry = record["photo"]
        if any(p["id"] == entry["id"] for p in entries):
            raise ValueError("This gallery ID is already in use.")
        entries.insert(record["position"], entry)
    restored = []
    try:
        for source, target in moves:
            source.rename(target)
            restored.append((target, source))
        if metadata.exists():
            write_json(GALLERY, entries)
    except OSError:
        for target, source in reversed(restored):
            target.rename(source)
        raise


class Editor:
    def __init__(self, root):
        self.files = []
        self.saved = {}
        self.current = None
        self.active = None
        self.drafts = {}
        self.suggesting = False
        self.model_ready = False
        self.auto_timer = None
        self.requested = set()
        self.deleted = []
        self.pick_file = INBOX / ".picks.json"
        self.picks = set(read_json(self.pick_file)) if self.pick_file.exists() else set()
        root.title("Photography · Photo editor")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        left = ttk.Frame(root, padding=12)
        left.grid(row=0, column=0, sticky="nsew")
        self.query = tk.StringVar()
        self.only_picks = tk.BooleanVar()
        filters = ttk.Frame(left)
        filters.pack(fill="x")
        ttk.Label(filters, text="Search").pack(side="left")
        ttk.Entry(filters, textvariable=self.query).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Checkbutton(filters, text="Picks only", variable=self.only_picks, command=self.refresh).pack(side="left")
        self.preview = ttk.Label(left, anchor="center", takefocus=True)
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Button-1>", lambda _: self.preview.focus_set())
        controls = ttk.Frame(left)
        controls.pack()
        ttk.Button(controls, text="← Previous", command=lambda: self.step(-1)).pack(side="left")
        ttk.Button(controls, text="Next →", command=lambda: self.step(1)).pack(side="left")
        self.pick_button = ttk.Button(controls, text="Mark pick", command=self.toggle_pick)
        self.pick_button.pack(side="left")
        self.trash_button = ttk.Button(controls, text="Delete photo…", command=self.delete)
        self.trash_button.pack(side="left")
        self.undo_button = ttk.Button(controls, text="Undo delete", command=self.undo_delete, state="disabled")
        self.undo_button.pack(side="left")
        for key, delta in (("Left", -1), ("Right", 1)):
            root.bind("<" + key + ">", lambda event, d=delta: self.shortcut(event, lambda: self.step(d)))
        root.bind("<Delete>", lambda event: self.shortcut(event, self.delete))
        root.bind("<BackSpace>", lambda event: self.shortcut(event, self.delete))
        panel = ttk.Frame(root, padding=12)
        panel.grid(row=0, column=1, sticky="ns")
        self.mode = tk.StringVar(value="Needs setup")
        toolbar = ttk.Frame(panel)
        toolbar.pack(fill="x", pady=(0, 8))
        for name in ("Needs setup", "Edit gallery"):
            ttk.Radiobutton(toolbar, text=name, value=name, variable=self.mode,
                            command=self.refresh).pack(side="left")
        ttk.Button(toolbar, text="Refresh", command=self.refresh).pack(side="right")
        self.count = ttk.Label(panel)
        self.count.pack(anchor="w")
        self.picker = ttk.Combobox(panel, state="readonly", width=32)
        self.picker.pack(fill="x")
        self.picker.bind("<<ComboboxSelected>>", lambda _: self.load(self.picker.current()))
        self.title = self.field_with_regenerate(panel, "Title", "title")
        self.date = self.field(panel, "Capture date (YYYY-MM-DD)")
        ttk.Label(panel, text="Description").pack(anchor="w", pady=(10, 2))
        description_row = ttk.Frame(panel); description_row.pack(fill="x")
        self.description = tk.Text(description_row, width=32, height=5, wrap="word")
        self.description.pack(side="left", fill="x", expand=True)
        ttk.Button(description_row, text="↻", command=lambda: self.regenerate("description")).pack(side="right")
        self.alt = self.field(panel, "Alt text (defaults to description)")
        self.taxonomy = read_json(ROOT / "src/data/categories.json")
        self.category1 = self.choice_field(panel, "Main tags", self.taxonomy["main"])
        subjects = sorted({subject for values in self.taxonomy["subject"].values() for subject in values})
        self.category2 = self.choice_field(panel, "Subject tags", subjects)
        self.category1.bind("<<ListboxSelect>>", lambda _: self.update_subject_choices())
        self.save_button = ttk.Button(panel, text="Save and continue", command=self.save)
        self.save_button.pack(fill="x", pady=16)
        self.suggest_button = ttk.Button(panel, text="Suggest title, description and categories", command=self.start_suggestion)
        self.suggest_button.pack(fill="x")
        self.status = ttk.Label(panel, text=f"Loading {MODEL}…", wraplength=280)
        self.status.pack(anchor="w")
        self.query.trace_add("write", lambda *_: self.refresh())
        self.refresh()
        self.preview.focus_set()
        self.start_model_warmup()

    def start_model_warmup(self):
        def load():
            try:
                warm_model()
                message = f"{MODEL} ready"
                ready = True
            except Exception as error:
                message = f"{MODEL} unavailable · {error}"
                ready = False
            self.preview.after(0, lambda: self.finish_model_warmup(ready, message))
        Thread(target=load, daemon=True).start()

    def finish_model_warmup(self, ready, message):
        self.model_ready = ready
        self.status.configure(text=message)
        if ready:
            self.schedule_suggestion()

    def caption_fields(self):
        return self.title.get(), self.description.get("1.0", "end-1c")

    def schedule_suggestion(self):
        if self.auto_timer is not None:
            self.preview.after_cancel(self.auto_timer)
            self.auto_timer = None
        if self.active and self.model_ready and not self.suggesting and self.active not in self.requested:
            if not any(self.caption_fields()):
                self.auto_timer = self.preview.after(600, lambda: self.start_suggestion(automatic=True))

    def current_value(self, key):
        if key == "description":
            return self.description.get("1.0", "end-1c")
        if key in ("category1", "category2"):
            return selected_tags(getattr(self, key))
        return getattr(self, key).get()

    def start_suggestion(self, automatic=False):
        self.run_suggestion(None, automatic)

    def run_suggestion(self, only=None, automatic=False):
        path = self.active
        before = {
            "title": self.title.get(),
            "description": self.description.get("1.0", "end-1c"),
            "category1": selected_tags(self.category1),
            "category2": selected_tags(self.category2),
        }
        if not path or not self.model_ready or self.suggesting or (automatic and any(before.values())):
            return
        self.requested.add(path)
        self.suggesting = True
        self.suggest_button.state(["disabled"])
        self.status.configure(text=f"Drafting with {MODEL}…")
        result = Future()

        def generate():
            try:
                original = next((p for p in INBOX.iterdir() if p.is_file() and p.stem == path.stem
                                 and p.suffix.lower() in {".jpg", ".jpeg"}), path)
                result.set_result(suggest(original, only, before["category1"]))
            except Exception as error:
                result.set_exception(error)

        def finish():
            if not result.done():
                self.preview.after(120, finish)
                return
            self.suggesting = False
            self.suggest_button.state(["!disabled"])
            self.status.configure(text="")
            try:
                values = result.result()
            except Exception as error:
                if self.active == path:
                    self.status.configure(text=f"Suggestion unavailable. {error}")
                return
            unchanged = self.active == path and all(
                self.current_value(key) == before[key] for key in values
            )
            if not unchanged:
                if self.active == path:
                    self.status.configure(text="Fields changed while generating. Regenerate again to avoid replacing your edits.")
                return
            if any(before[key] for key in values) and not messagebox.askyesno(
                "Use suggestion?", "Replace the selected field with the generated suggestion?"
            ):
                return
            if "title" in values: self.title.set(values["title"])
            if "description" in values:
                self.description.delete("1.0", "end"); self.description.insert("1.0", values["description"])
            if "category1" in values:
                set_selected_tags(self.category1, values["category1"])
                self.update_subject_choices()
            if "category2" in values: set_selected_tags(self.category2, values["category2"])
            self.status.configure(text="Suggestion added · review before saving")
            self.schedule_suggestion()

        Thread(target=generate, daemon=True).start()
        self.preview.after(120, finish)

    def shortcut(self, event, action):
        if isinstance(event.widget, (tk.Text, ttk.Entry)) and event.widget != self.picker:
            return
        action()
        return "break"

    def step(self, delta):
        if self.files and self.current is not None:
            self.load((self.current + delta) % len(self.files))

    def toggle_pick(self):
        if self.active is None:
            return
        picks = self.picks ^ {self.active.stem}
        try:
            write_json(self.pick_file, sorted(picks))
        except OSError as error:
            messagebox.showerror("Could not update picks", str(error))
            return
        self.picks = picks
        self.refresh()

    def delete(self):
        if self.active is None:
            return
        path = self.active
        if not messagebox.askyesno("Delete photo", f"Move {path.name} to local trash and remove it from the portfolio?"):
            return
        try:
            folder = trash_photo(path)
        except OSError as error:
            messagebox.showerror("Could not delete photo", str(error))
            return
        self.drafts.pop(path, None)
        self.active = None
        self.deleted.append(folder)
        self.undo_button.state(["!disabled"])
        self.status.configure(text=f"Moved {path.name} to {folder.parent.name}")
        self.refresh()

    def undo_delete(self):
        if not self.deleted:
            return
        try:
            restore_photo(self.deleted[-1])
        except (OSError, ValueError) as error:
            messagebox.showerror("Could not restore photo", str(error))
            return
        self.deleted.pop()
        if not self.deleted:
            self.undo_button.state(["disabled"])
        self.status.configure(text="Photo restored")
        self.refresh()

    def remember(self):
        if self.active is not None:
            self.drafts[self.active] = dict(title=self.title.get(), date=self.date.get(),
                alt=self.alt.get(), category1=selected_tags(self.category1), category2=selected_tags(self.category2), description=self.description.get("1.0", "end-1c"))
            self.active = None

    def choice_field(self, panel, label, values):
        row = ttk.Frame(panel); row.pack(fill="x", pady=(10, 2))
        ttk.Label(row, text=f"{label} · select all that apply").pack(side="left")
        ttk.Button(row, text="↻", command=lambda: self.regenerate("category1" if label.startswith("Main tags") else "category2")).pack(side="right")
        list_row = ttk.Frame(panel); list_row.pack(fill="x")
        value = tk.Listbox(list_row, height=4, selectmode=tk.EXTENDED, exportselection=False,
                           activestyle="none", selectbackground="#b9c9dd")
        scrollbar = ttk.Scrollbar(list_row, orient="vertical", command=value.yview)
        value.configure(yscrollcommand=scrollbar.set)
        value.pack(side="left", fill="x", expand=True)
        scrollbar.pack(side="right", fill="y")
        for option in values:
            value.insert(tk.END, option)
        return value

    def update_subject_choices(self):
        selected_main = selected_tags(self.category1)
        allowed = sorted({subject for category in selected_main
                          for subject in self.taxonomy["subject"].get(category, [])})
        current = selected_tags(self.category2)
        self.category2.delete(0, tk.END)
        for option in allowed:
            self.category2.insert(tk.END, option)
        set_selected_tags(self.category2, [tag for tag in current if tag in allowed])

    def field_with_regenerate(self, panel, label, key):
        ttk.Label(panel, text=label).pack(anchor="w", pady=(10, 2))
        row=ttk.Frame(panel); row.pack(fill="x")
        value=tk.StringVar(); ttk.Entry(row,textvariable=value).pack(side="left",fill="x",expand=True)
        ttk.Button(row,text="↻",command=lambda:self.regenerate(key)).pack(side="right")
        return value

    def regenerate(self, key):
        self.run_suggestion(key)

    @staticmethod
    def field(panel, label):
        ttk.Label(panel, text=label).pack(anchor="w", pady=(10, 2))
        value = tk.StringVar()
        ttk.Entry(panel, textvariable=value).pack(fill="x")
        return value

    def refresh(self):
        self.remember()
        previous = self.files[self.current] if self.current is not None else None
        self.saved = {p["id"]: p for p in read_json(GALLERY)}
        inbox = sorted(p for p in INBOX.iterdir() if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg"})
        if len({p.stem.casefold() for p in inbox}) != len(inbox):
            messagebox.showerror("Duplicate names", "Give each inbox JPEG a unique filename, then refresh.")
            inbox = []
        gallery = [OUTPUT / (key + ".jpg") for key in self.saved if Path(key).name == key]
        gallery = [path for path in gallery if path.is_file()]
        required = ("title", "description", "alt", "width", "height")
        complete = {p.stem for p in gallery if all(self.saved[p.stem].get(k) for k in required)
                    and tag_list(self.saved[p.stem].get("category1"))
                    and tag_list(self.saved[p.stem].get("category2"))}
        pending = [p for p in inbox if p.stem not in complete]
        editing = self.mode.get() == "Edit gallery"
        self.files = gallery if editing else pending
        query = self.query.get().strip().casefold()
        def matches(path):
            data = self.saved.get(path.stem, {})
            searchable = " ".join([path.name] + [
                ", ".join(tag_list(data.get(key))) if key in ("category1", "category2") else str(data.get(key, ""))
                for key in ("title", "category1", "category2", "date", "description", "alt")
            ])
            return query in searchable.casefold() and (not self.only_picks.get() or path.stem in self.picks)
        self.files = [path for path in self.files if matches(path)]
        self.count.configure(text=f"{len(pending)} need setup · {len(gallery)} in gallery · {len(self.files)} shown")
        self.save_button.configure(text="Save changes" if editing else "Save and continue")
        labels = [f"{self.saved[p.stem].get('title', '')} — {p.name}" for p in self.files] if editing else [p.name for p in self.files]
        self.picker.configure(values=labels)
        if self.files:
            self.save_button.state(["!disabled"])
            self.load(self.files.index(previous) if previous in self.files else min(self.current or 0, len(self.files) - 1))
            return
        self.current = None
        self.pick_button.state(["disabled"])
        self.trash_button.state(["disabled"])
        self.picker.set("")
        self.preview.configure(image="", text="No photos in this list.")
        self.save_button.state(["disabled"])
        for field in (self.title, self.date, self.alt):
            field.set("")
        for field in (self.category1, self.category2):
            field.selection_clear(0, tk.END)
        self.description.delete("1.0", "end")

    def make_preview(self, source):
        image = ImageOps.exif_transpose(source)
        max_width = min(800, self.preview.winfo_screenwidth() // 2)
        max_height = min(680, self.preview.winfo_screenheight() * 2 // 3)
        scale = min(1, max_width / image.width, max_height / image.height)
        width, height = max(1, round(image.width * scale)), max(1, round(image.height * scale))

        if "nsimage" in self.preview.tk.call("image", "types"):
            # Supply Retina pixels separately from the widget's logical dimensions.
            image.thumbnail((2 * width, 2 * height), Image.Resampling.LANCZOS, reducing_gap=None)
            with NamedTemporaryFile(suffix=".png") as preview:
                image.save(preview, "PNG", compress_level=1)
                preview.flush()
                return tk.Image("nsimage", master=self.preview, source=preview.name,
                                **{"as": "file"}, width=width, height=height)

        image.thumbnail((width, height), Image.Resampling.LANCZOS, reducing_gap=None)
        return ImageTk.PhotoImage(image, master=self.preview)

    def load(self, index):
        self.remember()
        path = self.files[index]
        entry = self.drafts.get(path, self.saved.get(path.stem))
        try:
            with Image.open(path) as source:
                suggested = entry.get("date", "") if entry is not None else capture_date(source)
                self.photo = self.make_preview(source)
        except (OSError, ValueError, tk.TclError) as error:
            messagebox.showerror("Cannot preview photo", str(error))
            self.current = None
            self.preview.configure(image="")
            return
        self.active = path
        self.pick_button.state(["!disabled"])
        self.trash_button.state(["!disabled"])
        self.pick_button.configure(text="Unmark pick" if path.stem in self.picks else "Mark pick")
        self.current = index
        self.preview.configure(image=self.photo, text="")
        self.picker.current(index)
        entry = entry or {}
        self.title.set(entry.get("title", ""))
        self.date.set(suggested)
        set_selected_tags(self.category1, entry.get("category1", []))
        self.update_subject_choices()
        set_selected_tags(self.category2, entry.get("category2", []))
        self.alt.set(entry.get("alt", ""))
        self.description.delete("1.0", "end")
        self.description.insert("1.0", entry.get("description", ""))
        self.schedule_suggestion()

    def save(self):
        if self.current is None:
            return
        path = self.files[self.current]
        try:
            self.saved[path.stem] = save_photo(path, {
                "title": self.title.get().strip(), "date": self.date.get().strip(),
                "description": self.description.get("1.0", "end-1c").strip(),
                "category1": selected_tags(self.category1), "category2": selected_tags(self.category2), "alt": self.alt.get().strip(),
            })
        except (OSError, ValueError) as error:
            messagebox.showerror("Could not save", str(error))
            return
        self.drafts.pop(path, None)
        self.active = None
        self.status.configure(text=f"Saved {path.name}")
        self.refresh()


def main():
    root = tk.Tk()
    icon = tk.PhotoImage(master=root, file=Path(__file__).with_name("photo-editor.png"))
    root.iconphoto(True, icon)
    INBOX.mkdir(exist_ok=True)
    Editor(root)
    root.mainloop()


if __name__ == "__main__":
    main()
