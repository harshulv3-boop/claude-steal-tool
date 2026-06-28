import { useMemo } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { useEditorStore } from "@/store/editorStore";
import { sanitizeHtml } from "@/lib/htmlUtils";

// Clean, interactive preview of the final design (no editor chrome / overlays).
// Links remain clickable — foundation for future multi-page click-through flows.
export default function Preview({ onClose }) {
  const html = useEditorStore((s) => s.html);
  const clean = useMemo(() => sanitizeHtml(html), [html]);

  return createPortal(
    <div className="fixed inset-0 z-[60] bg-zinc-900/95 backdrop-blur-sm flex flex-col" data-testid="preview-overlay">
      <div className="h-12 shrink-0 flex items-center justify-between px-4 border-b border-white/10 bg-black/60">
        <span className="text-xs font-medium tracking-wider uppercase text-zinc-400">Preview</span>
        <button
          onClick={onClose}
          className="flex items-center gap-1.5 text-zinc-300 hover:text-white text-sm px-3 py-1.5 rounded-md hover:bg-white/10 transition-colors"
          data-testid="preview-close-btn"
        >
          <X size={15} /> Close preview
        </button>
      </div>
      <div className="flex-1 overflow-auto flex justify-center py-8">
        <div
          className="h-max"
          style={{ width: "max-content" }}
          dangerouslySetInnerHTML={{ __html: clean }}
          data-testid="preview-content"
        />
      </div>
    </div>,
    document.body
  );
}
