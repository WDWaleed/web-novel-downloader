import * as Tooltip from "@radix-ui/react-tooltip";
import {
  Activity,
  BookOpen,
  LibraryBig,
  Settings2,
  type LucideIcon,
} from "lucide-react";
import { NavLink, useMatch } from "react-router";

import packageJson from "../../package.json";

interface NavItem {
  to: string;
  label: string;
  description: string;
  icon: LucideIcon;
  end?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  {
    to: "/",
    label: "Library",
    description: "Browse your local collection",
    icon: LibraryBig,
    end: true,
  },
  {
    to: "/activity",
    label: "Activity",
    description: "Downloads, checks, and exports",
    icon: Activity,
    end: true,
  },
  {
    to: "/settings",
    label: "Settings",
    description: "Appearance and service details",
    icon: Settings2,
    end: true,
  },
];

function NavItemLink({ item }: { item: NavItem }) {
  const end = item.end ?? true;
  const isActive = useMatch({ path: item.to, end }) !== null;

  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>
        <NavLink
          to={item.to}
          end={end}
          aria-label={item.label}
          className={`nav-link${isActive ? " nav-link--active" : ""}`}
        >
          <item.icon aria-hidden="true" />
          <span className="nav-label">{item.label}</span>
        </NavLink>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          className="tooltip-content"
          side="right"
          sideOffset={10}
        >
          <span>{item.label}</span>
          <span className="tooltip-detail">{item.description}</span>
          <Tooltip.Arrow className="tooltip-arrow" />
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">
          <BookOpen aria-hidden="true" />
        </span>
        <div className="brand-copy">
          <span className="brand-title">WNDownloader</span>
          <span className="brand-subtitle">Local library</span>
        </div>
      </div>

      <nav aria-label="Primary">
        <ul className="nav-list">
          {NAV_ITEMS.map((item) => (
            <li key={item.to}>
              <NavItemLink item={item} />
            </li>
          ))}
        </ul>
      </nav>

      <div className="sidebar-footer">
        <p className="footer-copy">Downloads stay on this device.</p>
        <p className="version-label">v{packageJson.version}</p>
      </div>
    </aside>
  );
}
