import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Keyboard, MoreHorizontal, Settings2 } from "lucide-react";
import type { RefObject } from "react";
import { useNavigate } from "react-router";

export function MoreMenu({
  onOpenShortcuts,
  triggerRef,
}: {
  onOpenShortcuts: () => void;
  triggerRef: RefObject<HTMLButtonElement | null>;
}) {
  const navigate = useNavigate();

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          ref={triggerRef}
          type="button"
          className="icon-button"
          aria-label="More options"
          title="More options"
        >
          <MoreHorizontal aria-hidden="true" />
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          className="menu-content"
          align="end"
          sideOffset={8}
        >
          <DropdownMenu.Item
            className="menu-item"
            onSelect={onOpenShortcuts}
          >
            <Keyboard aria-hidden="true" />
            Keyboard shortcuts
          </DropdownMenu.Item>
          <DropdownMenu.Item
            className="menu-item"
            onSelect={() => navigate("/settings")}
          >
            <Settings2 aria-hidden="true" />
            Open settings
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
