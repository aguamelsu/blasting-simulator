# Engineering asset preservation (Milestone 3)

Records the approved requirements and the decisions taken. Implementation: `abc_pipeline/assets.py`,
`extractors/ooxml.py`, `extractors/xlsx_report.py`, `extractors/docx_report.py`,
`extractors/native_asset.py`, `derive.py` (registries), `query.py` (view).

## Requirements (approved)

* Inspect **every** worksheet of an event workbook, including embedded images; also Word body, header
  and footer parts. Support several images / documents per event.
* Preserve the original bytes unchanged and compute a SHA-256 checksum. No re-encoding, resizing or
  format conversion.
* **Physical asset identity** (content-addressed, stored once) is separate from **associations**
  (event / source document / worksheet / package part / position).
* Classification categories: `engineering_template`, `geographic_documentation`, `photograph`,
  `instrument_screenshot`, `company_logo`, `other`, `unclassified`. A category is assigned only from
  explicit evidence (alt text, drawing object name, a nearby heading/label); otherwise `unclassified`.
  Nothing is inferred from image content (a logo-looking image without a label stays `unclassified`).
* Workbook/document **modification metadata** (creator, last-modified-by, created/modified dates, save
  counter, application) is stored only as source-scope `office.*` assertions in `field_assertions`.
  It is never treated as engineering revision information. `template_revision_label` is filled only from
  an explicit revision label in the text of the document; `documentation_stage` (`planned` /
  `as_performed`) only when the nearby text explicitly says so.
* Native engineering project files (DWG, DXF, KML, KMZ, Shapefile) are detected by signature and
  preserved as original assets (`container_kind = source_file`). Their contents are **not** interpreted.
* No inference of engineering parameters from images; no operational explosive design, firing-sequence
  simulation or optimisation. The explosive-material table of the workbook is deliberately not extracted.
* Same guarantees as waveforms: atomic publication, integrity verification, incremental ingestion,
  duplicate detection, safe repeat runs, confidentiality.

## Storage and publication

```
<output>/assets/<sha256[:2]>/<sha256>.<ext>      immutable original bytes (ext from magic bytes)
<output>/snapshots/<id>/engineering_assets.parquet
<output>/snapshots/<id>/engineering_asset_occurrences.parquet
```

1. Extraction reads the package entry, hashes it, writes it to a temporary directory, re-hashes, then
   `os.replace` moves it into place (a file is complete or absent). An existing correct file is reused.
2. Only after every asset of a source is stored is the extraction-cache entry written.
3. `load_cache` re-checks that cached assets still exist with the right size; otherwise the source is
   re-extracted. If the source is unavailable *and* an asset file is lost, the run aborts with
   "nothing was published" (same rule as waveform files).
4. Before publishing, every `engineering_assets.storage_path` is verified. A failed run therefore never
   publishes asset records pointing at missing, incomplete or invalid files.
5. Temporary directories (`assets/.tmp-*`) of interrupted runs are removed at the start of the next run.

## Tables

* `engineering_assets` (PK `asset_id` = SHA-256): kind, media type (magic bytes), size, pixel size
  (header only), storage path, first run.
* `engineering_asset_occurrences` (PK `occurrence_id` = SHA-1 of event | source | container | part |
  anchor | object name): event, source, container kind/name, worksheet index (1-based, workbook order),
  package part, anchor (A1 range for worksheets), object name, alt text, context labels,
  classification + stored `classification_basis`, `documentation_stage`, `template_revision_label`.
* The same content in several events is **one** asset with one occurrence per event; events are never
  merged (flag `ASSET_SHARED_ACROSS_EVENTS`, info). The same image on two worksheets is one asset with two
  occurrences. Identical content in different documents of one event: `ASSET_DUPLICATE_WITHIN_EVENT`.
* Flags: `ASSET_UNCLASSIFIED` (info, one per document), `ASSET_SHARED_ACROSS_EVENTS`,
  `ASSET_DUPLICATE_WITHIN_EVENT`.

## Decision: separate `engineering_templates` registry?

Evaluated and decided as **two tables plus a DuckDB view**. Template-ness is a *classification of an
occurrence*, not a different kind of physical object; a third table would duplicate columns and could
drift out of sync. `query.connect()` therefore defines the view `engineering_templates`
(occurrences with `classification = 'engineering_template'` joined to their asset). A real table can be
added later without changing the two base tables.

## Limitations

* Images embedded **inside PDFs** are not extracted (no PDF asset extraction in this milestone).
* Classification is keyword-based on Spanish/English labels; a mislabelled or unlabelled image is
  `unclassified` by design. The label considered is the nearest text above the anchor overlapping its
  columns, plus text inside its cell range; neighbouring unrelated text can mislead it - the
  `classification_basis` column names the evidence so it can be reviewed.
* Drawn shapes without an image (`xdr:sp` text boxes, charts) are not extracted.
* Superseded versions of a workbook keep their occurrences (history); the current/superseded status is
  in `source_paths`.
