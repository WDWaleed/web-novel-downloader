-- M7.4 per-novel metadata, cover, and EPUB presentation settings.
--
-- cover_local_path wins over cover_source_path; cover_path always points at
-- the active cover so existing readers can keep one field. epub_filename and
-- css_path are optional overrides that fall back to the title-derived name and
-- the bundled stylesheet.

ALTER TABLE novels ADD COLUMN cover_local_path TEXT;
ALTER TABLE novels ADD COLUMN cover_source_path TEXT;
ALTER TABLE novels ADD COLUMN epub_filename TEXT;
ALTER TABLE novels ADD COLUMN css_path TEXT;
