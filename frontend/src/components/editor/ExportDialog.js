import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useEditorStore } from "@/store/editorStore";
import {
  exportHTML, exportHTMLCSS, exportTailwind,
  exportElementHTML, exportElementHTMLCSS, exportElementTailwind,
  resolveExportTarget,
} from "@/lib/exportUtils";
import {
  exportPng, exportJpeg, exportElementPng, exportElementJpeg, downloadDataUrl,
} from "@/lib/imageExport";
import { exportFigmaSvg, downloadText } from "@/lib/figmaExport";
import {
  X, Copy, Download, Check, Loader2, Figma,
  Image as ImageIcon, FileImage, Code2, Layers, Square,
} from "lucide-react";

const CODE_TABS = [
  { k: "html",    label: "HTML",       file: "design.html",         icon: Code2 },
  { k: "htmlcss", label: "HTML + CSS", file: "design.html",         icon: Code2 },
  { k: "tailwind",label: "Tailwind",   file: "design-tailwind.html",icon: Code2 },
];

const IMG_TABS = [
  { k: "png",   label: "PNG",   icon: ImageIcon  },
  { k: "jpeg",  label: "JPEG",  icon: FileImage  },
  { k: "figma", label: "Figma", icon: Figma      },
];

const FUTURE = ["React", "Next.js", "VS Code", "Claude", "ChatGPT", "Gemini"];

function ScaleSelector({ scale, setScale }) {
  return (
    <div className="flex items-center bg-black border border-white/10 rounded-md p-0.5">
      {[1, 2, 3].map((s) => (
        <button
          key={s}
          onClick={() => setScale(s)}
          className={`px-3 py-1 text-xs rounded-[5px] transition-colors ${
            scale === s ? "bg-white/10 text-white" : "text-zinc-500 hover:text-zinc-300"
          }`}
          data-testid={`scale-${s}x-btn`}
        >
          {s}x
        </button>
      ))}
    </div>
  );
}

