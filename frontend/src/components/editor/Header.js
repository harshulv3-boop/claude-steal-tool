import { useState, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useEditorStore } from "@/store/editorStore";
import ExportDialog from "@/components/editor/ExportDialog";
import Preview from "@/components/editor/Preview";
import { MOD, SHIFT } from "@/lib/platform";
import {
  ArrowLeft,
  Undo2,
  Redo2,
  ZoomIn,
  ZoomOut,
  Maximize,
  Maximize2,
  Minimize2,
  Play,
  Download,
  Check,
  Loader2,
  Copy,
  Trash2,
} from "lucide-react";

export default function Header({ saving, justSaved }) {
  const navigate = useNavigate();
  const [showExport, setShowExport] = useState(false);
  const [showPreview, setShowPreview] = useState(false);
  const [isFull, setIsFull] = useState(false);

  const [pseudoFull, setPseudoFull] = useState(false);

  useEffect(() => {
    const onFs = () => setIsFull(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", onFs);
    return () => document.removeEventListener("fullscreenchange", onFs);
  }, []);

  useEffect(() => {
    if (!pseudoFull) return;
    const onKey = (e) => {
      if (e.key === "Escape") setPseudoFull(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pseudoFull]);

  const toggleFullscreen = async () => {
    // Prefer real Fullscreen API. If the host blocks it (e.g. iframe sandbox
    // without allow="fullscreen"), gracefully fall back to a CSS pseudo-
    // fullscreen overlay that covers the entire viewport.
    if (document.fullscreenElement || pseudoFull) {
      if (document.fullscreenElement) {
        try { await document.exitFullscreen(); } catch (_) {}
      }
      setPseudoFull(false);
      return;
    }
    const target = document.documentElement;
    if (target.requestFullscreen) {
      try {
        await target.requestFullscreen();
        return;
      } catch (_) {
        // fall through to pseudo
      }
    }
    setPseudoFull(true);
  };

  // Pseudo-fullscreen: lift the entire #root over the viewport.
  useEffect(() => {
    const root = document.getElementById("root");
    if (!root) return;
    if (pseudoFull) {
      root.classList.add("mae-pseudo-fullscreen");
    } else {
      root.classList.remove("mae-pseudo-fullscreen");
    }
    return () => root.classList.remove("mae-pseudo-fullscreen");
  }, [pseudoFull]);

  const inFullView = isFull || pseudoFull;

  const project = useEditorStore((s) => s.project);
  const zoom = useEditorStore((s) => s.zoom);
  const ops = useEditorStore((s) => s.ops);
  const undo = useEditorStore((s) => s.undo);
  const redo = useEditorStore((s) => s.redo);
  const history = useEditorStore((s) => s.history);
  const future = useEditorStore((s) => s.future);
  const dirty = useEditorStore((s) => s.dirty);
  const selectedIds = useEditorStore((s) => s.selectedIds);

  const iconBtn =
    "p-2 rounded-md text-zinc-400 hover:text-white hover:bg-white/10 transition-colors disabled:opacity-30 disabled:hover:bg-transparent";

  return (
    <header className="h-14 shrink-0 border-b border-white/10 bg-black flex items-center justify-between px-3 z-30">
      <div className="flex items-center gap-1 min-w-0">
        <button onClick={() => navigate("/")} className={iconBtn} data-testid="back-btn">
          <ArrowLeft size={16} />
        </button>
        <div className="px-2 min-w-0">
          <div className="text-sm font-medium truncate max-w-[220px]">
            {project?.name || "Untitled"}
          </div>
          <div className="text-[10px] text-zinc-500 flex items-center gap-1 font-mono">
            {saving ? (
              <>
                <Loader2 size={9} className="animate-spin" /> saving…
              </>
            ) : dirty ? (
              "unsaved"
            ) : (
              <>
                <Check size={9} /> saved
              </>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-0.5">
        <button onClick={undo} disabled={!history.length} title={`Undo (${MOD} Z)`} className={iconBtn} data-testid="undo-btn">
          <Undo2 size={16} />
        </button>
        <button onClick={redo} disabled={!future.length} title={`Redo (${MOD} ${SHIFT} Z)`} className={iconBtn} data-testid="redo-btn">
          <Redo2 size={16} />
        </button>
        <div className="w-px h-5 bg-white/10 mx-1" />
        <button
          onClick={() => ops?.duplicateSelected()}
          disabled={!selectedIds.length}
          title={`Duplicate (${MOD} D)`}
          className={iconBtn}
          data-testid="header-duplicate-btn"
        >
          <Copy size={16} />
        </button>
        <button
          onClick={() => ops?.deleteSelected()}
          disabled={!selectedIds.length}
          title="Delete (Del)"
          className={iconBtn}
          data-testid="header-delete-btn"
        >
          <Trash2 size={16} />
        </button>
        <div className="w-px h-5 bg-white/10 mx-1" />
        <button onClick={() => ops?.zoomOut()} title={`Zoom out (${MOD} -)`} className={iconBtn} data-testid="zoom-out-btn">
          <ZoomOut size={16} />
        </button>
        <button
          onClick={() => ops?.resetZoom()}
          title={`Reset zoom (${SHIFT} 0)`}
          className="text-xs font-mono text-zinc-400 hover:text-white w-12 text-center"
          data-testid="zoom-level"
        >
          {Math.round(zoom * 100)}%
        </button>
        <button onClick={() => ops?.zoomIn()} title={`Zoom in (${MOD} +)`} className={iconBtn} data-testid="zoom-in-btn">
          <ZoomIn size={16} />
        </button>
        <button onClick={() => ops?.fitToScreen()} title={`Fit to screen (${SHIFT} 1)`} className={iconBtn} data-testid="fit-btn">
          <Maximize size={16} />
        </button>
      </div>

      <div className="flex items-center gap-2">
        {justSaved && (
          <span
            className="flex items-center gap-1 text-xs text-emerald-400 bg-emerald-500/10 border border-emerald-500/30 rounded-md px-2 py-1"
            data-testid="saved-indicator"
          >
            <Check size={12} /> Saved
          </span>
        )}
        <button
          onClick={toggleFullscreen}
          title="Fullscreen (F11)"
          className={iconBtn}
          data-testid="fullscreen-btn"
        >
          {isFull || pseudoFull ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
        <button
          onClick={() => setShowPreview(true)}
          title="Preview"
          className="flex items-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-zinc-800 rounded-md px-3 py-2 text-sm transition-colors"
          data-testid="preview-btn"
        >
          <Play size={14} /> Preview
        </button>
        <button
          onClick={() => setShowExport(true)}
          className="flex items-center gap-2 bg-white text-black hover:bg-zinc-200 rounded-md px-3.5 py-2 text-sm font-medium transition-colors"
          data-testid="export-btn"
        >
          <Download size={15} /> Export
        </button>
      </div>

      {showExport && <ExportDialog onClose={() => setShowExport(false)} />}
      {showPreview && <Preview onClose={() => setShowPreview(false)} />}
    </header>
  );
}
