import { Compass } from "lucide-react";
import { Link } from "react-router";

import { EmptyState } from "../components/EmptyState";

export function NotFoundPage() {
  return (
    <section className="panel">
      <EmptyState
        icon={Compass}
        title="Page not found"
        description="That route does not exist. Return to the library to continue."
        action={
          <Link className="button-secondary" to="/">
            Back to library
          </Link>
        }
      />
    </section>
  );
}
