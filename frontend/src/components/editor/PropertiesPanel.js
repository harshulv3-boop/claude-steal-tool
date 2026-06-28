import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useEditorStore } from "@/store/editorStore";
import { api } from "@/lib/api";
import { fileToDataUrl } from "@/lib/file";
import FontPicker from "@/components/editor/FontPicker";
import ColorPicker from "@/components/editor/ColorPicker";
import { loadGoogleFont, readableFamily } from "@/lib/fonts";
import {
  Sparkles,
  Loader2,
  Trash2,
  Copy,
  Upload,
  ImageOff,
  MousePointerSquareDashed,
  Lock,
  Unlock,
  AlignStartHorizontal,
  AlignCenterHorizontal,
  AlignEndHorizontal,
  AlignStartVertical,
  AlignCenterVertical,
  AlignEndVertical,
  AlignHorizontalDistributeCenter,
  AlignVerticalDistributeCenter,
} from "lucide-react";

// Tags that should display typography controls even without a data-mae-type
const TEXT_LIKE_TAGS = new Set(["P","SPAN","H1","H2","H3","H4","H5","H6","LABEL","A","BUTTON"]);

const rgbToHex = (rgb) => {
  if (!rgb) return "#000000";
  if (rgb.startsWith("#")) return rgb;
  const m = rgb.match(/\d+/g);
  if (!m) return "#000000";
  const [r, g, b] = m.map(Number);
  return "#" + [r, g, b].map((x) => x.toString(16).padStart(2, "0")).join("");
};

const num = (v) => {
  const n = parseFloat(v);
  return isNaN(n) ? "" : Math.round(n);
};

function Section({ title, children }) {
  return (
    <div className="border-b border-white/10 px-4 py-3.5">
      <div className="text-[10px] font-medium tracking-wider uppercase text-zinc-500 mb-3">
        {title}
      </div>
      <div className="space-y-2.5">{children}</div>
    </div>
  );
}

function Row({ label, children }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-xs text-zinc-500 w-20 shrink-0">{label}</span>
      <div className="flex-1 flex items-center gap-1.5">{children}</div>
    </div>
  );
}

const inputCls =
  "w-full bg-black border border-white/10 text-white rounded px-2 py-1 text-xs focus:border-white/30 outline-none";

const batchStart = () => useEditorStore.getState().startBatch?.();
const batchEnd = () => useEditorStore.getState().endBatch?.();

function NumInput({ value, onChange, suffix = "px", testid }) {
  return (
    <div className="relative flex-1">
      <input
        type="number"
        value={value}
        onFocus={batchStart}
        onBlur={batchEnd}
        onChange={(e) => onChange(e.target.value)}
        className={inputCls + " pr-6"}
        data-testid={testid}
      />
      <span className="absolute right-2 top-1/2 -translate-y-1/2 text-[10px] text-zinc-600">
        {suffix}
      </span>
    </div>
  );
}

