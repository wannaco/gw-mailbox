/// <reference path="../pb_data/types.d.ts" />
// =============================================================================
// gw-mailbox — security_headers.pb.js
//
// Defence in depth for the SPA. Customer email HTML renders on this origin,
// next to the session token, so if a sanitizer bypass ever slips through, the
// Content-Security-Policy must still stop it from running script:
//   * script-src 'self'   -> no inline <script>, no on*= handlers, no eval
//   * object-src/base-uri -> no plugin or <base> tricks
//   * frame-ancestors     -> no clickjacking of the app
// style-src keeps 'unsafe-inline' because Svelte components use style="".
// img-src allows https: because email bodies reference remote images.
//
// The PocketBase dashboard (/_/) ships its own inline bootstrap and is left
// untouched.
// =============================================================================

routerUse((e) => {
  const path = e.request.url.path || "";
  if (path !== "/_" && path.indexOf("/_/") !== 0) {
    const hdr = e.response.header();
    hdr.set("Content-Security-Policy",
      "default-src 'self'; " +
      "script-src 'self'; " +
      "style-src 'self' 'unsafe-inline'; " +
      "img-src 'self' https: data: blob:; " +
      "font-src 'self' data:; " +
      "connect-src 'self'; " +
      "media-src 'self' blob:; " +
      "object-src 'none'; " +
      "base-uri 'none'; " +
      "form-action 'self'; " +
      "frame-ancestors 'none'");
    hdr.set("X-Content-Type-Options", "nosniff");
    hdr.set("Referrer-Policy", "strict-origin-when-cross-origin");
    hdr.set("X-Frame-Options", "DENY");
  }
  return e.next();
});

console.log("[gw-mailbox] security_headers.pb.js loaded — CSP + hardening headers on app routes");
