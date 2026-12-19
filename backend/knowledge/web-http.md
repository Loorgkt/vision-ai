# Web and HTTP essentials

## Request lifecycle
A client sends method + path + headers + body; the server replies status + headers + body.
Statuses: 200 ok, 201 created, 204 no content, 301/302 redirect, 400 bad request,
401 unauthorized, 403 forbidden, 404 not found, 405 method not allowed, 429 rate limited,
500 server error, 502 bad gateway.

## Headers that matter
Content-Type (e.g. application/json; charset=utf-8), Content-Length (bytes),
Authorization: Bearer <token>, Cache-Control: no-store, Location for redirects.

## JSON APIs
POST /resource with {"key": ...} body; respond with the created object and 201.
Errors as JSON: {"error": "human message"} with a matching 4xx/5xx status.

## Static sites
index.html is the default document; link stylesheets with <link rel="stylesheet">.
A viewport meta tag (`width=device-width, initial-scale=1`) is required for phones.
Avoid horizontal overflow at 375px width: flexible layout, max-width: 100% on media.

## Forms and inputs
<input name="..."> values arrive urlencoded in POST bodies for classic forms.
Always validate and escape user input on the server; never innerHTML untrusted data.
