import * as Dialog from "@radix-ui/react-dialog";
import { CircleAlert, LoaderCircle, Save, X } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";

import { ApiError } from "../api/client";
import { patchNovel } from "../api/queries";
import type { Novel, NovelPatch } from "../api/types";

function messageFor(caught: unknown): string {
  if (caught instanceof ApiError) {
    return caught.message;
  }
  return "Could not save the metadata.";
}

export function EditNovelDialog({
  open,
  novel,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  novel: Novel;
  onOpenChange: (open: boolean) => void;
  onSaved?: (novel: Novel) => void;
}) {
  const [title, setTitle] = useState(novel.title);
  const [author, setAuthor] = useState(novel.author);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fieldId = useId();

  useEffect(() => {
    if (open) {
      setTitle(novel.title);
      setAuthor(novel.author);
      setError(null);
      setSaving(false);
    }
  }, [open, novel.title, novel.author]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanTitle = title.trim();
    const cleanAuthor = author.trim();
    if (!cleanTitle) {
      setError("Title cannot be blank.");
      return;
    }

    const patch: NovelPatch = {};
    if (cleanTitle !== novel.title) {
      patch.title = cleanTitle;
    }
    if (cleanAuthor !== novel.author) {
      patch.author = cleanAuthor;
    }
    if (Object.keys(patch).length === 0) {
      onOpenChange(false);
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const updated = await patchNovel(novel.id, patch);
      onSaved?.(updated);
      onOpenChange(false);
    } catch (caught) {
      setError(messageFor(caught));
    } finally {
      setSaving(false);
    }
  }

  const canSave = title.trim().length > 0 && !saving;

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content edit-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Edit metadata
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                Correct the title or author shown in your library. Source
                metadata is never changed.
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                className="icon-button"
                aria-label="Close"
              >
                <X aria-hidden="true" />
              </button>
            </Dialog.Close>
          </div>

          {error ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{error}</p>
            </div>
          ) : null}

          <form className="edit-fields" onSubmit={handleSubmit} noValidate>
            <label className="add-field">
              <span className="add-field-label" id={`${fieldId}-title`}>
                Title
              </span>
              <input
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                aria-labelledby={`${fieldId}-title`}
                maxLength={500}
                disabled={saving}
                autoFocus
              />
            </label>

            <label className="add-field">
              <span className="add-field-label" id={`${fieldId}-author`}>
                Author
              </span>
              <input
                value={author}
                onChange={(event) => setAuthor(event.target.value)}
                aria-labelledby={`${fieldId}-author`}
                maxLength={500}
                disabled={saving}
              />
            </label>

            <div className="dialog-actions">
              <Dialog.Close asChild>
                <button
                  type="button"
                  className="button-secondary"
                  disabled={saving}
                >
                  Cancel
                </button>
              </Dialog.Close>
              <button
                type="submit"
                className="button-primary"
                disabled={!canSave}
              >
                {saving ? (
                  <>
                    <LoaderCircle className="spin" aria-hidden="true" />
                    Saving…
                  </>
                ) : (
                  <>
                    <Save aria-hidden="true" />
                    Save changes
                  </>
                )}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
