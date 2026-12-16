/* Student Desk 38: the quick "are you a person?" check on sign-in forms (see studyportal/pow.py).
   A form with a pow_token field carries a signed challenge; this finds the number for pow_nonce in the background as soon as the
   page opens, so it's usually ready before the password is typed. Plain JavaScript SHA-256 (crypto.subtle needs HTTPS, and the portal
   is often used over plain HTTP at home). Works in Edge, Firefox, Chrome and Safari on Windows, macOS, Android and iPhone. */
(function () {
  "use strict";
  var K = new Uint32Array([0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,
    0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,
    0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,
    0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2]);
  var W = new Uint32Array(64);
  function rotr(x, n) { return (x >>> n) | (x << (32 - n)); }
  /* SHA-256 of an ASCII string shorter than 56 bytes (one block: the challenge id is 32 hex digits, ':' and the number) -> first word, second word */
  function sha256short(s) {
    var i, j; for (i = 0; i < 16; i++) W[i] = 0;
    for (i = 0; i < s.length; i++) W[i >> 2] |= (s.charCodeAt(i) & 0xff) << (24 - 8 * (i & 3));
    W[s.length >> 2] |= 0x80 << (24 - 8 * (s.length & 3)); W[15] = s.length * 8;
    for (i = 16; i < 64; i++) {
      var a0 = W[i - 15], a1 = W[i - 2];
      W[i] = (W[i - 16] + (rotr(a0, 7) ^ rotr(a0, 18) ^ (a0 >>> 3)) + W[i - 7] + (rotr(a1, 17) ^ rotr(a1, 19) ^ (a1 >>> 10))) >>> 0;
    }
    var a = 0x6a09e667, b = 0xbb67ae85, c = 0x3c6ef372, d = 0xa54ff53a, e = 0x510e527f, f = 0x9b05688c, g = 0x1f83d9ab, h = 0x5be0cd19;
    for (j = 0; j < 64; j++) {
      var t1 = (h + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[j] + W[j]) >>> 0;
      var t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    return [(a + 0x6a09e667) >>> 0, (b + 0xbb67ae85) >>> 0];
  }
  function zeroBits(w) { var n = 0, k; for (k = 0; k < 2; k++) { if (w[k] === 0) { n += 32; continue; } n += Math.clz32(w[k]); break; } return n; }
  function parse(token) {
    try { var b = token.split(".")[0].replace(/-/g, "+").replace(/_/g, "/"); while (b.length % 4) b += "="; return JSON.parse(atob(b)); }
    catch (e) { return null; }
  }
  function solve(form) {
    var tok = form.querySelector("input[name=pow_token]"), out = form.querySelector("input[name=pow_nonce]");
    if (!tok || !out || form.dataset.powState) return;
    var d = parse(tok.value); if (!d || !d.n) return;
    form.dataset.powState = "working";
    var pre = d.n + ":", i = 0, bits = d.b;
    (function chunk() {
      var stop = i + 20000;
      for (; i < stop; i++) {
        if (zeroBits(sha256short(pre + i)) >= bits) {
          out.value = String(i); form.dataset.powState = "done";
          if (form.dataset.powWaiting) { form.dataset.powWaiting = ""; form.requestSubmit ? form.requestSubmit(form._powSubmitter || undefined) : form.submit(); }
          return;
        }
      }
      setTimeout(chunk, 0);          /* let the page stay responsive while it works */
    })();
  }
  function init() {
    var forms = []; Array.prototype.forEach.call(document.querySelectorAll("input[name=pow_token]"), function (inp) { if (inp.form && forms.indexOf(inp.form) < 0) forms.push(inp.form); });
    forms.forEach(function (form) {
      solve(form);
      form.addEventListener("submit", function (ev) {
        if (form.dataset.powState === "done") return;
        ev.preventDefault(); form.dataset.powWaiting = "1"; form._powSubmitter = ev.submitter || null;
        var note = form.querySelector(".pow-note"); if (note) { note.hidden = false; note.textContent = "Checking this browser… a moment."; }
        solve(form);
      });
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
