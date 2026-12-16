// A vertical handle that resizes the pane on its right. Drag it, or focus it and use
// the arrow keys; the width is kept in the browser for next time.
import { useEffect, useState } from "preact/hooks";
import { t } from "../lib/i18n";

const MIN = 320;
const STEP = 32;

export function usePaneWidth(key: string, initial: number): [number, (w: number) => void] {
  const [width, setWidth] = useState<number>(() => Number(localStorage.getItem(key)) || initial);
  useEffect(() => localStorage.setItem(key, String(Math.round(width))), [width]);
  return [width, (w) => setWidth(Math.max(MIN, Math.min(w, innerWidth * 0.6)))];
}

export function Splitter({ width, onWidth }: { width: number; onWidth: (w: number) => void }) {
  const start = (event: PointerEvent) => {
    const from = event.clientX;
    const was = width;
    const handle = event.currentTarget as HTMLElement;
    handle.setPointerCapture(event.pointerId);
    const move = (e: PointerEvent) => onWidth(was + (from - e.clientX));
    const stop = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", stop);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", stop);
  };
  return (
    <div
      class="splitter"
      role="separator"
      aria-orientation="vertical"
      aria-label={t("Resize the source pane")}
      aria-valuenow={Math.round(width)}
      aria-valuemin={MIN}
      tabIndex={0}
      onPointerDown={start}
      onKeyDown={(event) => {
        if (event.key === "ArrowLeft") onWidth(width + STEP);
        else if (event.key === "ArrowRight") onWidth(width - STEP);
        else return;
        event.preventDefault();
      }}
    />
  );
}
