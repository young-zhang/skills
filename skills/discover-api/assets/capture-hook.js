// Record every fetch and XMLHttpRequest that the page sends, with the answer,
// and give the records to the scripts of the discover-api skill.
//
// Run with the Playwright MCP tool browser_run_code_unsafe and `filename` set
// to the copy of this file in the run directory
// (.discover-api/assets/capture-hook.js). It installs the hook in the page
// now, and as an init script, so the hook is also in place before the page's
// own scripts run on each later load of this tab.
//
// The hook adds window.__apiHook to the page. Call its functions with
// browser_evaluate:
//
//   () => window.__apiHook.label("A")
//      Mark the requests that start from now on as input A (then "B").
//   () => window.__apiHook.rows()
//      Stop the capture and return one row with names only for each request.
//      Save the result with `filename` .discover-api/rows.json for pick.py.
//   () => window.__apiHook.export("<capture>", <id of A>, <id of B>)
//      Return the request file for replay.py: the two requests with their
//      header values and bodies, and the answers that the page got. It holds
//      the login values of the session. Always save it with `filename`
//      .discover-api/request.json, so that it does not go into the chat. The
//      capture ID and the request IDs are in the output of pick.py. Leave out
//      the ID of B to export one request.
//   () => window.__apiHook.clear()
//      Start a new capture. A second run of this file does the same.
//
// The records stay in the page. When the page goes to another page of the
// same site, the hook keeps them in sessionStorage during the load, and the
// hook of the new page takes them out again. A page of another site starts an
// empty capture.
//
// Adapted from webapp-re plugin/assets/capture-hook.js, reverse-capture.js,
// and reverse-export.js (MIT License; see LICENSE and UPSTREAM.md in the
// directory of the skill).
async (page) => {
   const hook = (options) => {
      const fromInit = Boolean(options && options.init);

      // The init script also runs in each frame of the page. The hook is for
      // the top page only: a frame of the same site would share its
      // sessionStorage and replace the saved capture.
      if (window !== window.top) {
         return { installed: false, frame: true };
      }

      if (window.__apiHook) {
         // The init script runs once more for each run of this file. Only a
         // run that the agent started begins a new capture.
         if (!fromInit) {
            window.__apiHook.clear();
         }

         return { installed: false, cleared: !fromInit };
      }

      const maxRecords = 200;
      const maxBodyChars = 65536;
      const maxAnswerChars = 1000000;
      const maxNames = 40;
      const settleMs = 1500;
      const storeKey = "__apiHookStore";
      // Headers that the browser sets itself. A page script cannot set them,
      // and the Python client sets its own.
      const browserHeaders = /^(accept-encoding|accept-language|connection|content-length|host|origin|referer|user-agent|sec-.*)$/i;
      const newId = () => Math.random().toString(36).slice(2, 10);

      let records = [];
      let capture = newId();
      let label = "";
      let paused = false;

      try {
         const stored = sessionStorage.getItem(storeKey);
         sessionStorage.removeItem(storeKey);

         // Only a page load continues a capture. A run that the agent started
         // begins a new one.
         if (stored && fromInit) {
            const state = JSON.parse(stored);
            records = state.records;
            capture = state.capture;
            label = state.label;
            paused = state.paused;
         }
      } catch (error) {
         // No sessionStorage on this page, or no valid state in it.
      }

      window.addEventListener("pagehide", () => {
         const state = { records: records, capture: capture, label: label, paused: paused };

         // sessionStorage has a size limit. When the state is too large, give
         // up the largest answers first; a request without its answer can
         // still be listed.
         for (let attempt = 0; attempt <= maxRecords; attempt += 1) {
            try {
               sessionStorage.setItem(storeKey, JSON.stringify(state));
               return;
            } catch (error) {
               const largest = records.filter((record) => typeof record.answer === "string").sort((first, second) => second.answer.length - first.answer.length)[0];

               if (!largest) {
                  return;
               }

               largest.answer = null;
               largest.answerState = "missing";
            }
         }
      });

      const remember = (record) => {
         // A request that started in an earlier capture is not a part of
         // this one.
         if (paused || record.capture !== capture) {
            return;
         }

         records.push(record);

         if (records.length > maxRecords) {
            records.shift();
         }
      };

      // The browser resolves a relative address against the base address of
      // the document, which a <base> element can change.
      const absolute = (url) => {
         try {
            return new URL(String(url), document.baseURI).href;
         } catch (error) {
            return String(url);
         }
      };

      const begin = (method, url, pairs) => ({
         capture: capture,
         label: label,
         method: String(method || "GET").toUpperCase(),
         url: absolute(url),
         headers: pairs,
         body: null,
         bodyState: "none",
         status: null,
         type: "",
         answer: null,
         answerState: "missing",
      });

      // Keep a request body only when replay.py can send the same text again.
      // A cut or converted body would make it send a different request.
      const setBody = (record, body) => {
         if (body == null) {
            return;
         }

         const isForm = body instanceof URLSearchParams;
         const text = typeof body === "string" || isForm ? String(body) : null;

         if (text === null || text.length > maxBodyChars) {
            record.bodyState = "changed";
            return;
         }

         record.body = text;
         record.bodyState = "exact";

         // The browser sends a URLSearchParams body as a form without a
         // header from the page. Keep that content type.
         if (isForm && !record.headers.some((pair) => pair[0] === "content-type")) {
            record.headers.push(["content-type", "application/x-www-form-urlencoded;charset=UTF-8"]);
         }
      };

      const setAnswer = (record, text) => {
         if (typeof text !== "string") {
            record.answerState = "unreadable";
         } else if (text.length > maxAnswerChars) {
            record.answerState = "cut";
         } else {
            record.answer = text;
            record.answerState = text ? "present" : "empty";
         }
      };

      // Read the text of an answer from a copy of it. An answer can be a
      // stream that never ends, so the hook reads its copy in parts and stops
      // after maxAnswerChars characters. The page reads its own copy.
      const readAnswer = async (copy, type) => {
         if (!copy.body) {
            return "";
         }

         // Decode with the charset of the answer, as XMLHttpRequest, a HAR
         // file, and replay.py do. Without a charset the text is UTF-8.
         const charset = /charset\s*=\s*"?([\w.:-]+)/i.exec(type);
         let decoder;

         try {
            decoder = new TextDecoder(charset ? charset[1] : "utf-8");
         } catch (error) {
            decoder = new TextDecoder();
         }

         const reader = copy.body.getReader();
         let text = "";

         for (;;) {
            const part = await reader.read();

            if (part.done) {
               return text + decoder.decode();
            }

            text += decoder.decode(part.value, { stream: true });

            if (text.length > maxAnswerChars) {
               reader.cancel().catch(() => {});
               return text;
            }
         }
      };

      const originalFetch = window.fetch;
      window.fetch = async function (input, init) {
         const request = input instanceof Request ? input : null;
         // Read the headers of the page one time, as the browser does, and
         // give the browser the same values. The page can give them as an
         // object, a list, a Map, or Headers, and a second read could give
         // other values.
         const options = init && init.headers != null ? { ...init, headers: new Headers(init.headers) } : init;
         const headers = (options && options.headers) || (request && request.headers);
         const record = begin((options && options.method) || (request && request.method), request ? request.url : input, headers ? Array.from(headers.entries()) : []);
         setBody(record, options && options.body);

         if (request && !(options && options.body != null) && request.body) {
            record.bodyState = "changed";
            request.clone().arrayBuffer().then((bytes) => {
               // A body that is not valid UTF-8 text cannot be sent again as
               // text; the decoder then throws, and the state stays "changed".
               const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
               record.bodyState = "none";
               setBody(record, text);
            }).catch(() => {});
         }

         try {
            const response = await originalFetch.apply(this, options ? [input, options] : [input]);
            record.status = response.status;
            record.type = response.headers.get("content-type") || "";
            readAnswer(response.clone(), record.type).then((text) => setAnswer(record, text), () => setAnswer(record, null));
            remember(record);
            return response;
         } catch (error) {
            remember(record);
            throw error;
         }
      };

      const OriginalXHR = window.XMLHttpRequest;
      const originalOpen = OriginalXHR.prototype.open;
      const originalSend = OriginalXHR.prototype.send;
      const originalSetHeader = OriginalXHR.prototype.setRequestHeader;

      OriginalXHR.prototype.open = function (method, url) {
         this.__apiRecord = begin(method, url, []);
         return originalOpen.apply(this, arguments);
      };

      OriginalXHR.prototype.setRequestHeader = function (name, value) {
         if (this.__apiRecord) {
            this.__apiRecord.headers.push([String(name).toLowerCase(), String(value)]);
         }

         return originalSetHeader.apply(this, arguments);
      };

      OriginalXHR.prototype.send = function (body) {
         const record = this.__apiRecord;

         if (record) {
            // The browser sends no body with GET and HEAD.
            if (record.method !== "GET" && record.method !== "HEAD") {
               setBody(record, body);
            }

            // A page can use one XMLHttpRequest object for many requests, and
            // can start the next one in a handler of the request before. So
            // the listener takes the answer when the request is done
            // (readyState 4). It is a capture listener, which the browser
            // calls before the handlers of the page for the same event. It
            // removes itself when the object already has a newer request.
            const done = () => {
               if (this.__apiRecord !== record) {
                  this.removeEventListener("readystatechange", done, true);
                  return;
               }

               if (this.readyState !== 4) {
                  return;
               }

               this.removeEventListener("readystatechange", done, true);
               record.status = this.status;
               record.type = this.getResponseHeader("content-type") || "";

               if (this.responseType === "" || this.responseType === "text") {
                  setAnswer(record, this.responseText);
               } else if (this.responseType === "json" && this.response !== null) {
                  setAnswer(record, JSON.stringify(this.response));
               } else {
                  setAnswer(record, null);
               }

               remember(record);
            };

            this.addEventListener("readystatechange", done, true);
         }

         return originalSend.apply(this, arguments);
      };

      // The functions below give the same names for a request as
      // scripts/har.py gives for a request of a HAR file.
      const leafNames = (node, prefix, depth) => {
         if (depth < 3 && node && typeof node === "object" && !Array.isArray(node) && Object.keys(node).length) {
            return Object.entries(node).flatMap(([key, value]) => leafNames(value, prefix ? prefix + "." + key : key, depth + 1));
         }

         if (depth < 3 && Array.isArray(node) && node.length) {
            return leafNames(node[0], prefix + "[]", depth + 1);
         }

         return prefix ? [prefix] : [];
      };

      const bodyNames = (text) => {
         if (!text) {
            return [];
         }

         try {
            return leafNames(JSON.parse(text), "", 0).slice(0, maxNames);
         } catch (error) {
            const names = Array.from(new URLSearchParams(text).keys());
            const isForm = text.includes("=") && names.every((name) => /^[\w.\[\]-]{1,64}$/.test(name));
            return isForm ? names.slice(0, maxNames) : [];
         }
      };

      // The operation name of a GraphQL request, and whether the request is a
      // mutation, which changes data. A document can hold several operations;
      // without a name that selects one, a mutation anywhere in it counts.
      const graphql = (fields) => {
         if (!fields || typeof fields !== "object" || typeof fields.query !== "string") {
            return ["", false];
         }

         let top = "";
         let depth = 0;

         // Keep only the text outside strings, comments, and braces. A brace
         // becomes a space, so that the words before and after a selection
         // set stay two words.
         for (const char of fields.query.replace(/"""(?:\\"""|[\s\S])*?"""|"(?:\\.|[^"\\\n])*"|#[^\n\r]*/g, " ")) {
            if (char === "{") {
               depth += 1;
               top += " ";
            } else if (char === "}") {
               depth = Math.max(depth - 1, 0);
               top += " ";
            } else if (depth === 0) {
               top += char;
            }
         }

         const operations = Array.from(top.matchAll(/(?<![$@\w])(query|mutation|subscription)\b\s*([A-Za-z_]\w*)?/g)).map((match) => [match[1], match[2] || ""]);
         let name = typeof fields.operationName === "string" ? fields.operationName : "";
         const selected = operations.filter((operation) => name && operation[1] === name);

         if (!name && operations.length === 1) {
            name = operations[0][1];
         }

         return [name, (selected.length ? selected : operations).some((operation) => operation[0] === "mutation")];
      };

      // graphql for a request, in each form that a GraphQL request can have: a
      // JSON body, a JSON list of several requests, a form body with a query
      // field, a body that is the document itself, and the query string of
      // the address. The result is the first operation name that one of them
      // gives, and whether one of them is a mutation.
      const operationOf = (text, query) => {
         const candidates = [];
         const addJson = (source) => {
            const parsed = JSON.parse(source);
            candidates.push(...(Array.isArray(parsed) ? parsed : [parsed]));
         };

         if (text) {
            try {
               addJson(text);
            } catch (error) {
               const form = Object.fromEntries(new URLSearchParams(text));
               candidates.push(form);

               // A body that is a GraphQL document itself: after spaces,
               // commas, a byte order mark, and comments, it starts with an
               // operation, a fragment, or a selection set.
               let rest = text.replace(/^[\s,\ufeff]+/, "");

               while (rest.startsWith("#")) {
                  rest = rest.replace(/^#[^\n\r]*/, "").replace(/^[\s,\ufeff]+/, "");
               }

               if (/^(?:(?:query|mutation|subscription|fragment)\b|\{)/.test(rest)) {
                  candidates.push({ query: text });
               }

               // A request with a file upload has the GraphQL request as
               // JSON in the form field "operations".
               if (typeof form.operations === "string") {
                  try {
                     addJson(form.operations);
                  } catch (formError) {
                     candidates.push({ query: "mutation" }); // cannot be checked, so it counts as one
                  }
               }
            }
         }

         candidates.push(Object.fromEntries(new URLSearchParams(query)));
         const found = candidates.map(graphql);
         const named = found.find((item) => item[0]);
         return [named ? named[0] : "", found.some((item) => item[1])];
      };

      const topShape = (text) => {
         let parsed;

         try {
            parsed = JSON.parse(text);
         } catch (error) {
            return "text " + text.length;
         }

         if (Array.isArray(parsed)) {
            return "array " + parsed.length;
         }

         if (!parsed || typeof parsed !== "object") {
            return "value";
         }

         return Object.entries(parsed).slice(0, 20).map(([name, value]) => (Array.isArray(value) ? name + "[" + value.length + "]" : name)).join(",");
      };

      // The media type of a Content-Type value, without its parameters. A
      // parameter can hold any text, so a row never has it.
      const mediaType = (value) => {
         const head = String(value || "").split(";")[0].trim().toLowerCase();
         return /^[\w.+-]+\/[\w.+-]+$/.test(head) ? head : "";
      };

      const row = (record, id) => {
         const url = new URL(record.url, document.baseURI);
         const [operation, mutation] = operationOf(record.body, url.search);

         return {
            id: id,
            label: record.label,
            method: record.method,
            url: url.origin + url.pathname,
            query: Array.from(url.searchParams.keys()),
            headers: record.headers.map((pair) => pair[0]),
            body: bodyNames(record.body),
            bodyState: record.bodyState,
            operation: operation,
            mutation: mutation,
            status: record.status,
            type: mediaType(record.type),
            size: record.answer ? record.answer.length : 0,
            response: record.answerState,
            shape: record.answer ? topShape(record.answer) : "",
            // A page script cannot see the Cookie header of a request.
            cookies: "unknown",
         };
      };

      const exported = (id, name) => {
         const record = records[id];

         if (!record) {
            throw new Error("no request " + id + " in the capture");
         }

         if (record.bodyState === "changed") {
            throw new Error("request " + id + ": the body was cut or converted, so the same request cannot be sent again");
         }

         const headers = record.headers.filter((pair) => !browserHeaders.test(pair[0]));
         headers.push(["user-agent", navigator.userAgent], ["origin", location.origin]);

         return {
            label: name,
            method: record.method,
            url: record.url,
            headers: headers,
            body: record.body,
            observed: { status: record.status, type: record.type, state: record.answerState, body: record.answer },
         };
      };

      window.__apiHook = {
         label: (name) => {
            label = String(name);
            return { label: label };
         },
         rows: async () => {
            // Wait for the answers of the last requests.
            await new Promise((resolve) => setTimeout(resolve, settleMs));
            // Stop the capture, so that the IDs of the rows stay valid.
            paused = true;
            return { source: "hook", capture: capture, rows: records.map(row) };
         },
         export: (captureId, first, second) => {
            if (captureId !== capture) {
               throw new Error("the capture changed since pick.py listed it; save the rows and run pick.py again");
            }

            const requests = [exported(first, "A")];

            if (second != null) {
               requests.push(exported(second, "B"));
            }

            return { source: "hook", requests: requests };
         },
         clear: () => {
            records = [];
            capture = newId();
            label = "";
            paused = false;
            return { cleared: true };
         },
      };

      return { installed: true, records: records.length };
   };

   await page.addInitScript(hook, { init: true });
   return page.evaluate(hook, { init: false });
}
