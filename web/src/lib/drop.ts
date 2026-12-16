// Files dropped anywhere on the page. `dragging` is true while files are held over it.
import { useEffect, useRef, useState } from "preact/hooks";

/** A file and where it sits in what was dropped: "DCE/Plans/RDC.pdf". */
export interface Picked {
  file: File;
  path: string;
}

type Entry = FileSystemEntry & Partial<FileSystemFileEntry & FileSystemDirectoryEntry>;

/** Every file dropped, folders walked, each with its path; plain files when the browser
 * gives no folders. */
export async function pickedFrom(data: DataTransfer): Promise<Picked[]> {
  const entries = [...data.items].map((i) => i.webkitGetAsEntry?.() as Entry | null).filter((e): e is Entry => !!e);
  if (!entries.length) return [...data.files].map((file) => ({ file, path: file.name }));
  const found: Picked[] = [];
  const walk = async (entry: Entry, at: string): Promise<void> => {
    if (entry.isFile && entry.file) {
      const file = await new Promise<File>((ok, fail) => entry.file!(ok, fail));
      found.push({ file, path: at + entry.name });
    } else if (entry.isDirectory && entry.createReader) {
      const reader = entry.createReader();
      // a folder is read in batches until one comes back empty
      for (;;) {
        const batch = await new Promise<FileSystemEntry[]>((ok, fail) => reader.readEntries(ok, fail));
        if (!batch.length) break;
        for (const child of batch) await walk(child as Entry, `${at}${entry.name}/`);
      }
    }
  };
  for (const entry of entries) await walk(entry, "");
  return found;
}

/** Files picked in a file input: their path in the folder when a folder was picked. */
export function pickedFiles(list: FileList | null): Picked[] {
  return [...(list ?? [])].map((file) => ({ file, path: file.webkitRelativePath || file.name }));
}

export function useFileDrop(onFiles: (files: FileList, data: DataTransfer) => void): boolean {
  const [dragging, setDragging] = useState(false);
  const handler = useRef(onFiles);
  handler.current = onFiles;

  useEffect(() => {
    let depth = 0;
    const holdsFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes("Files");
    const enter = (e: DragEvent) => {
      if (!holdsFiles(e)) return;
      depth += 1;
      setDragging(true);
    };
    const leave = () => {
      depth = Math.max(0, depth - 1);
      if (!depth) setDragging(false);
    };
    const over = (e: DragEvent) => {
      if (holdsFiles(e)) e.preventDefault();
    };
    const drop = (e: DragEvent) => {
      if (!holdsFiles(e)) return;
      e.preventDefault();
      depth = 0;
      setDragging(false);
      if (e.dataTransfer?.files.length) handler.current(e.dataTransfer.files, e.dataTransfer);
    };
    addEventListener("dragenter", enter);
    addEventListener("dragleave", leave);
    addEventListener("dragover", over);
    addEventListener("drop", drop);
    return () => {
      removeEventListener("dragenter", enter);
      removeEventListener("dragleave", leave);
      removeEventListener("dragover", over);
      removeEventListener("drop", drop);
    };
  }, []);
  return dragging;
}