function ColorInput({ value, onChange, opacity, onOpacityChange, testid }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const safeVal = (value && /^#[0-9a-fA-F]{6}$/.test(value)) ? value : "#000000";

  return (
    <div className="flex items-center gap-1.5 flex-1">
      <button
        ref={ref}
        onClick={() => { batchStart(); setOpen(true); }}
        className="w-7 h-7 rounded border border-white/10 shrink-0 cursor-pointer"
        style={{ background: safeVal }}
        data-testid={testid}
        title={safeVal}
      />
      <input
        value={(value || "").replace("#", "").toUpperCase()}
        onFocus={batchStart}
        onBlur={batchEnd}
        onChange={(e) => {
          const hex = "#" + e.target.value.replace(/[^0-9A-Fa-f]/g, "").slice(0, 6);
          if (/^#[0-9A-Fa-f]{6}$/.test(hex)) onChange(hex);
        }}
        className={inputCls + " font-mono"}
        data-testid={`${testid}-text`}
      />
      {open && (
        <ColorPicker
          value={safeVal}
          onChange={onChange}
          opacity={opacity}
          onOpacityChange={onOpacityChange}
          onClose={() => { setOpen(false); batchEnd(); }}
          anchor={ref.current}
        />
      )}
    </div>
  );
}

// ── Alignment buttons ─────────────────────────────────────────────────────────
// Works for single or multi selection. Uses screen coordinates so it handles
// elements in different parent containers correctly.
function AlignButtons({ ids, ops }) {
  const zoom = useEditorStore((s) => s.zoom);

  const align = (type) => {
    const root = ops?.getPageRoot?.();
    if (!root || !ids?.length) return;
    const z = zoom;

    const items = ids
      .map((id) => {
        const el = root.querySelector(`[data-mae-id="${id}"]`);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        const pr = el.parentElement?.getBoundingClientRect() || r;
        return { el, r, pr };
      })
      .filter(Boolean);

    if (!items.length) return;

    // Single element: align within its parent. Multiple: align within selection bounds.
    const isSingle = items.length === 1;
    const minL = isSingle ? items[0].pr.left  : Math.min(...items.map((i) => i.r.left));
    const minT = isSingle ? items[0].pr.top   : Math.min(...items.map((i) => i.r.top));
    const maxR = isSingle ? items[0].pr.right  : Math.max(...items.map((i) => i.r.right));
    const maxB = isSingle ? items[0].pr.bottom : Math.max(...items.map((i) => i.r.bottom));
    const cX = (minL + maxR) / 2;
    const cY = (minT + maxB) / 2;

    // For distribute, sort by position
    const sortedH = [...items].sort((a, b) => a.r.left - b.r.left);
    const sortedV = [...items].sort((a, b) => a.r.top - b.r.top);

    items.forEach(({ el, r, pr }) => {
      let tL = r.left;
      let tT = r.top;

      if (type === "left")         tL = minL;
      else if (type === "centerH") tL = cX - r.width / 2;
      else if (type === "right")   tL = maxR - r.width;
      else if (type === "top")     tT = minT;
      else if (type === "centerV") tT = cY - r.height / 2;
      else if (type === "bottom")  tT = maxB - r.height;
      else if (type === "distribH") {
        // equal spacing horizontally
        const totalW = sortedH.reduce((s, i) => s + i.r.width, 0);
        const gap = (maxR - minL - totalW) / Math.max(1, sortedH.length - 1);
        let cursor = minL;
        sortedH.forEach((item) => {
          item._tL = cursor;
          cursor += item.r.width + gap;
        });
        const me = sortedH.find((i) => i.el === el);
        if (me?._tL !== undefined) tL = me._tL;
      } else if (type === "distribV") {
        const totalH = sortedV.reduce((s, i) => s + i.r.height, 0);
        const gap = (maxB - minT - totalH) / Math.max(1, sortedV.length - 1);
        let cursor = minT;
        sortedV.forEach((item) => {
          item._tT = cursor;
          cursor += item.r.height + gap;
        });
        const me = sortedV.find((i) => i.el === el);
        if (me?._tT !== undefined) tT = me._tT;
      }

      const newX = Math.round((tL - pr.left) / z);
      const newY = Math.round((tT - pr.top) / z);
      el.dataset.maeX = newX;
      el.dataset.maeY = newY;
      el.style.transform = `translate(${newX}px, ${newY}px)`;
    });

    ops.commit?.();
    requestAnimationFrame(() => ops.recompute?.());
  };

  const btnCls = "p-1.5 rounded text-zinc-500 hover:text-white hover:bg-white/10 transition-colors";

  return (
    <div className="flex items-center gap-0.5 px-4 py-2 border-b border-white/[0.06]">
      <button className={btnCls} title="Align left"              onClick={() => align("left")}>    <AlignStartVertical size={14} /></button>
      <button className={btnCls} title="Align center"            onClick={() => align("centerH")}> <AlignCenterVertical size={14} /></button>
      <button className={btnCls} title="Align right"             onClick={() => align("right")}>   <AlignEndVertical size={14} /></button>
      <div className="w-px h-4 bg-white/10 mx-1" />
      <button className={btnCls} title="Align top"               onClick={() => align("top")}>     <AlignStartHorizontal size={14} /></button>
      <button className={btnCls} title="Align middle"            onClick={() => align("centerV")}> <AlignCenterHorizontal size={14} /></button>
      <button className={btnCls} title="Align bottom"            onClick={() => align("bottom")}>  <AlignEndHorizontal size={14} /></button>
      {ids?.length > 1 && (
        <>
          <div className="w-px h-4 bg-white/10 mx-1" />
          <button className={btnCls} title="Distribute horizontally" onClick={() => align("distribH")}><AlignHorizontalDistributeCenter size={14} /></button>
          <button className={btnCls} title="Distribute vertically"   onClick={() => align("distribV")}><AlignVerticalDistributeCenter size={14} /></button>
        </>
      )}
    </div>
  );
}

const SHADOWS = {
  none: "none",
  sm: "0 1px 2px rgba(0,0,0,0.08)",
  md: "0 4px 6px rgba(0,0,0,0.1)",
  lg: "0 10px 20px rgba(0,0,0,0.15)",
  xl: "0 20px 40px rgba(0,0,0,0.2)",
};

function PageColorInput({ value, onChange }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const displayVal = (value && /^#[0-9a-fA-F]{6}$/.test(value)) ? value : null;

  return (
    <div className="flex items-center gap-1.5">
      <button
        ref={ref}
        onClick={() => { batchStart(); setOpen(true); }}
        className="w-7 h-7 rounded border border-white/10 shrink-0 cursor-pointer relative overflow-hidden"
        style={displayVal ? { background: displayVal } : {}}
        title="Canvas background color"
        data-testid="page-color"
      >
        {!displayVal && (
          <div style={{ position: "absolute", inset: 0, background: "repeating-linear-gradient(45deg,#555 0,#555 2px,transparent 0,transparent 50%)", backgroundSize: "6px 6px" }} />
        )}
      </button>
      <input
        type="text"
        value={(value || "").replace("#", "").toUpperCase()}
        onFocus={batchStart}
        onBlur={batchEnd}
        onChange={(e) => {
          const hex = "#" + e.target.value.replace(/[^0-9A-Fa-f]/g, "").slice(0, 6);
          if (/^#[0-9A-Fa-f]{6}$/.test(hex)) onChange(hex);
          if (e.target.value === "") onChange("");
        }}
        placeholder="Canvas color…"
        className="flex-1 bg-black border border-white/10 rounded px-2 py-1 text-xs text-white font-mono outline-none focus:border-white/30"
        data-testid="page-color-hex"
      />
      {open && (
        <ColorPicker
          value={displayVal || "#131315"}
          onChange={onChange}
          onClose={() => { setOpen(false); batchEnd(); }}
          anchor={ref.current}
        />
      )}
    </div>
  );
}

export default function PropertiesPanel() {
  const selectedId = useEditorStore((s) => s.selectedId);
  const selectedIds = useEditorStore((s) => s.selectedIds);
  const ops = useEditorStore((s) => s.ops);
  const aiBusy = useEditorStore((s) => s.aiBusy);
  const setAiBusy = useEditorStore((s) => s.setAiBusy);
  const liveSize = useEditorStore((s) => s.liveSize);
  const aspectLocked = useEditorStore((s) => s.aspectLocked);
  const setAspectLocked = useEditorStore((s) => s.setAspectLocked);
  const page = useEditorStore((s) => s.page);
  const setPage = useEditorStore((s) => s.setPage);

  const [v, setV] = useState(null);
  const [tag, setTag] = useState("");
  const [maeType, setMaeType] = useState(""); // data-mae-type of selected element
  const [prompt, setPrompt] = useState("");
  const imgInputRef = useRef(null);
  const promptRef = useRef(null);

  const getEl = () => ops?.getEl?.(selectedId);

  const read = () => {
    const el = getEl();
    if (!el) {
      setV(null);
      return;
    }
    const cs = getComputedStyle(el);
    setTag(el.tagName);
    setMaeType(el.dataset?.maeType || "");
    setV({
      x: num(el.dataset.maeX || 0),
      y: num(el.dataset.maeY || 0),
      width: el.style.width ? num(el.style.width) : num(cs.width),
      height: el.style.height ? num(el.style.height) : num(cs.height),
      padding: num(cs.paddingTop),
      margin: num(cs.marginTop),
      fontFamily: el.style.fontFamily || "inherit",
      fontSize: num(cs.fontSize),
      fontWeight: num(cs.fontWeight) || 400,
      lineHeight: cs.lineHeight === "normal" ? "" : num(cs.lineHeight),
      letterSpacing: cs.letterSpacing === "normal" ? 0 : parseFloat(cs.letterSpacing) || 0,
      textAlign: cs.textAlign || "left",
      color: rgbToHex(cs.color),
      bg: rgbToHex(cs.backgroundColor),
      borderColor: rgbToHex(cs.borderColor),
      radius: num(cs.borderTopLeftRadius),
      shadow: el.style.boxShadow || "none",
      opacity: cs.opacity || "1",
      blur: (el.style.filter.match(/blur\((\d+)px\)/) || [, 0])[1],
      src: el.tagName === "IMG" ? el.getAttribute("src") || "" : "",
    });
  };

  useEffect(() => {
    read();
    setAspectLocked(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  // Update W/H/X/Y live while a resize drag is in progress
  useEffect(() => {
    if (!liveSize || liveSize.id !== selectedId) return;
    setV((prev) =>
      prev
        ? { ...prev, width: liveSize.w, height: liveSize.h, x: liveSize.x, y: liveSize.y }
        : prev
    );
  }, [liveSize, selectedId]);

  // Ctrl/Cmd + K focuses the AI prompt
  useEffect(() => {
    const focusAi = () => promptRef.current?.focus();
    window.addEventListener("mae:focus-ai", focusAi);
    return () => window.removeEventListener("mae:focus-ai", focusAi);
  }, []);

  const apply = (fn) => {
    const el = getEl();
    if (!el) return;
    fn(el);
    ops.commit();
    ops.recompute();
  };

  const set = (key, cssProp, val, unit = "") => {
    setV((p) => ({ ...p, [key]: val }));
    apply((el) => {
      if (val === "" || val === null) el.style.removeProperty(cssProp);
      else el.style.setProperty(cssProp, `${val}${unit}`);
    });
  };

  const runAi = async () => {
    const el = getEl();
    if (!el || !prompt.trim()) return;
    setAiBusy(true);
    try {
      const { data } = await api.post("/ai/edit", {
        html: el.outerHTML,
        prompt: prompt.trim(),
      });
      ops.replaceSelectedHtml(data.html);
      setPrompt("");
      toast.success("Element updated by AI");
    } catch (e) {
      toast.error(e?.response?.data?.detail || "AI edit failed");
    } finally {
      setAiBusy(false);
    }
  };

  if (selectedIds.length > 1) {
    const root = ops?.getPageRoot?.();

    const getShared = (fn) => {
      if (!root) return "";
      const vals = selectedIds
        .map((sid) => { const el = root.querySelector(`[data-mae-id="${sid}"]`); return el ? fn(el) : null; })
        .filter((v) => v !== null);
      if (!vals.length) return "";
      return vals.every((v) => v === vals[0]) ? vals[0] : "mixed";
    };

    const applyAll = (fn) => {
      if (!root) return;
      selectedIds.forEach((sid) => { const el = root.querySelector(`[data-mae-id="${sid}"]`); if (el) fn(el); });
      ops.commit();
      ops.recompute();
    };

    const setAll = (cssProp, val, unit = "") =>
      applyAll((el) => {
        if (val === "" || val === null) el.style.removeProperty(cssProp);
        else el.style.setProperty(cssProp, `${val}${unit}`);
      });

    const sharedBg = getShared((el) => rgbToHex(getComputedStyle(el).backgroundColor));
    const sharedColor = getShared((el) => rgbToHex(getComputedStyle(el).color));
    const sharedRadius = getShared((el) => String(num(getComputedStyle(el).borderTopLeftRadius)));
    const sharedOpacity = getShared((el) => getComputedStyle(el).opacity || "1");
    const sharedFontSize = getShared((el) => String(num(getComputedStyle(el).fontSize)));
    const sharedFontWeight = getShared((el) => String(num(getComputedStyle(el).fontWeight) || 400));
    const sharedBorderColor = getShared((el) => rgbToHex(getComputedStyle(el).borderColor));

    return (
      <aside
        className="w-[320px] shrink-0 bg-[#121212] border-l border-white/10 flex flex-col h-full"
        data-testid="properties-panel"
      >
        <div className="h-10 border-b border-white/10 flex items-center px-4">
          <span className="text-[11px] font-medium tracking-wider uppercase text-zinc-400">
            {selectedIds.length} selected
          </span>
        </div>
        <AlignButtons ids={selectedIds} ops={ops} />
        <div className="flex gap-2 px-4 py-3 border-b border-white/10">
          <button
            onClick={() => ops.duplicateSelected()}
            className="flex-1 flex items-center justify-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-zinc-800 rounded-md py-1.5 text-xs transition-colors"
            data-testid="multi-duplicate-btn"
          >
            <Copy size={13} /> Duplicate
          </button>
          <button
            onClick={() => ops.deleteSelected()}
            className="flex-1 flex items-center justify-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-red-500/10 hover:text-red-400 rounded-md py-1.5 text-xs transition-colors"
            data-testid="multi-delete-btn"
          >
            <Trash2 size={13} /> Delete
          </button>
        </div>
        <div className="flex-1 overflow-y-auto">
          <Section title="Colors">
            <Row label="Fill">
              <ColorInput
                value={sharedBg === "mixed" ? "#000000" : sharedBg || "#000000"}
                onChange={(val) => setAll("background-color", val)}
                testid="multi-prop-bg"
              />
            </Row>
            <Row label="Text">
              <ColorInput
                value={sharedColor === "mixed" ? "#000000" : sharedColor || "#000000"}
                onChange={(val) => setAll("color", val)}
                testid="multi-prop-color"
              />
            </Row>
            <Row label="Border">
              <ColorInput
                value={sharedBorderColor === "mixed" ? "#000000" : sharedBorderColor || "#000000"}
                onChange={(val) => setAll("border-color", val)}
                testid="multi-prop-border"
              />
            </Row>
          </Section>
          <Section title="Effects">
            <Row label="Radius">
              <NumInput
                value={sharedRadius === "mixed" ? "" : sharedRadius}
                onChange={(val) => setAll("border-radius", val, "px")}
                testid="multi-prop-radius"
              />
            </Row>
            <Row label="Opacity">
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={sharedOpacity === "mixed" ? "1" : sharedOpacity || "1"}
                onPointerDown={batchStart}
                onPointerUp={batchEnd}
                onChange={(e) => setAll("opacity", e.target.value)}
                className="flex-1 accent-white"
                data-testid="multi-prop-opacity"
              />
              <span className="text-[10px] text-zinc-500 w-8">
                {sharedOpacity === "mixed" ? "—" : `${Math.round(Number(sharedOpacity) * 100)}%`}
              </span>
            </Row>
          </Section>
          <Section title="Typography">
            <Row label="Size">
              <NumInput
                value={sharedFontSize === "mixed" ? "" : sharedFontSize}
                onChange={(val) => setAll("font-size", val, "px")}
                testid="multi-prop-fontsize"
              />
            </Row>
            <Row label="Weight">
              <select
                value={sharedFontWeight === "mixed" ? "" : sharedFontWeight || "400"}
                onChange={(e) => setAll("font-weight", e.target.value)}
                className={inputCls}
                data-testid="multi-prop-weight"
              >
                {sharedFontWeight === "mixed" && <option value="" className="bg-zinc-900">Mixed</option>}
                {[100, 200, 300, 400, 500, 600, 700, 800, 900].map((w) => (
                  <option key={w} value={w} className="bg-zinc-900">{w}</option>
                ))}
              </select>
            </Row>
          </Section>
        </div>
      </aside>
    );
  }

  // Text properties are shown only for text-typed elements
  const isText = maeType === "text" || (!maeType && TEXT_LIKE_TAGS.has(tag));

  return (
    <aside
      className="w-[320px] shrink-0 bg-[#121212] border-l border-white/10 flex flex-col h-full"
      data-testid="properties-panel"
    >
      <div className="h-10 border-b border-white/10 flex items-center px-4">
        <span className="text-[11px] font-medium tracking-wider uppercase text-zinc-400">
          {v ? `${tag.toLowerCase()} properties` : "Properties"}
        </span>
      </div>

      {!v ? (
        /* ── Empty state: Page settings ─────────────────────────── */
        <div className="flex-1 overflow-y-auto">
          {/* Page section */}
          <div className="border-b border-white/10 px-4 py-3.5">
            <div className="text-[10px] font-medium tracking-wider uppercase text-zinc-500 mb-3">
              Page
            </div>
            <PageColorInput
              value={page.background || ""}
              onChange={(hex) => setPage({ background: hex })}
            />
          </div>

          {/* Hint */}
          <div className="px-4 py-4 flex flex-col items-center text-center gap-2 text-zinc-700">
            <MousePointerSquareDashed size={22} />
            <p className="text-[11px]">Select an element to edit its properties.</p>
          </div>

        </div>
      ) : (
        <div className="flex-1 overflow-y-auto">

          {/* AI EDIT */}
          <div className="border-b border-white/10 px-4 py-3.5">
            <div className="flex items-center gap-1.5 text-[10px] font-medium tracking-wider uppercase text-yellow-500 mb-2.5">
              <Sparkles size={12} /> AI edit
            </div>
            <textarea
              ref={promptRef}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  runAi();
                } else if (e.key === "Escape") {
                  e.preventDefault();
                  e.currentTarget.blur();
                }
              }}
              placeholder="e.g. Make this button modern, like Stripe  ·  ⌘K"
              rows={2}
              className="w-full bg-black border border-white/10 rounded-md px-2.5 py-2 text-xs focus:border-yellow-500/50 outline-none resize-none"
              data-testid="ai-prompt-input"
            />
            <button
              onClick={runAi}
              disabled={aiBusy || !prompt.trim()}
              className="mt-2 w-full flex items-center justify-center gap-2 bg-gradient-to-r from-yellow-500/20 to-yellow-500/10 border border-yellow-500/50 text-yellow-500 hover:bg-yellow-500/30 disabled:opacity-40 rounded-md py-1.5 text-xs font-medium transition-all"
              data-testid="ai-apply-btn"
            >
              {aiBusy ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
              {aiBusy ? "Applying…" : "Apply to selected"}
            </button>
          </div>

          {/* quick actions */}
          <div className="flex gap-2 px-4 py-3 border-b border-white/10">
            <button
              onClick={() => ops.duplicateSelected()}
              className="flex-1 flex items-center justify-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-zinc-800 rounded-md py-1.5 text-xs transition-colors"
              data-testid="duplicate-btn"
            >
              <Copy size={13} /> Duplicate
            </button>
            <button
              onClick={() => ops.deleteSelected()}
              className="flex-1 flex items-center justify-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-red-500/10 hover:text-red-400 rounded-md py-1.5 text-xs transition-colors"
              data-testid="delete-btn"
            >
              <Trash2 size={13} /> Delete
            </button>
          </div>

          {/* IMAGE controls */}
          {tag === "IMG" && (
            <Section title="Image">
              <input
                ref={imgInputRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  const url = await fileToDataUrl(f);
                  setV((p) => ({ ...p, src: url }));
                  apply((el) => el.setAttribute("src", url));
                }}
                data-testid="img-file-input"
              />
              <div className="flex gap-2">
                <button
                  onClick={() => imgInputRef.current?.click()}
                  className="flex-1 flex items-center justify-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-zinc-800 rounded-md py-1.5 text-xs"
                  data-testid="replace-img-btn"
                >
                  <Upload size={13} /> Replace
                </button>
                <button
                  onClick={() => ops.deleteSelected()}
                  className="flex-1 flex items-center justify-center gap-1.5 bg-zinc-900 border border-white/10 hover:bg-red-500/10 hover:text-red-400 rounded-md py-1.5 text-xs"
                  data-testid="remove-img-btn"
                >
                  <ImageOff size={13} /> Remove
                </button>
              </div>
              <Row label="Source">
                <input
                  value={v.src}
                  onChange={(e) => {
                    const url = e.target.value;
                    setV((p) => ({ ...p, src: url }));
                    apply((el) => el.setAttribute("src", url));
                  }}
                  className={inputCls + " font-mono"}
                />
              </Row>
            </Section>
          )}

          {/* POSITION */}
          <Section title="Position">
            <AlignButtons ids={[selectedId]} ops={ops} />
            <Row label="X / Y">
              <NumInput
                value={v.x}
                onChange={(val) => {
                  setV((p) => ({ ...p, x: val }));
                  apply((el) => {
                    el.dataset.maeX = val || 0;
                    el.style.transform = `translate(${val || 0}px, ${el.dataset.maeY || 0}px)`;
                  });
                }}
                testid="pos-x"
              />
              <NumInput
                value={v.y}
                onChange={(val) => {
                  setV((p) => ({ ...p, y: val }));
                  apply((el) => {
                    el.dataset.maeY = val || 0;
                    el.style.transform = `translate(${el.dataset.maeX || 0}px, ${val || 0}px)`;
                  });
                }}
                testid="pos-y"
              />
            </Row>
          </Section>

          {/* LAYOUT */}
          <Section title="Layout">
            <Row label="W / H">
              <NumInput
                value={v.width}
                onChange={(val) => {
                  const next = { ...v, width: val };
                  if (aspectLocked && v.width && v.height) {
                    const newH = Math.round(val * (v.height / v.width));
                    next.height = newH;
                    apply((el) => { el.style.setProperty("width", `${val}px`); el.style.setProperty("height", `${newH}px`); });
                  } else {
                    apply((el) => el.style.setProperty("width", `${val}px`));
                  }
                  setV(next);
                }}
                testid="prop-width"
              />
              <button
                onClick={() => setAspectLocked(!aspectLocked)}
                title={aspectLocked ? "Unlock aspect ratio" : "Lock aspect ratio"}
                className={`shrink-0 w-6 h-6 flex items-center justify-center rounded transition-colors ${
                  aspectLocked ? "text-blue-400 bg-blue-400/10" : "text-zinc-600 hover:text-zinc-300"
                }`}
                data-testid="aspect-lock-btn"
              >
                {aspectLocked ? <Lock size={11} /> : <Unlock size={11} />}
              </button>
              <NumInput
                value={v.height}
                onChange={(val) => {
                  const next = { ...v, height: val };
                  if (aspectLocked && v.width && v.height) {
                    const newW = Math.round(val * (v.width / v.height));
                    next.width = newW;
                    apply((el) => { el.style.setProperty("height", `${val}px`); el.style.setProperty("width", `${newW}px`); });
                  } else {
                    apply((el) => el.style.setProperty("height", `${val}px`));
                  }
                  setV(next);
                }}
                testid="prop-height"
              />
            </Row>
            <Row label="Padding">
              <NumInput value={v.padding} onChange={(val) => set("padding", "padding", val, "px")} testid="prop-padding" />
            </Row>
            <Row label="Margin">
              <NumInput value={v.margin} onChange={(val) => set("margin", "margin", val, "px")} testid="prop-margin" />
            </Row>
          </Section>

          {/* TYPOGRAPHY — only for text-typed elements */}
          {isText && (
            <Section title="Typography">
              <Row label="Font">
                <FontPicker
                  value={readableFamily(v.fontFamily)}
                  onChange={(fam) => {
                    loadGoogleFont(fam);
                    const cssVal = fam === "inherit" ? "inherit" : `'${fam}', sans-serif`;
                    setV((p) => ({ ...p, fontFamily: cssVal }));
                    apply((el) => el.style.setProperty("font-family", cssVal));
                  }}
                />
              </Row>
              <Row label="Size">
                <NumInput value={v.fontSize} onChange={(val) => set("fontSize", "font-size", val, "px")} testid="prop-fontsize" />
              </Row>
              <Row label="Weight">
                <select
                  value={v.fontWeight}
                  onChange={(e) => set("fontWeight", "font-weight", e.target.value)}
                  className={inputCls}
                  data-testid="prop-weight"
                >
                  {[100, 200, 300, 400, 500, 600, 700, 800, 900].map((w) => (
                    <option key={w} value={w} className="bg-zinc-900">
                      {w}
                    </option>
                  ))}
                </select>
              </Row>
              <Row label="Line">
                <NumInput value={v.lineHeight} onChange={(val) => set("lineHeight", "line-height", val, "px")} testid="prop-lineheight" />
              </Row>
              <Row label="Spacing">
                <NumInput value={v.letterSpacing} onChange={(val) => set("letterSpacing", "letter-spacing", val, "px")} testid="prop-letterspacing" />
              </Row>
              <Row label="Align">
                <div className="flex gap-1 flex-1">
                  {["left", "center", "right", "justify"].map((a) => (
                    <button
                      key={a}
                      onClick={() => set("textAlign", "text-align", a)}
                      className={`flex-1 py-1 text-xs rounded border transition-colors ${
                        v.textAlign === a
                          ? "bg-white text-black border-white"
                          : "bg-black border-white/10 text-zinc-400 hover:bg-white/5"
                      }`}
                      data-testid={`align-${a}`}
                    >
                      {a[0].toUpperCase()}
                    </button>
                  ))}
                </div>
              </Row>
            </Section>
          )}

          {/* COLORS */}
          <Section title="Colors">
            {isText && (
              <Row label="Text">
                <ColorInput value={v.color} onChange={(val) => set("color", "color", val)} testid="prop-color" />
              </Row>
            )}
            <Row label="Background">
              <ColorInput
                value={v.bg}
                onChange={(val) => set("bg", "background-color", val)}
                opacity={Math.round(parseFloat(v.opacity || 1) * 100)}
                onOpacityChange={(pct) => set("opacity", "opacity", pct / 100)}
                testid="prop-bg"
              />
            </Row>
            <Row label="Border">
              <ColorInput value={v.borderColor} onChange={(val) => set("borderColor", "border-color", val)} testid="prop-border" />
            </Row>
          </Section>

          {/* EFFECTS */}
          <Section title="Effects">
            <Row label="Radius">
              <NumInput value={v.radius} onChange={(val) => set("radius", "border-radius", val, "px")} testid="prop-radius" />
            </Row>
            <Row label="Shadow">
              <select
                value={Object.keys(SHADOWS).find((k) => SHADOWS[k] === v.shadow) || "custom"}
                onChange={(e) => set("shadow", "box-shadow", SHADOWS[e.target.value] || "none")}
                className={inputCls}
                data-testid="prop-shadow"
              >
                {Object.keys(SHADOWS).map((k) => (
                  <option key={k} value={k} className="bg-zinc-900">
                    {k}
                  </option>
                ))}
              </select>
            </Row>
            <Row label="Opacity">
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={v.opacity}
                onPointerDown={batchStart}
                onPointerUp={batchEnd}
                onChange={(e) => set("opacity", "opacity", e.target.value)}
                className="flex-1 accent-white"
                data-testid="prop-opacity"
              />
              <span className="text-[10px] text-zinc-500 w-8">{Math.round(v.opacity * 100)}%</span>
            </Row>
            <Row label="Blur">
              <NumInput
                value={v.blur}
                onChange={(val) => {
                  setV((p) => ({ ...p, blur: val }));
                  apply((el) => {
                    el.style.filter = val && +val > 0 ? `blur(${val}px)` : "";
                  });
                }}
                testid="prop-blur"
              />
            </Row>
          </Section>
        </div>
      )}
    </aside>
  );
}
