// Run skills/utilities/discover-api/assets/capture-hook.js in Node with a made-up page,
// for test_hook.py.
//
// Usage: node hook_harness.js <origin of the made-up site>
//
// The script makes the browser objects that the hook uses (window, location,
// fetch, XMLHttpRequest, sessionStorage), sends requests as a page does, and
// prints one JSON object with what the hook returned. No request goes to the
// network: fetch and XMLHttpRequest answer with made-up data.
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const base = process.argv[2];
const TOKEN = "made-up-token-value-1234567890";
const YEARS = {
   2024: [{ name: "Pat Example", value: 91 }],
   2023: [{ name: "Pat Example", value: 77 }, { name: "Pat Example", value: 78 }],
};

const source = fs.readFileSync(path.join(__dirname, "..", "..", "skills", "utilities", "discover-api", "assets", "capture-hook.js"), "utf8");
// The browser runs the file in the same way, as an init script of each new
// document: as one script.
const runHook = () => vm.runInThisContext(source);

// The answer of the made-up site, as the browser would get it.
const answerFor = (url) => {
   const year = String(url).includes("2023") ? 2023 : 2024;
   return JSON.stringify({ items: YEARS[year], total: YEARS[year].length, requestId: "browser" });
};

// The parts of XMLHttpRequest that the hook and the made-up page use. As in a
// browser, readystatechange comes before the load handler of the page.
class FakeXHR {
   constructor() {
      this.listeners = [];
      this.responseType = "";
      this.status = 0;
      this.readyState = 0;
      this.onload = null;
   }

   // The browser calls the capture listeners of the object first, then the
   // other handlers in the order in which the page added them.
   changeState(state) {
      this.readyState = state;
      const listeners = this.listeners.slice();
      listeners.filter((item) => item.capture).forEach((item) => item.listener.call(this));

      if (this.onreadystatechange) {
         this.onreadystatechange();
      }

      listeners.filter((item) => !item.capture).forEach((item) => item.listener.call(this));
   }

   open(method, url) {
      this.url = url;
      this.status = 0;
      this.responseText = "";
      this.changeState(1);
   }

   setRequestHeader() {}

   addEventListener(name, listener, capture) {
      if (name === "readystatechange") {
         this.listeners.push({ listener: listener, capture: Boolean(capture) });
      }
   }

   removeEventListener(name, listener) {
      this.listeners = this.listeners.filter((item) => item.listener !== listener);
   }

   getResponseHeader(name) {
      return name.toLowerCase() === "content-type" ? "application/json" : null;
   }

   // With `hold` set, the request never ends, as when the page starts a new
   // request on the same object before the answer comes.
   send() {
      if (this.hold) {
         return;
      }

      this.status = 200;
      this.responseText = answerFor(this.url);
      this.response = this.responseType === "json" ? JSON.parse(this.responseText) : this.responseText;
      this.changeState(4);

      if (this.onload) {
         this.onload();
      }
   }
}

const storage = new Map();
let pagehideListeners = [];
let releaseSlow = () => {};

const fakeFetch = async (input) => {
   const url = String(input instanceof Request ? input.url : input);

   if (url.includes("/api/slow")) {
      await new Promise((resolve) => {
         releaseSlow = resolve;
      });
   }

   // A parameter of a content type can hold any text.
   const type = url.includes("/api/typed") ? "application/json; note=" + TOKEN : "application/json";
   const body = url.includes("/api/big") ? "x".repeat(1000001) : answerFor(url);

   if (url.includes("/api/latin")) {
      // The bytes of {"name":"Andre"} with an accent on the last letter, in ISO-8859-1.
      const bytes = Buffer.from([...Buffer.from('{"name":"Andr'), 0xe9, ...Buffer.from('"}')]);
      return new Response(bytes, { status: 200, headers: { "content-type": "application/json; charset=iso-8859-1" } });
   }

   return new Response(body, { status: 200, headers: { "content-type": type } });
};

