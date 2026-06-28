"""URL capture: renders the page in headless Chromium and serializes the
visual layout as nested absolutely-positioned elements that mirror the
browser's DOM hierarchy.

Key properties:
  - Uses getBoundingClientRect() for real pixel positions
  - Preserves parent/child DOM relationships (containers nest their children)
  - Children are positioned relative to their parent, not the page root
  - Leaf nodes (text, img, svg) are absolute within their nearest container
  - Actual computed overflow is preserved — not hardcoded hidden
  - Invisible wrappers that have visual children are emitted as transparent
    positioned shells so hierarchy and clipping contexts are maintained
"""
import logging

logger = logging.getLogger("mae.capture")

_SERIALIZE_JS = r"""
() => {
  window.scrollTo(0, 0);

  const VW = document.documentElement.clientWidth;
  const pageH = Math.max(
    document.body.scrollHeight,
    document.documentElement.scrollHeight,
    document.body.offsetHeight,
    document.documentElement.offsetHeight
  );

  // ── Skip tags that are never visual ─────────────────────────────────────
  const SKIP = new Set([
    'SCRIPT','STYLE','NOSCRIPT','META','LINK','HEAD','IFRAME',
    'TEMPLATE','SELECT','OPTION','BR','HR'
  ]);

  // Tags captured as one atomic text block (innerText, no child recursion).
  const TEXT_BLOCK = new Set([
    'P','H1','H2','H3','H4','H5','H6',
    'BUTTON','A','LABEL','LI','TD','TH','DT','DD',
    'FIGCAPTION','BLOCKQUOTE','CAPTION'
  ]);

  // Inline tags — don't create block boxes; TEXT_BLOCK elements whose
  // children are all inline are captured as a single text leaf.
  const INLINE_TAGS = new Set([
    'SPAN','A','STRONG','EM','B','I','S','U','SMALL','CODE','ABBR',
    'MARK','SUP','SUB','TIME','BR','WBR','CITE','Q','KBD','VAR','LABEL',
  ]);

  // ── Helpers ─────────────────────────────────────────────────────────────
  const abs = (u) => { try { return new URL(u, document.baseURI).href; } catch(_) { return u; } };
  function q(s) { return s.replace(/"/g, "'"); }

  function getBg(cs) {
    const c = cs.backgroundColor;
    return (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') ? c : null;
  }

  function getBgImg(cs) {
    const bi = cs.backgroundImage;
    if (!bi || bi === 'none') return null;
    return bi.replace(/url\(["']?([^"')]+)["']?\)/g, (_, u) => "url('" + abs(u) + "')");
  }

  function getBorder(cs) {
    let out = '';
    for (const s of ['Top','Right','Bottom','Left']) {
      const w = parseFloat(cs['border' + s + 'Width']);
      if (w > 0) {
        const col = cs['border' + s + 'Color'];
        if (col && !col.includes('rgba(0, 0, 0, 0)')) {
          out += 'border-' + s.toLowerCase() + ':' + w + 'px ' +
                 cs['border' + s + 'Style'] + ' ' + col + ';';
        }
      }
    }
    return out;
  }

  const FONT_SUBSTITUTES = {
    'Euclid Circular A': 'Inter', 'Euclid Circular B': 'Inter',
    'Circular Std': 'Inter', 'Graphik': 'Inter', 'GT Walsheim': 'Inter',
    'Sofia Pro': 'Nunito', 'Proxima Nova': 'Inter', 'Avenir': 'Nunito',
    'Brown': 'Inter', 'TT Commons': 'Inter', 'General Sans': 'Inter',
    'Satoshi': 'Inter', 'Geist': 'Inter', 'Neue Haas Grotesk': 'Inter',
    'Aktiv Grotesk': 'Inter', 'Helvetica Neue': 'Inter', 'Helvetica': 'Inter',
    'BR Firma': 'Inter', 'BR Sonoma': 'Inter', 'Founders Grotesk': 'Inter',
    'Maison Neue': 'Inter', 'ABC Diatype': 'Inter', 'Roobert': 'Inter',
    'GT Eesti': 'Inter', 'F37 Bolton': 'Nunito', 'Sohne': 'Inter',
    'Larsseit': 'Inter', 'Canela': 'Playfair Display',
    'Domaine Display': 'Playfair Display', 'GT Super': 'Playfair Display',
    'Editoria': 'Playfair Display', 'Styrene': 'Oswald', 'Akzidenz': 'Oswald',
    'Bebas': 'Bebas Neue',
  };

  function sanitizeFontFamily(ff) {
    let out = ff;
    out = out.replace(/,?\s*['"]?[^,'"]+\s+Placeholder['"]?/g, '');
    for (const [from, to] of Object.entries(FONT_SUBSTITUTES)) {
      out = out.replace(new RegExp(from + '[^,\'"]*', 'gi'), to);
    }
    return out.trim().replace(/^,|,$/g, '').trim();
  }

  function typographyStyle(cs) {
    let s = 'color:' + cs.color + ';' +
            'font-family:' + sanitizeFontFamily(cs.fontFamily) + ';' +
            'font-size:' + cs.fontSize + ';' +
            'font-weight:' + cs.fontWeight + ';' +
            'line-height:' + cs.lineHeight + ';' +
            'text-align:' + cs.textAlign + ';';
    if (cs.letterSpacing && cs.letterSpacing !== 'normal') s += 'letter-spacing:' + cs.letterSpacing + ';';
    if (cs.textTransform && cs.textTransform !== 'none')  s += 'text-transform:' + cs.textTransform + ';';
    if (cs.textDecoration && cs.textDecoration !== 'none') s += 'text-decoration:' + cs.textDecoration + ';';
    if (cs.fontStyle && cs.fontStyle !== 'normal') s += 'font-style:' + cs.fontStyle + ';';
    return s;
  }

  function esc(t) { return t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

  function collectFontStyles() {
    const parts = [];
    const seenFace = new Set();
    const seenImport = new Set();
    try {
      for (const sheet of document.styleSheets) {
        try {
          for (const rule of sheet.cssRules) {
            if (rule.type === CSSRule.FONT_FACE_RULE) {
              const css = rule.cssText;
              if (!seenFace.has(css)) { seenFace.add(css); parts.push(css); }
            } else if (rule.type === CSSRule.IMPORT_RULE) {
              const href = rule.href || '';
              if (href.includes('fonts.googleapis.com') && !seenImport.has(href)) {
                seenImport.add(href);
                parts.push('@import url("' + href + '");');
              }
            }
          }
        } catch(_) {}
      }
    } catch(_) {}
    return parts.length ? '<style>\n' + parts.join('\n') + '\n</style>\n' : '';
  }

  // ── Recursive serializer ─────────────────────────────────────────────────
  // parentX/Y: page-absolute coords of the nearest serialized ancestor.
  // This element is emitted with left/top relative to those coords so that
  // nested absolutely-positioned children land at the correct screen position.
  function serialize(el, parentX, parentY) {
    if (SKIP.has(el.tagName)) return '';

    const cs = window.getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return '';
    if (parseFloat(cs.opacity) < 0.05) return '';

    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return '';
    if (r.bottom < -8 || r.right < -8 || r.left > VW + 8) return '';

    const absX = Math.round(r.left);  // page-absolute — passed down to children
    const absY = Math.round(r.top);
    const x    = absX - parentX;      // relative to parent — used for this element's own position
    const y    = absY - parentY;
    const w    = Math.round(r.width);
    const h    = Math.round(r.height);

    // Skip fixed-position overlays (cookie banners, chat widgets, modals) that
    // cover the content and would appear as floating layers in the captured HTML.
    if (cs.position === 'fixed' && parseInt(cs.zIndex || '0', 10) > 100) return '';

    const isImg    = el.tagName === 'IMG';
    const isCanvas = el.tagName === 'CANVAS';
    const isSvg    = el.tagName === 'SVG' || (el.namespaceURI && el.namespaceURI.includes('svg'));
    const isText   = TEXT_BLOCK.has(el.tagName);

    const bg     = getBg(cs);
    const bgImg  = getBgImg(cs);
    const border = getBorder(cs);
    const shadow = cs.boxShadow !== 'none' ? cs.boxShadow : null;
    const radius = cs.borderRadius !== '0px' ? cs.borderRadius : null;
    const opacity = parseFloat(cs.opacity);
    const hasBox  = !!(bg || bgImg || border || shadow);

    // Build base style. Overflow uses the element's actual computed value so
    // clipping contexts are preserved correctly in the nested output.
    let style = 'position:absolute;left:' + x + 'px;top:' + y + 'px;' +
                'width:' + w + 'px;height:' + h + 'px;box-sizing:border-box;';
    if (bg)     style += 'background-color:' + bg + ';';
    if (bgImg)  style += 'background-image:' + bgImg + ';background-size:' + cs.backgroundSize +
                         ';background-position:' + cs.backgroundPosition +
                         ';background-repeat:' + cs.backgroundRepeat + ';';
    if (radius) style += 'border-radius:' + radius + ';';
    if (shadow) style += 'box-shadow:' + shadow + ';';
    if (border) style += border;
    if (opacity < 0.99) style += 'opacity:' + opacity + ';';
    const ov = cs.overflow;
    if (ov && ov !== 'visible') style += 'overflow:' + ov + ';';

    // ── Canvas: rasterise to PNG ───────────────────────────────────────────
    if (isCanvas) {
      try {
        const dataUrl = el.toDataURL('image/png');
        if (dataUrl && dataUrl.length > 50)
          return '<img src="' + dataUrl + '" alt="" style="' + q(style) + 'object-fit:contain;" />\n';
      } catch(_) {} // tainted (cross-origin): fall through to container
    }

    // ── Image leaf ─────────────────────────────────────────────────────────
    if (isImg) {
      return '<img src="' + abs(el.src || '') + '" alt="' +
        (el.alt || '').replace(/"/g,'&quot;') + '" style="' + q(style) +
        'object-fit:' + (cs.objectFit || 'cover') + ';" />\n';
    }

    // ── SVG leaf ───────────────────────────────────────────────────────────
    if (isSvg) {
      return '<div style="' + q(style) + '">' + el.outerHTML.replace(/\n\s*/g, ' ') + '</div>\n';
    }

    // ── Text leaf: capture as atomic block, stop child recursion ──────────
    const onlyText  = el.children.length === 0 && el.textContent.trim();
    const allInline = Array.from(el.children).every(c => INLINE_TAGS.has(c.tagName));
    if ((isText && allInline) || onlyText) {
      let raw = (el.innerText !== undefined ? el.innerText : el.textContent || '').trim();
      raw = raw.replace(/\n\s+/g, '\n');
      if (raw) {
        style = style.replace('height:' + h + 'px;', 'min-height:' + h + 'px;');
        style = style.replace(/overflow:[^;]+;/, 'overflow:visible;');
        // Honour computed white-space (nowrap on nav links, pre on code blocks, etc.).
        // Fall back to pre-line for 'normal' so \n chars from innerText are preserved.
        const ws = cs.whiteSpace;
        const effectiveWs = (ws && ws !== 'normal') ? ws : 'pre-line';
        style += typographyStyle(cs) + 'white-space:' + effectiveWs + ';';
        // Preserve padding so text renders at the correct internal offset
        // (e.g. a button with padding-top:8px must not have its text jump to top).
        const pt=cs.paddingTop,pr=cs.paddingRight,pb=cs.paddingBottom,pl=cs.paddingLeft;
        if(pt!=='0px')style+='padding-top:'+pt+';';
        if(pr!=='0px')style+='padding-right:'+pr+';';
        if(pb!=='0px')style+='padding-bottom:'+pb+';';
        if(pl!=='0px')style+='padding-left:'+pl+';';
        return '<div style="' + q(style) + '">' + esc(raw) + '</div>\n';
      }
    }

    // ── Container: recurse, children nested inside this element ───────────
    // When overflow is clipped, skip children whose bounding rect is entirely
    // outside this element's visible area. Without this, animated tickers and
    // carousels emit all their duplicated off-screen elements simultaneously,
    // producing barcode-like visual artifacts in the captured output.
    const clipsOverflow = (ov === 'hidden' || ov === 'clip' || ov === 'scroll' || ov === 'auto');
    const childHtml = Array.from(el.children)
      .map(c => {
        if (clipsOverflow) {
          const cr = c.getBoundingClientRect();
          if (cr.right <= r.left || cr.left >= r.right ||
              cr.bottom <= r.top  || cr.top  >= r.bottom) return '';
        }
        return serialize(c, absX, absY);
      })
      .join('');

    // Nothing visual at all — skip entirely
    if (!hasBox && !childHtml) return '';

    return '<div style="' + q(style) + '">' + childHtml + '</div>\n';
  }

  // Body's children are placed directly into the root wrapper, which sits at (0,0)
  // in the document. Page-absolute coords from getBoundingClientRect() already
  // encode centering, margins, and offsets correctly — no subtraction needed here.
  // (Subtracting body's own rect would cancel out any centering the page applied.)
  const bodyHtml = Array.from(document.body.children)
    .map(c => serialize(c, 0, 0))
    .join('');

  const rootBg = getBg(window.getComputedStyle(document.body)) ||
                 getBg(window.getComputedStyle(document.documentElement)) || '#ffffff';
  const fontStyles = collectFontStyles();

  return fontStyles +
         '<div style="position:relative;width:' + VW + 'px;height:' + pageH +
         'px;background-color:' + q(rootBg) + ';overflow:hidden;">\n' +
         bodyHtml + '</div>';
}
"""


