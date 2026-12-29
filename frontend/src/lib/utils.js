// =============================================================================
// gw-mailbox UI — formatting / sanitizing utilities
// =============================================================================

import DOMPurify from "dompurify";

export function timeAgo(pbDate) {
  if (!pbDate) return "";
  const d = new Date(String(pbDate).replace(" ", "T") + (String(pbDate).includes("Z") ? "" : "Z"));
  const sec = Math.round((Date.now() - d.getTime()) / 1000);
  if (!Number.isFinite(sec) || sec < 0) return "";
  if (sec < 60) return "just now";
  const min = Math.round(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.round(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const day = Math.round(hr / 24);
  if (day < 7) return `${day}d ago`;
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function fmtDateTime(pbDate) {
  if (!pbDate) return "";
  const d = new Date(String(pbDate).replace(" ", "T") + (String(pbDate).includes("Z") ? "" : "Z"));
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

// Local wall-clock as a FULL RFC3339 string WITH the client's UTC offset
// (e.g. 2026-09-06T15:00:00-06:00). Critical: without an offset the server
// (running UTC) parses naive local times as UTC -> booked hours shift by the
// timezone delta (the "selected hours are wrong" bug).
export function isoLocalInput(dt) {
  const p = (n) => String(n).padStart(2, "0");
  const offMin = -dt.getTimezoneOffset(); // minutes EAST of UTC
  const sign = offMin >= 0 ? "+" : "-";
  const o = Math.abs(offMin);
  const off = sign + p(Math.floor(o / 60)) + ":" + p(o % 60);
  return `${dt.getFullYear()}-${p(dt.getMonth() + 1)}-${p(dt.getDate())}T${p(dt.getHours())}:${p(dt.getMinutes())}:${p(dt.getSeconds())}${off}`;
}

// Curated, muted avatar palette — no rainbow noise.
const AVATAR_COLORS = [
  // Each passes 4.5:1 with white text (WCAG AA). The old orange (#e37400)
  // and teal (#12a4af) were ~3:1, so initials on them were hard to read.
  "#1a6fdf", "#188038", "#b45309", "#9334e6", "#0e7c86", "#c5221f", "#5f6368"
];

export function avatarColor(seed) {
  const s = String(seed || "");
  let hash = 0;
  for (let i = 0; i < s.length; i++) hash = (hash * 31 + s.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}

// HTML sanitizer for rendering Gmail html bodies (@html needs safety).
//
// Inbound email is attacker-controlled: anyone on the internet can mail a
// shared inbox, and the result renders on the app origin where the session
// token lives. The old hand-rolled denylist missed SVG/MathML/noscript/template
// namespace tricks, so this delegates to DOMPurify (maintained against
// mutation-XSS) with a strict HTML-only profile, keeping the previous
// attribute/URL allowlist and the fluid-width layout fix.
const FLUID = new Set(["TABLE", "TD", "TH", "COL", "COLGROUP", "TBODY", "THEAD", "TFOOT", "TR", "DIV", "CENTER"]);
const PURIFY_CFG = {
  // NB: no USE_PROFILES here; it silently replaces ALLOWED_ATTR with the
  // profile defaults (style="" etc.). SVG/MathML are forbidden explicitly.
  FORBID_TAGS: ["svg", "math", "style", "link", "meta", "base", "form", "input", "button", "select", "textarea",
                "iframe", "frame", "frameset", "object", "embed", "noscript", "template"],
  ALLOWED_ATTR: ["href", "src", "alt", "title", "colspan", "rowspan", "width", "height", "align"],
  ALLOWED_URI_REGEXP: /^(?:https?:|mailto:|tel:|#)/i,
  // DOMPurify runs EVERY attribute value through ALLOWED_URI_REGEXP unless it
  // is URI-safe; without this, width="20" / alt="Logo" fail the https? test.
  ADD_URI_SAFE_ATTR: ["alt", "title", "colspan", "rowspan", "width", "height", "align"],
  ALLOW_DATA_ATTR: false,
  ALLOW_ARIA_ATTR: false,
};
let purifyHooked = false;

export function sanitizeHtml(html) {
  if (!html) return "";
  if (!purifyHooked) {
    // Fixed pixel widths (width="640") made newsletters wider than the
    // conversation panel; percentage widths are kept.
    DOMPurify.addHook("afterSanitizeAttributes", (el) => {
      if (FLUID.has(el.tagName)) {
        const w = el.getAttribute("width");
        if (w && !/%\s*$/.test(w)) el.removeAttribute("width");
      }
    });
    purifyHooked = true;
  }
  return DOMPurify.sanitize(String(html), PURIFY_CFG);
}
