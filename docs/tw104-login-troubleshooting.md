# 104 login and curl handoff

## Goal and entry conditions

Complete this flow when Chromium has exited and two consecutive
`GET https://pda.104.com.tw/profile/ajax/overview` requests from the same
curl session each return HTTP 200 with an array at `data.formData.overview`.
Check the JSON shape as well as the status.

Use authorized 104 real-site reads. Reuse a valid browser session when
available. For a new login, use headed Patchright under Xvfb, a fresh
temporary persistent profile and one explicit private proxy. For the
current private proxy list, prioritize indices 6, 4 and 1, then evaluate
remaining configured entries as needed. Keep each authenticated session
bound to its original proxy.

## State machine

```mermaid
flowchart TD
    Browser["Browser login and overview"] -->|Valid overview JSON| Capture["Capture request and close Chromium"]
    Capture -->|Headers retained and process exited| Curl["Curl overview GET"]
    Curl -->|Valid overview JSON| Verify["Second GET on same session"]
    Verify -->|Valid overview JSON| Ready["HTTP session ready"]
    Browser -->|Failure| Diagnose["Classify failing request"]
    Capture -->|Failure| Diagnose
    Curl -->|Failure| Diagnose
    Verify -->|Failure| Diagnose
    Diagnose -->|Corrected login or new proxy| Browser
    Diagnose -->|Corrected curl configuration| Curl
    Diagnose -->|Capture incomplete| Capture
    Diagnose -->|Rate limit| Wait["Wait for retry window"]
    Wait -->|Window elapsed| Browser
    Diagnose -->|Blocked or no corrective action| Stop["Stop with evidence"]
```

| State | Required action and exit condition |
|---|---|
| Browser | Start at `https://login.104.com.tw/login`; allow official redirects to `signin.104.com.tw`. Wait up to 55 seconds for each actual account/password field. Observe the page's own init requests. Complete official MFA, let PDA redirects settle, then GET overview from the authenticated PDA page. Proceed only with valid overview JSON. |
| Capture | Capture the successful overview's request line and ordered headers, including the exact Cookie value. Close the context and confirm its Chromium process exits. Parse the flushed private NetLog, keeping replay values in memory. |
| Curl | Use the original proxy and captured headers with synchronous `curl_cffi.requests.Session`, `trust_env=False`, `impersonate="chrome150"`, `default_headers=False`, `timeout=20`, and `allow_redirects=False`. Record CONNECT and destination status separately. |
| Verify | Repeat overview on the same curl session. CONNECT may be 0 when an existing tunnel is reused. Require valid JSON again. |
| Ready | Reuse the HTTP session for the planned batch. Validate each additional endpoint separately. Use fresh document revisions and applicable write guards before any authorized mutation. |
| Diagnose | Locate the failing request and apply the transition table below. Retry after a specific correction or the stated recovery condition. Record each proxy already tried. |
| Wait | Honor Retry-After or site/proxy recovery instructions. Resume with an authenticated browser baseline after the limit clears. |
| Stop | Report the failing state, evidence and outstanding requirement. Reconcile any possibly submitted mutation before further writes. |

For login, a form or MFA response alone is insufficient. After redirects,
wait for the PDA origin and stable document; the final URL need not be
`/profile`. On navigation cancellation or a destroyed execution context,
inspect the current page, settle navigation and repeat the read.

## Failure transitions

| Evidence | Action | Next state |
|---|---|---|
| Form absent after the visibility budget, or init 401 before account entry | Check official entry, background responses and current page. Correct an entry/navigation issue; if it persists, compare the next configured proxy using the same procedure and a new context. | Browser; Stop when candidates are exhausted |
| Explicit account/password/MFA error | Follow the official account recovery or required user verification. | Stop until resolved |
| Curl code 5/6/7/28/35/60 or browser network error | Inspect DNS, TCP, CONNECT and TLS phases. Correct configuration, certificate trust or route; move to the next configured proxy for a persistent route failure. | Curl for a corrected same-proxy client; Browser for a new proxy |
| CONNECT 407 | Correct proxy credentials. | Curl, or Browser if proxy changes |
| CONNECT 403 | Check proxy tunnel policy and credentials. Compare another configured route if needed. | Curl after correction; Browser for a new proxy |
| CONNECT 429 or destination 429 | Record which layer limited the request. Honor Retry-After and stop repeated requests. | Wait |
| Destination 401 or sign-in redirect | Check exact Cookie header, cookie rotation and authenticated browser access if still available. Correct a replay error or renew an expired session. | Curl after correction; Browser for renewal |
| Destination 403 with only cf-ray/server edge headers | Inspect screenshot/body category, redirect target, iframe hosts and background requests. Compare the same browser GET and outbound curl fields. Source remains unresolved. | Curl after a client correction; Browser for a controlled proxy comparison |
| cf-mitigated: challenge or a visible official challenge | Use the normal browser verification flow and re-establish the authenticated baseline. | Browser; Stop if verification cannot complete |
| Explicit block page, error 1020 or account lockout | Retain sanitized evidence and follow site recovery/support instructions. | Stop |
| 104 application JSON error | Follow the message and check endpoint permissions, input and revision requirements. | Applicable corrected state; Stop if unresolved |
| HTTP 200 HTML, malformed JSON or wrong overview shape | Inspect response type, redirects and actual payload locally. Confirm the captured endpoint and session. | Diagnose; Browser if login is required |
| Missing or ambiguous captured request | Correlate CDP and NetLog request events. Capture a fresh successful GET if necessary; reopen Browser if Chromium was already closed. | Capture or Browser |