export default function ExportDialog({ onClose }) {
  const ops = useEditorStore((s) => s.ops);
  const selectedIds = useEditorStore((s) => s.selectedIds);
  const pageBg = useEditorStore((s) => s.page?.background || "");
  const zoom = useEditorStore((s) => s.zoom);
  const hasSelection = selectedIds.length > 0;

  const [tab, setTab] = useState("html");
  const [scope, setScope] = useState("canvas"); // "canvas" | "selection"
  const [copied, setCopied] = useState(false);

  const [pngScale, setPngScale] = useState(2);
  const [pngTransparent, setPngTransparent] = useState(false);
  const [jpegScale, setJpegScale] = useState(2);
  const [jpegQuality, setJpegQuality] = useState(92);

  const [imgPreview, setImgPreview] = useState(null);
  const [imgBusy, setImgBusy] = useState(false);
  const [imgError, setImgError] = useState(null);

  const [svgText, setSvgText] = useState("");
  const [svgBusy, setSvgBusy] = useState(false);
  const [svgError, setSvgError] = useState(null);

  // Auto-switch scope when selection changes
  useEffect(() => {
    setScope(hasSelection ? "selection" : "canvas");
  }, [hasSelection]);

  const root = ops?.getPageRoot?.();

  // For code export (HTML/CSS/Tailwind): clone of selected element(s)
  const selectionClone = useMemo(() => {
    if (scope !== "selection" || !root) return null;
    return resolveExportTarget(root, selectedIds, zoom);
  }, [scope, root, selectedIds, zoom]);

  // For IMAGE export of a single selected element: bounds in pageRoot CSS coords.
  // We crop the LIVE pageRoot render instead of using a clone so that all CSS
  // class rules, computed styles and document context are preserved.
  const selectionBounds = useMemo(() => {
    if (scope !== "selection" || selectedIds.length !== 1 || !root) return null;
    const el = root.querySelector(`[data-mae-id="${selectedIds[0]}"]`);
    if (!el) return null;
    return {
      x: parseFloat(el.style.left)   || 0,
      y: parseFloat(el.style.top)    || 0,
      w: parseFloat(el.style.width)  || el.offsetWidth  || 0,
      h: parseFloat(el.style.height) || el.offsetHeight || 0,
    };
  }, [scope, root, selectedIds]);

  // ---- CODE preview
  const code = useMemo(() => {
    if (!["html", "htmlcss", "tailwind"].includes(tab)) return "";
    try {
      if (selectionClone) {
        if (tab === "html")     return exportElementHTML(selectionClone.cloneNode(true));
        if (tab === "htmlcss")  return exportElementHTMLCSS(selectionClone.cloneNode(true));
        if (tab === "tailwind") return exportElementTailwind(selectionClone.cloneNode(true));
      }
      if (!root) return "";
      if (tab === "html")     return exportHTML(root);
      if (tab === "htmlcss")  return exportHTMLCSS(root);
      if (tab === "tailwind") return exportTailwind(root);
      return "";
    } catch (e) {
      return `/* Export error: ${e.message} */`;
    }
  }, [tab, root, selectionClone]);

  // ---- Image preview generation
  useEffect(() => {
    if (!root || (tab !== "png" && tab !== "jpeg")) return;
    let cancelled = false;
    setImgBusy(true);
    setImgError(null);
    (async () => {
      try {
        let dataUrl;
        // Use canvas page background if set; PNG falls back to transparent,
        // JPEG falls back to white (JPEG has no alpha channel).
        const pngBg = pngTransparent ? undefined : (pageBg || undefined);
        const jpegBg = pageBg || "#ffffff";
        if (selectionBounds) {
          // Single element: crop the live canvas render to the element's bounds.
          // This preserves full CSS / document context — no off-screen clone needed.
          dataUrl = tab === "png"
            ? await exportPng(root,  { scale: pngScale, backgroundColor: pngBg, crop: selectionBounds })
            : await exportJpeg(root, { scale: jpegScale, quality: jpegQuality / 100, backgroundColor: jpegBg, crop: selectionBounds });
        } else if (selectionClone) {
          // Multi-element: use wrapper clone (positioned absolutely within a tight div)
          const clone = selectionClone.cloneNode(true);
          dataUrl = tab === "png"
            ? await exportElementPng(clone,  { scale: pngScale, backgroundColor: pngBg })
            : await exportElementJpeg(clone, { scale: jpegScale, quality: jpegQuality / 100, backgroundColor: jpegBg });
        } else {
          // Full canvas
          dataUrl = tab === "png"
            ? await exportPng(root,  { scale: pngScale, backgroundColor: pngBg })
            : await exportJpeg(root, { scale: jpegScale, quality: jpegQuality / 100, backgroundColor: jpegBg });
        }
        if (!cancelled) setImgPreview(dataUrl);
      } catch (e) {
        if (!cancelled) setImgError(e.message || "Export failed");
      } finally {
        if (!cancelled) setImgBusy(false);
      }
    })();
    return () => { cancelled = true; };
  }, [tab, root, selectionClone, selectionBounds, pngScale, pngTransparent, jpegScale, jpegQuality]);

  // ---- Figma SVG generation (always whole canvas)
  useEffect(() => {
    if (!root || tab !== "figma") return;
    let cancelled = false;
    setSvgBusy(true);
    setSvgError(null);
    (async () => {
      try {
        const svg = await exportFigmaSvg(root);
        if (!cancelled) setSvgText(svg);
      } catch (e) {
        if (!cancelled) setSvgError(e.message || "Figma export failed");
      } finally {
        if (!cancelled) setSvgBusy(false);
      }
    })();
    return () => { cancelled = true; };
  }, [tab, root]);

  const copyCode = async () => {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    toast.success("Copied to clipboard");
    setTimeout(() => setCopied(false), 1500);
  };

  const downloadCode = () => {
    const t = CODE_TABS.find((x) => x.k === tab);
    const blob = new Blob([code], { type: "text/html" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = t.file;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadImg = () => {
    if (!imgPreview) return;
    downloadDataUrl(imgPreview, tab === "png" ? "design.png" : "design.jpg");
    toast.success(`${tab.toUpperCase()} downloaded`);
  };

  const downloadSvg = () => {
    if (!svgText) return;
    downloadText(svgText, "design.svg", "image/svg+xml");
    toast.success("SVG downloaded — drag into Figma");
  };

  const copySvg = async () => {
    if (!svgText) return;
    await navigator.clipboard.writeText(svgText);
    setCopied(true);
    toast.success("SVG copied — paste into Figma (Ctrl+V)");
    setTimeout(() => setCopied(false), 1500);
  };

  const tabBtn = (t) => {
    const active = tab === t.k;
    const Icon = t.icon;
    return (
      <button
        key={t.k}
        onClick={() => setTab(t.k)}
        className={`flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-md transition-colors ${
          active ? "bg-white text-black" : "text-zinc-400 hover:bg-white/10 hover:text-zinc-200"
        }`}
        data-testid={`export-tab-${t.k}`}
      >
        <Icon size={13} /> {t.label}
      </button>
    );
  };

  const isCode = ["html", "htmlcss", "tailwind"].includes(tab);
  const isImg  = tab === "png" || tab === "jpeg";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
      <div
        className="w-full max-w-4xl h-[82vh] bg-[#121212] border border-white/10 rounded-lg shadow-2xl flex flex-col"
        data-testid="export-dialog"
      >
        {/* Tab bar */}
        <div className="flex items-center justify-between h-14 px-4 border-b border-white/10 shrink-0 gap-3">
          <div className="flex items-center gap-1 flex-wrap">
            {CODE_TABS.map(tabBtn)}
            <span className="mx-1 w-px h-5 bg-white/10" />
            {IMG_TABS.map(tabBtn)}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {isCode && (
              <>
                <button
                  onClick={copyCode}
                  className="flex items-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-zinc-800 rounded-md px-3 py-1.5 text-xs transition-colors"
                  data-testid="copy-code-btn"
                >
                  {copied ? <Check size={13} /> : <Copy size={13} />} Copy
                </button>
                <button
                  onClick={downloadCode}
                  className="flex items-center gap-1.5 bg-white text-black hover:bg-zinc-200 rounded-md px-3 py-1.5 text-xs font-medium transition-colors"
                  data-testid="download-code-btn"
                >
                  <Download size={13} /> Download
                </button>
              </>
            )}
            {isImg && (
              <button
                onClick={downloadImg}
                disabled={!imgPreview || imgBusy}
                className="flex items-center gap-1.5 bg-white text-black hover:bg-zinc-200 disabled:opacity-40 rounded-md px-3 py-1.5 text-xs font-medium transition-colors"
                data-testid="download-image-btn"
              >
                {imgBusy ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />} Download
              </button>
            )}
            {tab === "figma" && (
              <>
                <button
                  onClick={copySvg}
                  disabled={!svgText || svgBusy}
                  className="flex items-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-zinc-800 disabled:opacity-40 rounded-md px-3 py-1.5 text-xs transition-colors"
                  data-testid="copy-svg-btn"
                >
                  {copied ? <Check size={13} /> : <Copy size={13} />} Copy SVG
                </button>
                <button
                  onClick={downloadSvg}
                  disabled={!svgText || svgBusy}
                  className="flex items-center gap-1.5 bg-white text-black hover:bg-zinc-200 disabled:opacity-40 rounded-md px-3 py-1.5 text-xs font-medium transition-colors"
                  data-testid="download-svg-btn"
                >
                  {svgBusy ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />} Download .svg
                </button>
              </>
            )}
            <button onClick={onClose} className="text-zinc-400 hover:text-white p-1.5 rounded-md hover:bg-white/10" data-testid="export-close-btn">
              <X size={16} />
            </button>
          </div>
        </div>

        {/* Scope selector — shown when elements are selected (except Figma tab) */}
        {hasSelection && tab !== "figma" && (
          <div className="flex items-center gap-2 px-4 py-2.5 border-b border-white/10 shrink-0 bg-[#0e0e0e]" data-testid="export-scope">
            <span className="text-[11px] text-zinc-500 uppercase tracking-wider font-medium mr-1">Export</span>
            <button
              onClick={() => setScope("canvas")}
              className={`flex items-center gap-1.5 px-3 py-1 text-xs rounded-md border transition-colors ${
                scope === "canvas"
                  ? "bg-white/10 border-white/20 text-white"
                  : "border-transparent text-zinc-500 hover:text-zinc-300 hover:bg-white/5"
              }`}
              data-testid="scope-canvas-btn"
            >
              <Square size={12} /> Entire Canvas
            </button>
            <button
              onClick={() => setScope("selection")}
              className={`flex items-center gap-1.5 px-3 py-1 text-xs rounded-md border transition-colors ${
                scope === "selection"
                  ? "bg-blue-500/20 border-blue-500/50 text-blue-300"
                  : "border-transparent text-zinc-500 hover:text-zinc-300 hover:bg-white/5"
              }`}
              data-testid="scope-selection-btn"
            >
              <Layers size={12} />
              Selected ({selectedIds.length} element{selectedIds.length !== 1 ? "s" : ""})
            </button>
          </div>
        )}

        {/* Settings strip */}
        {isImg && (
          <div className="flex items-center gap-4 px-4 py-3 border-b border-white/10 text-xs text-zinc-400 shrink-0" data-testid="export-settings">
            <div className="flex items-center gap-2">
              <span className="text-zinc-500">Scale</span>
              <ScaleSelector
                scale={tab === "png" ? pngScale : jpegScale}
                setScale={tab === "png" ? setPngScale : setJpegScale}
              />
            </div>
            {tab === "png" ? (
              <label className="flex items-center gap-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={pngTransparent}
                  onChange={(e) => setPngTransparent(e.target.checked)}
                  className="accent-white"
                  data-testid="png-transparent-checkbox"
                />
                Transparent background
              </label>
            ) : (
              <div className="flex items-center gap-2 flex-1 max-w-xs">
                <span className="text-zinc-500">Quality</span>
                <input
                  type="range"
                  min={80}
                  max={100}
                  value={jpegQuality}
                  onChange={(e) => setJpegQuality(+e.target.value)}
                  className="flex-1 accent-white"
                  data-testid="jpeg-quality-slider"
                />
                <span className="font-mono w-8 text-right">{jpegQuality}</span>
              </div>
            )}
          </div>
        )}

        {/* Body */}
        {isCode && (
          <pre
            className="flex-1 overflow-auto p-5 text-xs font-mono text-zinc-300 leading-relaxed"
            data-testid="export-code"
          >
            {code}
          </pre>
        )}

        {isImg && (
          <div
            className="flex-1 overflow-auto flex flex-col items-center justify-center bg-[#0A0A0A] p-6"
            data-testid="export-image-preview"
            style={{
              backgroundImage:
                pngTransparent && tab === "png"
                  ? "linear-gradient(45deg,#1a1a1a 25%,transparent 25%),linear-gradient(-45deg,#1a1a1a 25%,transparent 25%),linear-gradient(45deg,transparent 75%,#1a1a1a 75%),linear-gradient(-45deg,transparent 75%,#1a1a1a 75%)"
                  : undefined,
              backgroundSize: "20px 20px",
              backgroundPosition: "0 0, 0 10px, 10px -10px, -10px 0",
            }}
          >
            {imgBusy && (
              <div className="text-zinc-500 flex items-center gap-2 text-sm">
                <Loader2 size={16} className="animate-spin" /> Rendering preview…
              </div>
            )}
            {!imgBusy && imgError && (
              <div className="text-red-400 text-sm">{imgError}</div>
            )}
            {!imgBusy && !imgError && imgPreview && (
              <img
                src={imgPreview}
                alt="export preview"
                className="max-w-full max-h-full shadow-2xl"
                style={{ background: tab === "png" && pngTransparent ? "transparent" : "#fff" }}
              />
            )}
          </div>
        )}

        {tab === "figma" && (
          <div className="flex-1 overflow-auto p-6" data-testid="export-figma-panel">
            <div className="max-w-2xl mx-auto space-y-5">
              <div className="rounded-lg border border-white/10 bg-[#0A0A0A] p-5">
                <h3 className="text-sm font-medium tracking-tight mb-2 flex items-center gap-2">
                  <Figma size={15} /> Open in Figma — editable layers
                </h3>
                <p className="text-xs text-zinc-400 leading-relaxed">
                  We export your design as a native SVG with separate layers for each element —
                  Figma converts it into editable frames, rectangles, and text on import.
                </p>
                <ol className="mt-4 space-y-2 text-xs text-zinc-300 list-decimal list-inside">
                  <li>Click <span className="font-medium">Download .svg</span> (or Copy SVG).</li>
                  <li>In Figma: <span className="font-medium">File → Place image…</span> or drag the file onto the canvas.</li>
                  <li>Figma instantly breaks it into editable layers.</li>
                </ol>
              </div>

              <div
                className="rounded-lg border border-white/10 bg-white overflow-hidden"
                data-testid="figma-svg-preview"
                style={{ minHeight: 240 }}
              >
                {svgBusy && (
                  <div className="h-60 flex items-center justify-center text-zinc-500 text-sm gap-2">
                    <Loader2 size={16} className="animate-spin" /> Generating layered SVG…
                  </div>
                )}
                {!svgBusy && svgError && (
                  <div className="h-60 flex items-center justify-center text-red-500 text-sm">{svgError}</div>
                )}
                {!svgBusy && !svgError && svgText && (
                  <div className="w-full overflow-auto p-4" dangerouslySetInnerHTML={{ __html: svgText }} />
                )}
              </div>

              <div className="text-[11px] text-zinc-500">
                Coming soon: <span className="text-zinc-400">{FUTURE.join(" · ")}</span>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
