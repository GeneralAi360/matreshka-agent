# Runtime and web delivery evidence

Use this reference for changes affecting runtime, hosting, proxy, response or deployment boundaries and for specific hardening requests. Limit ordinary code changes to the relevant controls. Use only existing approved evidence. Never visit a target to collect headers or start a server for this check.

## Keep three observations separate

| Question | Acceptable evidence | Limits |
| --- | --- | --- |
| What is configured? | Current scoped application settings, container, proxy or web server configuration with applicable overrides. | Configuration proves intent. It cannot establish which process or version is serving users. |
| What is publicly visible? | Redacted response metadata supplied by the owner or approved CI for the matching deployment. Distinguish an ordinary response, redirect and error page, as well as CDN, proxy and origin. | Record which response and layer are covered. Missing samples leave that part unverified. A hidden version gives no proof of patch status. |
| What is running and supported? | Exact deployed build or runtime inventory tied to the target, vendor lifecycle and applicable patch advisories. Check [Node.js](https://nodejs.org/en/about/previous-releases), [Python](https://devguide.python.org/versions/), [PHP](https://www.php.net/supported-versions.php) or the matching vendor source. | Local CLI, development image, declared version range or a banner alone is insufficient. Account for documented security backports or extended support. Record upstream end of life and provider coverage separately. |

## Web hardening

- Apply [Sucuri's server banner guidance](https://docs.sucuri.net/warnings/hardening/disable-server-banners/) to information disclosure. Inspect `Server`, `X-Powered-By` and generated error pages for unnecessary product versions. Attribute only what was observed. A product name alone differs from version disclosure. Neither establishes compromise.
- Recommend only matching controls, subject to deployment ownership. [Apache](https://httpd.apache.org/docs/2.4/mod/core.html#servertokens) `ServerTokens Prod` keeps the product name and `ServerSignature Off` suppresses the generated footer. [nginx](https://nginx.org/en/docs/http/ngx_http_core_module.html#server_tokens) `server_tokens off` suppresses its version. [PHP](https://www.php.net/manual/en/ini.core.php#ini.expose-php) `expose_php=Off` addresses PHP's own header. An intermediary may override or add headers. Verify the result using fresh evidence at the relevant layer.
- Inspect applicable [response policies](https://cheatsheetseries.owasp.org/cheatsheets/HTTP_Headers_Cheat_Sheet.html), HTTPS and transport policy, origins, cookie flags, caching of personal data, frame embedding, content type and referrer handling. Match controls to HTML, API or static content. Avoid declaring every missing header a vulnerability.
- For changes to Content Security Policy, identify required scripts and third-party widgets. Recommend a staged [Report-Only](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy-Report-Only) evaluation with approved, privacy-safe reporting before enforcement. Record monitoring separately from an enforced policy.

## Example for a beginner

A supplied redirect includes a PHP version. Only the local command-line version is known. Report the header disclosure as a scoped hardening finding if it violates the applicable policy. Report support of the deployed runtime as `NOT_RUN` pending matching runtime and patch evidence. If two authoritative sources disagree, record `REVIEW_NEEDED` and name the discrepancy. Do not infer an outdated or compromised installation from that header.
