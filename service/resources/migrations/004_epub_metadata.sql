-- M8.4 persisted EPUB artifact metadata.
--
-- epub_path and epub_updated_at were added with the v1 novel table. Keep the
-- compiled EPUB size and chapter count alongside them so the desktop can show
-- the current artifact without opening or parsing the file.

ALTER TABLE novels ADD COLUMN epub_size_bytes INTEGER;
ALTER TABLE novels ADD COLUMN epub_chapter_count INTEGER;
