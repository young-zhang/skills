# Classify an answer by its body

Adapted from webapp-re `plugin/references/failure-classification.md` (commit
`83ebcaa`, MIT License; see `LICENSE` and `UPSTREAM.md` in the directory of the
skill).

## The main rule

**A web page where data was expected means that the login was not accepted**, or
that the site shows a challenge page. Never read it as data. `replay.py` reports
it as "HTML where the browser got data".

## Read the body before the status

Many sites answer a failure with HTTP 200. Check an answer in this order:

1. **Connection.** A connection error or a time-out. `replay.py` prints the type
   of the error. Try once more after a pause.
2. **Content type.** HTML where JSON was expected: a login page, a challenge
   page (`cf-chl`, `_abck`, `px-captcha`, `datadome`), or a maintenance page.
   Stop.
3. **Error fields.** `errors[]`, `error`, `success: false`, `ok: false`, or an
   error code in the body. `replay.py` shows such a field as a difference from
   the answer of the browser. Write the field name and a fixed error code into
   the record. Never write an error message: it can repeat a private value or a
   token.
4. **Empty data.** A `null` or an empty list where data was expected. It means
   "no records" only when the browser got the same empty answer for that input.
5. **Status**, last: 401 or 403 is the login or a missing token, 404 is a wrong
   address, 429 is too many requests.

## Symptoms

| Symptom                                             | Likely cause                                                 | Next step                                                                               |
|-----------------------------------------------------|--------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| No request after the user showed the data           | The data came with the page, or through a frame              | Read the page state, load the page again with the hook, or use a HAR file               |
| Many candidates, none clearly right                 | The capture held several actions                             | Start a new capture, then one action for each input                                     |
| HTML, a redirect, 401, or 403 in `replay.py`        | A cookie or a token header is missing or expired             | With the hook: use a HAR file. With a HAR: export with sensitive data, or capture again |
| The same failure with a new HAR                     | The site checks something that Python does not send          | The request works only in the browser. Say so in the record.                            |
| The answer differs only in fields that are not data | Values that change with each request or each client          | Compare the data only, with `--root`                                                    |
| The data differs for input A                        | The data changed after the capture, or a value expired       | Capture again and replay at once                                                        |
| The data differs for input A, with a hook capture   | The site gives only public data to a request with no cookies | Use a HAR file                                                                          |
| HTTP 429 or a challenge page                        | Too many requests, or the site flagged the session           | Stop at once and tell the user. No retry.                                               |
| The request passes now and fails some minutes later | A token with a short life, or a signed request               | Write what expires in the record. See "Values that page code computes" in `capture.md`. |

Each symptom ends with a fact in the record or a plain "unknown", never a guess.
