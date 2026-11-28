"""Local vision captioning for the desktop editor."""
import base64
import gzip
import io
import json
import math
from functools import cache
from http.client import HTTPConnection
from pathlib import Path

from PIL import Image, ImageOps

ASSETS = Path(__file__).resolve().parent
MODEL = "lfm3-vl:latest"
KEEP_ALIVE = "24h"


@cache
def uk_places():
    with gzip.open(ASSETS / "uk-places.tsv.gz", "rt", encoding="utf-8") as file:
        rows = (line.rstrip("\n").split("\t") for line in file)
        return [(name, float(lat), float(lon)) for name, lat, lon in rows]


def nearby_place(image):
    gps = image.getexif().get_ifd(0x8825)
    try:
        def decimal(key, ref, positive, negative):
            degrees, minutes, seconds = map(float, gps[key])
            return {positive: 1, negative: -1}[gps[ref]] * (degrees + minutes / 60 + seconds / 3600)
        lat = decimal(2, 1, "N", "S")
        lon = decimal(4, 3, "E", "W")
    except (TypeError, KeyError, ValueError, ZeroDivisionError):
        return None
    east = math.cos(math.radians(lat))
    shortest = 0.5
    nearest = None
    for name, y, x in uk_places():
        if abs(y - lat) > .02:
            continue
        distance = 111.2 * math.hypot(y - lat, (x - lon) * east)
        if distance < shortest:
            shortest, nearest = distance, name
    return (nearest, round(shortest * 1000)) if nearest else None



def warm_model():
    """Load the configured vision model and keep its weights resident for a day."""
    request = {"model": MODEL, "prompt": "", "stream": False, "keep_alive": KEEP_ALIVE}
    connection = HTTPConnection("127.0.0.1", 11434, timeout=300)
    try:
        connection.request("POST", "/api/generate", json.dumps(request), {"Content-Type": "application/json"})
        response = connection.getresponse()
        payload = response.read()
        if response.status == 404:
            raise ValueError(f"Install the model with ollama pull {MODEL}.")
        if response.status != 200:
            raise ValueError(f"Ollama returned HTTP {response.status} while loading {MODEL}.")
        return json.loads(payload)
    except ConnectionRefusedError as error:
        raise ValueError("Start Ollama on this Mac, then try again.") from error
    finally:
        connection.close()


def clean_tags(value):
    values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return list(dict.fromkeys(item.strip() for item in values if isinstance(item, str) and item.strip()))

def suggest(path, only=None, selected_category=None):
    with Image.open(path) as source:
        place = nearby_place(source)
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=90)
    context = f"Nearest mapped settlement: {place[0]} ({place[1]} m from GPS). This is a proximity hint, not proof the photo was taken in that settlement." if place else "No nearby mapped settlement can be confirmed from GPS."
    taxonomy = json.loads((ASSETS.parent / "src/data/categories.json").read_text(encoding="utf-8"))
    subject_choices = sorted({subject for values in taxonomy["subject"].values() for subject in values})
    selected_main = clean_tags(selected_category)
    allowed_selected = sorted({subject for main in selected_main for subject in taxonomy["subject"].get(main, [])})
    subject_guidance = (
        "The user's selected main tags are " + ", ".join(selected_main) + ". Choose one or more subject tags only from: " + ", ".join(allowed_selected)
    ) if only == "category2" and selected_main else (
        "Choose one or more subject tags that fit at least one of the selected main tags. Allowed main to subject mappings: "
        + "; ".join(f"{main}: {', '.join(subjects)}" for main, subjects in taxonomy["subject"].items())
    )
    request = {
        "model": MODEL, "stream": False, "think": False, "keep_alive": KEEP_ALIVE,
        "format": {"type": "object", "properties": {
            "title": {"type": "string"}, "description": {"type": "string"},
            "category1": {"type": "array", "items": {"type": "string", "enum": taxonomy["main"]}, "uniqueItems": True},
            "category2": {"type": "array", "items": {"type": "string", "enum": subject_choices}, "uniqueItems": True}},
            "required": ["title", "description", "category1", "category2"]},
        "options": {"temperature": 0.2, "num_predict": 150},
        "messages": [
            {"role": "system", "content": (ASSETS / "caption-instructions.txt").read_text(encoding="utf-8") + "\nMain category choices: " + ", ".join(taxonomy["main"]) + ". " + subject_guidance},
            {"role": "user", "content": "Suggest a title and caption for this photograph. " + context,
             "images": [base64.b64encode(buffer.getvalue()).decode("ascii")]},
        ],
    }
    connection = HTTPConnection("127.0.0.1", 11434, timeout=120)
    try:
        connection.request("POST", "/api/chat", json.dumps(request), {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status == 404:
            raise ValueError(f"Install the model with ollama pull {MODEL}.")
        if response.status != 200:
            raise ValueError(f"Ollama returned HTTP {response.status}. Check the local model and retry.")
        result = json.loads(json.load(response)["message"]["content"])
    except ConnectionRefusedError as error:
        raise ValueError("Start Ollama on this Mac, then try again.") from error
    finally:
        connection.close()
    if not isinstance(result, dict) or not all(isinstance(result.get(k), str) and result[k].strip()
                                               for k in ("title", "description")):
        raise ValueError("The model returned an incomplete suggestion. Try again.")
    result["category1"] = clean_tags(result.get("category1"))
    result["category2"] = clean_tags(result.get("category2"))
    if not result["category1"] or not set(result["category1"]).issubset(taxonomy["main"]):
        raise ValueError("The model returned main tags outside the approved list. Try again.")
    if not result["category2"] or not set(result["category2"]).issubset(subject_choices):
        raise ValueError("The model returned subject tags outside the approved list. Try again.")
    main_for_subjects = selected_main if only == "category2" and selected_main else result["category1"]
    allowed_for_main = {subject for main in main_for_subjects for subject in taxonomy["subject"].get(main, [])}
    if not set(result["category2"]).issubset(allowed_for_main):
        raise ValueError("The model returned subject tags that do not fit the selected main tags. Try again.")
    values = {"title": result["title"].strip(), "description": result["description"].strip(),
              "category1": result["category1"], "category2": result["category2"]}
    return {only: values[only]} if only else values
