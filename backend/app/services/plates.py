"""Name plates made from one drawing and a list, and the customer's own corrections to that list."""

from dataclasses import asdict

from ..engines import merge
from ..engines.limits import heavy
from ..errors import AppError
from ..models import ArtworkVersion, Job
from . import jobs, storage, whatsapp


def shop_font() -> bytes:
    key = whatsapp.current_tenant().font_url
    return storage.load(key) if key else b""


def make(template: bytes, filename: str, rows: list[dict], opts: merge.MergeOptions):
    return heavy(merge.run_template, template, filename, rows, opts)


def attach(
    job: Job, template: bytes, filename: str, rows: list[dict], opts, made, *, tell: bool = True
) -> ArtworkVersion:
    """Save what was made on the job, with the list it came from."""
    result, flat = made
    keep = {k: v for k, v in asdict(opts).items() if k != "font"}
    return jobs.add_artwork(
        job,
        template,
        filename,
        proof_source=flat,
        print_pdf=result.pdf,
        print_svg=result.svg,
        bulk_rows=len(rows),
        merge={"file": filename[-160:], "rows": rows, "options": keep, "tags": result.tags},
        tell=tell,
    )


def names(art: ArtworkVersion) -> list[dict]:
    """The words on each plate, and nothing else from the shop's list."""
    tags = art.merge_json.get("tags", [])
    return [{t: _value(r, t) for t in tags} for r in art.merge_json.get("rows", [])]


def _value(row: dict, tag: str) -> str:
    return next((str(v) for k, v in row.items() if k.lower() == tag), "")


def options(art: ArtworkVersion) -> merge.MergeOptions:
    return merge.MergeOptions(**art.merge_json["options"], font=shop_font())


def corrected(art: ArtworkVersion, fixes) -> tuple[list[dict], list[str]]:
    """(the whole list with the fixes in it, what changed in words)."""
    rows, tags, said = [dict(r) for r in art.merge_json.get("rows", [])], art.merge_json.get("tags", []), []
    if not isinstance(fixes, list) or len(fixes) > len(rows):
        raise AppError("These corrections are not valid.")
    for fix in fixes:
        i, values = (fix.get("i"), fix.get("values")) if isinstance(fix, dict) else (None, None)
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(rows) or not isinstance(values, dict):
            raise AppError("These corrections are not valid.")
        for tag in tags:
            old, new = _value(rows[i], tag), " ".join(str(values.get(tag, _value(rows[i], tag))).split())
            if new == old:
                continue
            if not new or len(new) > 300:
                raise AppError(f"Plate {i + 1}: fill in the {tag.replace('_', ' ')}.")
            rows[i] = {**{k: v for k, v in rows[i].items() if k.lower() != tag}, tag: new}
            said.append(f"Plate {i + 1}, {tag.replace('_', ' ')}: {old or 'empty'} to {new}")
    return rows, said


def one(art: ArtworkVersion, fix) -> bytes:
    """A stamped picture of one corrected plate."""
    rows, _ = corrected(art, [fix])
    return heavy(
        merge.one_plate,
        storage.load(art.source_file_url),
        art.merge_json["file"],
        rows[fix["i"]],
        options(art),
        whatsapp.current_tenant().name,
    )


def remake(job: Job, art: ArtworkVersion, fixes) -> tuple[ArtworkVersion, list[str]]:
    """A new version with the customer's corrections. Every plate is made again, so all files match the list."""
    rows, said = corrected(art, fixes)
    if not said:
        return art, []
    template, filename, opts = storage.load(art.source_file_url), art.merge_json["file"], options(art)
    return attach(job, template, filename, rows, opts, make(template, filename, rows, opts), tell=False), said
