// The value whose source the pane shows: picked in any step, shown beside it.
import { signal } from "@preact/signals";

export interface Source {
  /** The passage the value was read in, and where it says it. */
  chunk_id: string;
  page: number | null;
  quote: string;
  value: string;
  /** Where the value sits in the recap: its item and row. */
  where: string;
  /** Picked by the person, not followed from the queue: on a phone it opens over the step. */
  picked?: boolean;
}

export const source = signal<Source | null>(null);

/** Show where a line was read, if it was read somewhere. */
export function showSource(next: Source | null): void {
  source.value = next;
}
