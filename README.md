# Daniel C. Ward · Photography

Use the Node version in mise.toml. Install with `pnpm install --frozen-lockfile` and run `pnpm dev` for the portfolio. For Cloudflare Pages use `pnpm build` and publish `dist`.

## Review photos locally

Place original JPEGs in `photos-inbox/`. Run `mise run photos` to open the Python Tkinter desktop editor. For a fresh checkout, use a Tk-enabled Python 3.10+ to run `python3 -m venv scripts/.venv`, then `scripts/.venv/bin/python -m pip install -r scripts/requirements.txt`. You can also launch directly with `scripts/.venv/bin/python scripts/edit_photos.py`. The editor starts at the first unreviewed image and suggests its EXIF capture date when available. Edit the date or clear it to leave it unknown.

Enter the title, description, at least one main tag and one subject tag. Select multiple tags when they apply. Alt text defaults to the description. **Save and continue** creates an oriented web JPEG (up to 1,800 px on the long edge) in `public/photos/`, a 720 px gallery thumbnail in `public/photos/thumbs/`, and records its metadata in `src/data/gallery.json`. The gallery shows the small JPEG first, then upgrades nearby photos to the larger JPEG in the background. For photos already exported before thumbnails were added, run `mise run photos-thumbnails`. The **Needs setup** list shows inbox photos missing required metadata or their public JPEG. Choose **Edit gallery**, select a saved photo by title or filename, then use **Save changes** to update its details. This works from its public JPEG even after archiving the original and preserves the image and gallery order. Click **Refresh** after adding files. The site’s TypeScript gallery imports the saved JSON automatically. The order of first saves sets the portfolio order. Close the window when finished.

Include both `public/photos/` and `public/photos/thumbs/` with the gallery JSON when deploying. The local inbox is ignored by Git. Add filter labels to `src/data/categories.json`.

### Browsing and culling

Click the preview and use Left/Right to browse, or use the Previous and Next buttons. Arrows and Delete retain their normal editing behaviour in text fields. Changes to a form stay in memory while browsing; save before closing the window. Use **Mark pick** to shortlist a photo across sessions, and **Picks only** to review the shortlist. Search matches filenames and saved titles, descriptions, categories, dates and alt text.

**Delete photo** (or Delete/Backspace while browsing) asks for confirmation and moves the photo into a separate folder under `photos-inbox/.trash/`. For gallery photos this also removes the catalog entry and public JPEG. Use **Undo delete** to restore the files, metadata and gallery position during this session. After closing the editor, to recover an original, move it from the trash item's `original/` folder back to the inbox. Its saved gallery record and export, when present, are in `gallery-entry.json` and `public/`.

### Local caption suggestions

With Ollama running locally and `qwen3.5:4b` installed (`ollama pull qwen3.5:4b` on a fresh machine), the editor drafts a title and description when you pause on a photo with both fields empty. **Suggest title and description** also works on existing entries. Review and edit the draft, then use the normal save button. The editor sends a resized preview to Ollama at 127.0.0.1.

Edit `scripts/caption-instructions.txt` to change the voice. Location hints use the nearest populated place within approximately 2 km of the original's GPS position. The offline UK lookup in `scripts/uk-places.tsv.gz` is derived from the [GeoNames Great Britain dataset](https://download.geonames.org/export/dump/GB.zip), used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Outside coverage or without GPS, the model is instructed to omit the place.

The editor uses the local Ollama model `lfm3-vl:latest`. It warms the model when the window opens and asks Ollama to keep its weights loaded for 24 hours. Automatic caption suggestions begin after the model is ready. If Ollama is stopped, start it and restart the photo manager.

Gallery photos use controlled main and subject tags rather than one exclusive category. Each photo may have several tags in both fields; the editor uses multi-select lists, and subject choices are limited to those available for the selected main tags. The local vision model suggests tags from those same lists. Site filters show matching photos under every main tag and let visitors narrow by a subject tag. The location hint uses the nearest populated place within 500 metres of the camera GPS and tells the model the distance, so it can omit uncertain locations.

The Python environment and editor dependencies live under the scripts folder.
