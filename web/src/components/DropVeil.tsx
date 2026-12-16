import "./DropVeil.css";

/** What dropping the held files will do, over the whole page. */
export function DropVeil({ label }: { label: string }) {
  return (
    <div class="drop-veil" aria-hidden="true">
      <p>{label}</p>
    </div>
  );
}
