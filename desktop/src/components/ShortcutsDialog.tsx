import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { RefObject } from "react";

const SHORTCUTS = [
  { keys: ["Tab", "Shift", "Tab"], action: "Move between controls" },
  { keys: ["Enter", "Space"], action: "Activate the focused control" },
  { keys: ["Esc"], action: "Close a dialog or menu" },
];

export function ShortcutsDialog({
  open,
  onOpenChange,
  returnFocusRef,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  returnFocusRef: RefObject<HTMLButtonElement | null>;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content
          className="dialog-content"
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            returnFocusRef.current?.focus();
          }}
        >
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Keyboard shortcuts
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                Move through WNDownloader without reaching for the mouse.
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

          <dl className="shortcut-list">
            {SHORTCUTS.map((shortcut) => (
              <div className="shortcut-row" key={shortcut.action}>
                <dt>{shortcut.action}</dt>
                <dd>
                  {shortcut.keys.map((key, index) => (
                    <kbd key={`${shortcut.action}-${key}-${index}`}>{key}</kbd>
                  ))}
                </dd>
              </div>
            ))}
          </dl>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