A healthy HTTPS proxy may still encounter 104-specific rejection. Compare
proxies sequentially with the same entry, browser settings, waits and target.
A route-dependent result does not identify which organization rejected it.

Inspect both top-level pages and background requests. An iframe alone does
not establish a Cloudflare challenge. Edge headers alone do not establish
that Cloudflare caused a 403. A working browser connection also does not
prove curl can establish a new CONNECT tunnel.

## Request capture and comparison

Launch Chromium with `--log-net-log=PRIVATE_PATH` and
`--net-log-capture-mode=Everything`. Use CDP request/extra-info and response
events to correlate the valid overview GET. After context closure flushes
NetLog, locate its `HTTP_TRANSACTION_SEND_REQUEST_HEADERS` event, matching
host, method, path and query and resolving multiple candidates by source/event
correlation. Preserve header spelling, order and the full Cookie value.
CDP mappings alone do not preserve raw spelling/order evidence.

Compare the actual curl debug output with that request. Report header-name
differences, value equality, Cookie equality, HTTP/TLS versions, CONNECT and
destination status. Curl may reposition Connection even when header fields
match. Compare ClientHello only when its connection is linked to the target
request; matching negotiated TLS versions alone does not establish equal
handshakes. Browser and impersonation major versions need not be identical,
but record both.

## Replay configuration

```python
from curl_cffi.requests import Session

# Supply the original proxy and captured ordered headers privately.
with Session(
    proxy=original_proxy,
    proxy_auth=original_proxy_auth,
    trust_env=False,
    impersonate="chrome150",
    default_headers=False,
    headers=captured_headers,
    timeout=20,
) as http:
    for _ in range(2):
        response = http.get(
            "https://pda.104.com.tw/profile/ajax/overview",
            allow_redirects=False,
        )
        if response.status_code != 200:
            raise ValueError("Classify the HTTP failure before retrying")
        overview = response.json()["data"]["formData"]["overview"]
        if not isinstance(overview, list):
            raise ValueError("Authenticated overview response changed")
```

The fixed Cookie header is a snapshot. Handle Set-Cookie rotation before
extending the session lifetime or changing endpoints. Copy credentials only
to their intended origin; keep redirects disabled during replay.

## Implementation and privacy

The standalone flow above requires integration work before the SDK uses it.
Its existing login gate and fixed curl configuration may differ. SDK
`AuthenticationRequired` covers multiple stages; status-0 `UpstreamError`
can hide a curl connection error. Diagnose from transport evidence.
`JOB_PLATFORM_104_PROXY_PRIORITY` selects configured 1-based indices; the
SDK's automatic proxy fallback covers only pre-account checks.

Recover the private workspace and use
`/workspace/104-private/integration-tests/handoff-chrome149-raw-settled.py`
or `handoff-chrome150-netlog.py` as standalone reproduction entry points.
Keep NetLogs, screenshots, raw HTTP/TLS data, credentials, proxy endpoints
and resume/account identifiers outside Git in restricted storage.
Record UTC time, proxy index, client versions, failing state, host/path
without query, CONNECT/destination status, network code, response category,
challenge signal, JSON validation and Chromium exit status.

Follow [the hybrid transport contract](tw104-hybrid-transport.md) for
revision checks, independent read-back and write gates. Read-only handoff
does not establish compatibility for other operations or session lifetimes.

## References

- [Cloudflare challenge response detection](https://developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/detect-response/)
- [Cloudflare 403 troubleshooting](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/4xx-client-error/error-403/)
- [libcurl error codes](https://curl.se/libcurl/c/libcurl-errors.html)
