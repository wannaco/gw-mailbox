// TEST ONLY (copied into a throwaway hooks dir by run.sh; never shipped).
routerAdd("POST", "/api/test/oauth-cache-clear/{id}", (e) => {
  require(__hooks + "/lib/helpers.js").clearOAuthTokenCache(e.request.pathValue("id"));
  e.json(200, { ok: true });
});