async def capture_url(url: str, timeout_ms: int = 30000) -> tuple[str, str]:
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        raise RuntimeError("Page capture is unavailable (Playwright not installed).")

    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        try:
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                device_scale_factor=1,
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
            )
            page = await context.new_page()

            # Disable CSS animations for a stable snapshot
            await page.add_init_script("""
                document.addEventListener('DOMContentLoaded', () => {
                    const s = document.createElement('style');
                    s.textContent = '*, *::before, *::after { animation-duration: 0s !important; transition-duration: 0s !important; }';
                    document.head.appendChild(s);
                });
            """)

            await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            await page.wait_for_timeout(600)

            # 1. Scroll in small steps so intersection observers fire on every section.
            # 2. Wait at the bottom for all scroll-triggered animations to finish.
            # 3. Force animated elements to their revealed end-state.
            # 4. Scroll back to top so getBoundingClientRect() == page-absolute coords.
            await page.evaluate("""
                async () => {
                    const total = document.body.scrollHeight;
                    const step  = Math.max(200, window.innerHeight / 3);
                    for (let y = 0; y < total; y += step) {
                        window.scrollTo(0, y);
                        await new Promise(r => setTimeout(r, 80));
                    }
                    await new Promise(r => setTimeout(r, 1800));

                    // ── Force named animation libraries to their end state ───────────
                    // These libraries have stable APIs and move elements to their
                    // correct final positions. We do NOT do generic opacity/transform
                    // overrides — those make hidden popups/tooltips appear in wrong spots.
                    try { if (window.gsap) gsap.globalTimeline.progress(1, false); } catch(_) {}
                    try {
                        if (window.ScrollTrigger) {
                            ScrollTrigger.getAll().forEach(t => {
                                try { t.progress(1); } catch(_) {}
                            });
                        }
                    } catch(_) {}
                    // AOS (Animate On Scroll) — safe: just adds a CSS class
                    document.querySelectorAll('[data-aos]').forEach(el => {
                        el.classList.add('aos-animate');
                    });
                    // WOW.js — safe: just sets visibility visible
                    document.querySelectorAll('.wow').forEach(el => {
                        el.style.visibility = 'visible';
                        el.classList.add('animated');
                    });
                    // Framer Motion / Framer sites: motion elements use data-framer-appear-id
                    document.querySelectorAll('[data-framer-appear-id]').forEach(el => {
                        el.style.opacity = '1';
                        el.style.transform = 'none';
                        el.style.filter = 'none';
                    });
                    // Kill CSS animations so the captured state is stable
                    const kill = document.createElement('style');
                    kill.textContent = '*, *::before, *::after { animation: none !important; transition: none !important; }';
                    document.head.appendChild(kill);

                    await new Promise(r => setTimeout(r, 400));
                    window.scrollTo(0, 0);
                    await new Promise(r => setTimeout(r, 300));
                }
            """)

            html = await page.evaluate(_SERIALIZE_JS)

            # Thumbnail screenshot (viewport only — keeps file size small)
            import base64
            png = await page.screenshot(
                type="png",
                full_page=False,
            )
            screenshot_b64 = base64.b64encode(png).decode()

            return html, screenshot_b64
        finally:
            await browser.close()