// Start a new document in the same tab: new window objects, the same
// sessionStorage.
const newDocument = () => {
   pagehideListeners = [];
   delete globalThis.__apiHook;
   globalThis.window = globalThis;
   globalThis.top = globalThis;
   globalThis.location = { href: base + "/app/results", origin: base };
   globalThis.document = { baseURI: base + "/app/results" };
   globalThis.addEventListener = (name, listener) => {
      if (name === "pagehide") {
         pagehideListeners.push(listener);
      }
   };
   globalThis.fetch = fakeFetch;
   globalThis.XMLHttpRequest = class extends FakeXHR {};
   Object.defineProperty(globalThis, "sessionStorage", {
      configurable: true,
      value: {
         getItem: (key) => (storage.has(key) ? storage.get(key) : null),
         setItem: (key, value) => storage.set(key, String(value)),
         removeItem: (key) => storage.delete(key),
      },
   });

   if (!globalThis.navigator) {
      globalThis.navigator = { userAgent: "made-up browser" };
   }
};

const messageOf = (call) => {
   try {
      call();
      return "";
   } catch (error) {
      return error.message;
   }
};

(async () => {
   const headers = { "X-Auth": TOKEN, Accept: "application/json" };

   newDocument();
   runHook();
   const installed = Boolean(window.__apiHook);

   // Before the first label the hook records nothing, so it does not keep
   // the request of a login form.
   await fetch("/login", { method: "POST", body: JSON.stringify({ password: TOKEN }) });
   const login = new XMLHttpRequest();
   login.open("POST", "/login");
   login.send("password=" + TOKEN);

   window.__apiHook.label("A");
   await fetch("/api/results?year=2024&key=made-up-query-secret", { headers: headers });

   // The page loads another page of the same site, after the hook has read
   // the answer. The init script runs in the new document, and the capture
   // and the label must continue.
   await new Promise((resolve) => setTimeout(resolve, 50));
   pagehideListeners.forEach((listener) => listener());
   const stored = storage.get("__apiHookStore") || "";
   const storedRecords = JSON.parse(stored).records.length;
   const storedLogin = /login|password/.test(stored);
   newDocument();
   // The init script also runs in a frame of the page. There it must do
   // nothing: a frame of the same site has the same sessionStorage.
   globalThis.top = {};
   runHook();
   const inFrame = Boolean(window.__apiHook);
   globalThis.top = globalThis;
   runHook();
   // When the loader ran two times, the document runs the file two times.
   // The second run must not start a new capture.
   runHook();
   window.__apiHook.label("B");
   await fetch(new Request(base + "/api/results?year=2023&key=made-up-query-secret", { headers: headers }));

   const mutation = new XMLHttpRequest();
   mutation.open("POST", "/graphql");
   mutation.setRequestHeader("Content-Type", "application/json");
   mutation.send(JSON.stringify({ query: "# send\nmutation Send { send }" }));

   await fetch("/api/search", { method: "POST", body: new URLSearchParams({ status: "final-status" }) });

   const form = new FormData();
   form.append("status", "final-status");
   await fetch("/api/upload", { method: "POST", body: form });

   await fetch("https://www.google-analytics.com/collect?v=1");

   const typed = new XMLHttpRequest();
   typed.responseType = "json";
   typed.open("GET", "/graphql?operationName=Results&query=query+Results+%7B+a+%7D");
   typed.send();

   const rows = await window.__apiHook.rows();
   // The capture is stopped now, so this request gets no row.
   await fetch("/api/late");
   // The same for an object that the page uses again: the new request must
   // not change the record of the request before.
   typed.open("GET", "/api/results?year=2023");
   typed.send();
   const typedAfter = window.__apiHook.export(rows.capture, 6).requests[0].observed.body;
   const exported = window.__apiHook.export(rows.capture, 0, 1);
   const errors = [
      messageOf(() => window.__apiHook.export("other", 0, 1)),
      messageOf(() => window.__apiHook.export(rows.capture, 4)),
      messageOf(() => window.__apiHook.export(rows.capture, 99)),
   ];

   // clear() starts a new capture. It records nothing until a label is set.
   window.__apiHook.clear();
   await fetch("/api/unlabeled");
   const afterNewCapture = await window.__apiHook.rows();

   // A third capture, with requests that need care.
   window.__apiHook.clear();
   window.__apiHook.label("A");
   // A <base> element changes the address of a relative request, and a page
   // can give the headers as a Map.
   document.baseURI = base + "/v2/";
   await fetch("items", { headers: new Map([["X-Auth", TOKEN]]) });
   document.baseURI = base + "/app/results";

   // One XMLHttpRequest object for three requests. The browser sends no body
   // with a GET. The second request never ends.
   const reused = new XMLHttpRequest();
   reused.open("GET", "/api/results?year=2024");
   reused.send("a body that the browser does not send");
   reused.hold = true;
   reused.open("GET", "/api/held");
   reused.send();
   reused.hold = false;
   reused.open("GET", "/api/results?year=2023");
   reused.send();

   // A page that starts the next request on the same object in its load
   // handler.
   const chained = new XMLHttpRequest();
   chained.onload = () => {
      chained.onload = null;
      chained.open("GET", "/api/results?year=2023");
      chained.send();
   };
   chained.open("GET", "/api/results?year=2024");
   chained.send();

   // The same, from a readystatechange handler that the page set before it
   // sent the request.
   const early = new XMLHttpRequest();
   early.onreadystatechange = () => {
      if (early.readyState === 4) {
         early.onreadystatechange = null;
         early.open("GET", "/api/results?year=2023");
         early.send();
      }
   };
   early.open("GET", "/api/results?year=2024");
   early.send();

   // A text body that starts with a byte order mark.
   await fetch(new Request(base + "/api/search", { method: "POST", body: "\uFEFFyear=2024" }));

   // A Request with a body that is not text, and one with a text body.
   await fetch(new Request(base + "/api/upload", { method: "POST", body: new Uint8Array([0xff, 0x80, 0x41]) }));
   await fetch(new Request(base + "/api/search", { method: "POST", body: JSON.stringify({ year: 2024 }) }));
   await fetch("/api/typed");
   // An answer that is longer than the hook keeps.
   await fetch("/api/big");
   // An answer in a charset that is not UTF-8.
   await fetch("/api/latin");
   // A body with many comment signs must not make the hook slow.
   await fetch("/api/search", { method: "POST", body: "#".repeat(5000) });
   const edge = await window.__apiHook.rows();
   const marked = window.__apiHook.export(edge.capture, 7).requests[0].body;
   const latin = window.__apiHook.export(edge.capture, 12).requests[0].observed.body;

   // A request that ends after clear() belongs to the capture before.
   window.__apiHook.clear();
   window.__apiHook.label("A");
   const slow = fetch("/api/slow");
   // A request that the page opens before clear() and sends after it has no
   // record, and its object keeps no header and no body.
   const stale = new XMLHttpRequest();
   stale.open("POST", "/login");
   window.__apiHook.clear();
   stale.setRequestHeader("X-Auth", TOKEN);
   stale.send("password=" + TOKEN);
   const staleRecord = stale.__apiRecord;
   releaseSlow();
   await slow;
   const afterClear = await window.__apiHook.rows();

   // A row has a mark in place of each value. The second request differs
   // from the first one in the type of two values and in two lists, and in
   // nothing of the query string. The third request is the first one again.
   window.__apiHook.clear();
   window.__apiHook.label("A");
   const one = { n: 1, flag: true, tags: ["a", "b"], items: [{ id: 1 }, { id: 2 }] };
   const other = { n: "1", flag: 1, tags: ["a", "c"], items: [{ id: 1 }, { id: 3 }] };

   for (const body of [one, other, one]) {
      await fetch("/api/search?k=1&k=2&n=1", { method: "POST", body: JSON.stringify(body) });
   }

   // A form value is text: "1" is the text of the second request, and "true"
   // is a third value of flag.
   await fetch("/api/search?k=1&k=2&n=1", { method: "POST", body: new URLSearchParams({ n: "1", flag: "true" }) });
   // The same object with its keys in another order is the same value.
   await fetch("/api/search?k=1&k=2&n=1", { method: "POST", body: '{"items": [{"a": 1, "b": 2}]}' });
   await fetch("/api/search?k=1&k=2&n=1", { method: "POST", body: '{"items": [{"b": 2, "a": 1}]}' });

   const valueRows = (await window.__apiHook.rows()).rows;

   console.log(JSON.stringify({ installed, storedRecords, storedLogin, inFrame, rows, typedAfter, exported, errors, afterNewCapture, edge, marked, latin, staleRecord, afterClear, valueRows }));
})();
