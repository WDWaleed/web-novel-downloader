import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";

export function AddNovelDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">Add a novel</Dialog.Title>
              <Dialog.Description className="dialog-description">
                Paste a Novelight, Fenrir Realm, or Royal Road URL to preview it
                before adding.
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

          <p className="panel-copy">
            The add flow is being wired up next. Close this dialog and try again
            after the next update.
          </p>

          <div className="dialog-actions">
            <Dialog.Close asChild>
              <button type="button" className="button-secondary">
                Close
              </button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
