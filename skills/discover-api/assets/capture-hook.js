// Record the fetch and XMLHttpRequest requests that the page sends, with the
// answers, and give the records to the scripts of the discover-api skill.
//
// This file is a page script. Do not run it with browser_run_code_unsafe: the
// reply would repeat the whole file. Run the loader that `workdir.py start`
// writes next to the copy of this file in the run directory
// (.discover-api/assets/install-hook.js). The loader registers this file as
// an init script of the tab, so the hook is in each page that the tab loads
// after that, before the scripts of the page.
//
// The hook adds window.__apiHook to the page. Call its functions with
// browser_evaluate:
//
//   () => window.__apiHook.label("A")
//      Start to record, and mark the requests that start from now on as
//      input A (then "B"). The hook records nothing before the first label,
//      so it does not keep the request of a login form.
//   () => window.__apiHook.rows()
//      Stop the capture and return one row for each request. A row has names
//      and, in place of each value, a number: the same number for the same
//      value. It has no value.
//      Save the result with `filename` .discover-api/rows.json for pick.py.
//   () => window.__apiHook.export("<capture>", <id of A>, <id of B>)
//      Return the request file for replay.py: the two requests with their
//      header values and bodies, and the answers that the page got. It holds
//      the login values of the session. Always save it with `filename`
//      .discover-api/request.json, so that it does not go into the chat. The
//      capture ID and the request IDs are in the output of pick.py. Leave out
//      the ID of B to export one request.
//   () => window.__apiHook.clear()
//      Start a new capture, with no label. Set a label to record again.
//
// The records stay in the page. When the page goes to another page of the
// same site, the hook keeps them in sessionStorage during the load, and the
// hook of the new page takes them out again. A page of another site starts an
// empty capture.
//
// Adapted from webapp-re plugin/assets/capture-hook.js, reverse-capture.js,
// and reverse-export.js (MIT License; see LICENSE and UPSTREAM.md in the
// directory of the skill).
(() => {
   // An init script also runs in each frame of the page. The hook is for
   // the top page only: a frame of the same site would share its
   // sessionStorage and replace the saved capture.
   if (window !== window.top) {
      return;
   }

   // The loader ran two times, so this document runs the file two times.
   if (window.__apiHook) {
      return;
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

      // A page load of the same site continues the capture.
      if (stored) {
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

   // The hook records only while a label is set and the capture is not
   // stopped. A request outside that time passes through with no record,
   // so the hook never holds its body.
   const recording = () => Boolean(label) && !paused;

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
      if (!recording()) {
         return originalFetch.apply(this, arguments);
      }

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
      // A page can use one object for many requests, so a request with no
      // record must also remove the record of the request before.
      this.__apiRecord = recording() ? begin(method, url, []) : null;
      return originalOpen.apply(this, arguments);
   };

   // The record of a request that the page opened and did not send yet, or
   // null. After clear() or rows(), such a request is not a part of the
   // capture: the object then drops the record, so the hook keeps no header
   // and no body of it.
   const openRecord = (xhr) => {
      if (xhr.__apiRecord && !(recording() && xhr.__apiRecord.capture === capture)) {
         xhr.__apiRecord = null;
      }

      return xhr.__apiRecord;
   };

   OriginalXHR.prototype.setRequestHeader = function (name, value) {
      const record = openRecord(this);

      if (record) {
         record.headers.push([String(name).toLowerCase(), String(value)]);
      }

      return originalSetHeader.apply(this, arguments);
   };

   OriginalXHR.prototype.send = function (body) {
      const record = openRecord(this);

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

   // The JSON text of a value, with the keys of each object in one order, so
   // that the same value always gives the same text. The text keeps the
   // type: the number 1, the text "1", and true give three texts.
   const textOf = (node) => {
      const sorted = (key, value) => (value && typeof value === "object" && !Array.isArray(value) ? Object.fromEntries(Object.entries(value).sort(([first], [second]) => (first < second ? -1 : 1))) : value);
      return JSON.stringify(node, sorted);
   };

   // The fields of a JSON document, three levels deep: for each one its
   // dotted name and the text of its value. A list gives the names of its
   // first item only. The value of each of those names is the text of the
   // whole list, so that two lists are equal only when each item is.
   const leaves = (node, prefix, depth, list) => {
      if (depth < 3 && node && typeof node === "object" && !Array.isArray(node) && Object.keys(node).length) {
         return Object.entries(node).flatMap(([key, value]) => leaves(value, prefix ? prefix + "." + key : key, depth + 1, list));
      }

      if (depth < 3 && Array.isArray(node) && node.length) {
         return leaves(node[0], prefix + "[]", depth + 1, list === undefined ? textOf(node) : list);
      }

      return prefix ? [[prefix, list === undefined ? textOf(node) : list]] : [];
   };

   // The fields of a request body, each one as a name and the text of its
   // value: the fields of a JSON body, or of a form body. Empty for any
   // other text.
   const bodyFields = (text) => {
      if (!text) {
         return [];
      }

      try {
         return leaves(JSON.parse(text), "", 0);
      } catch (error) {
         const fields = Array.from(new URLSearchParams(text).entries());
         const isForm = text.includes("=") && fields.every((field) => /^[\w.\[\]-]{1,64}$/.test(field[0]));
         // A form value is text: "1" in a form is not the number 1 of a JSON body.
         return isForm ? fields.map(([name, value]) => [name, textOf(value)]) : [];
      }
   };

   // A function that gives each field of a request a mark: a number that
   // stands for its value, so that a row needs no value. In one scope (the
   // method and the address of the request, for the query string or for the
   // body), two fields with the same name get the same mark only when they
   // have the same value. A name can occur more than one time in a request;
   // all its values, in their order, are then one value.
   const marker = () => {
      const known = new Map();

      return (scope, fields) => {
         const values = new Map();
         fields.forEach(([name, value]) => (values.get(name) || values.set(name, []).get(name)).push(value));
         // One mark for each name, also for a name that occurs many times.
         const marks = new Map();

         values.forEach((all, name) => {
            const key = JSON.stringify([scope, name]);
            const seen = known.get(key) || known.set(key, new Map()).get(key);
            const value = JSON.stringify(all);
            marks.set(name, seen.get(value) || seen.set(value, seen.size + 1).get(value));
         });

         return fields.map(([name]) => marks.get(name));
      };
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

   const row = (record, id, mark) => {
      const url = new URL(record.url, document.baseURI);
      const [operation, mutation] = operationOf(record.body, url.search);
      const address = url.origin + url.pathname;
      const query = Array.from(url.searchParams.entries());
      const body = bodyFields(record.body);

      return {
         id: id,
         label: record.label,
         method: record.method,
         url: address,
         query: query.map((field) => field[0]),
         queryMarks: mark("query " + record.method + " " + address, query),
         headers: record.headers.map((pair) => pair[0]),
         // A mark counts each value of a name, also below the limit of names.
         body: body.slice(0, maxNames).map((field) => field[0]),
         bodyMarks: mark("body " + record.method + " " + address, body).slice(0, maxNames),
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
         const mark = marker();
         return { source: "hook", capture: capture, rows: records.map((record, id) => row(record, id, mark)) };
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
})();
