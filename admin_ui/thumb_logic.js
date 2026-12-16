// The thumbnail browser's logic (PROBLEMS.md §921), apart from the page so
// it is tested in node (tests/test_thumbnail_browser_js.py): which branch a
// picture is in, search, the sorts, the seeded shuffle, the upload gate's
// sentences and the best-matches ranking. Served at /admin/thumb-logic.js;
// the page draws, this decides. Holds no data.
(function (root) {
  "use strict";
  var T = {};

  // ---------------------------------------------------------------- the tree
  // Each node's label, parent, facet and level-1 branch, from the Categories
  // page's own tree; and the rail: every facet with its level-1 children, in
  // the tree's order and nothing deeper.
  T.index = function (tree) {
    var info = {}, rail = [];
    (tree.facets || []).forEach(function (f) {
      info[f.id] = { label: f.label, parent: "", facet: f.id, l1: "", depth: 0 };
      var kids = [];
      (function walk(nodes, parent, l1, depth) {
        (nodes || []).forEach(function (n) {
          var top = depth === 1 ? n.id : l1;
          info[n.id] = { label: n.label || n.id, parent: parent, facet: f.id, l1: top, depth: depth };
          if (depth === 1) kids.push(n.id);
          walk(n.children, n.id, top, depth + 1);
        });
      })(f.children, f.id, "", 1);
      rail.push({ id: f.id, kids: kids });
    });
    return { info: info, rail: rail };
  };
  T.label = function (info, id) { return (info[id] && info[id].label) || id; };
  T.ancestors = function (info, id) {
    var out = [], seen = {}, cur = info[id];
    while (cur && cur.parent && !seen[cur.parent]) {
      seen[cur.parent] = 1;
      out.push(cur.parent);
      cur = info[cur.parent];
    }
    return out;
  };

  // A picture is in a branch when its origin, or any category wearing it, is
  // that branch's root or anywhere beneath it - rolled up to the facet and
  // the level-1 branch. "unused": nobody wears it and it has no origin.
  // Also builds what search reads: the title and every such category's name.
  T.place = function (it, info) {
    var keys = {}, nodes = (it.used_by || []).slice();
    if (it.origin_category_id) nodes.push(it.origin_category_id);
    nodes.forEach(function (n) {
      var i = info[n];
      if (!i) return;
      keys[i.facet] = 1;
      if (i.l1) keys[i.l1] = 1;
    });
    if (!(it.used_by || []).length && !it.origin_category_id) keys.unused = 1;
    it._in = keys;
    it._hay = [it.title || ""].concat(nodes.map(function (n) { return T.label(info, n); }))
      .join(" \u0001 ").toLowerCase();
    return it;
  };
  T.inScope = function (it, scope) { return !scope || scope === "all" || !!it._in[scope]; };
  T.counts = function (items) {
    var counts = { all: items.length, unused: 0 };
    items.forEach(function (it) { for (var k in it._in) counts[k] = (counts[k] || 0) + 1; });
    return counts;
  };

  // ---------------------------------------------------------------- search
  // Case-insensitive, any part of a word, every typed word must match.
  T.words = function (q) { return String(q || "").toLowerCase().split(/\s+/).filter(Boolean); };
  T.matches = function (it, words) {
    for (var i = 0; i < words.length; i++) if (it._hay.indexOf(words[i]) < 0) return false;
    return true;
  };

  // ---------------------------------------------------------------- sorting
  //: As the server's (thumbnail_library.NEUTRAL_SATURATION, HUE_BAND_DEGREES).
  T.NEUTRAL_SATURATION = 15;
  T.HUE_BAND = 30;
  T.colourKey = function (it) {
    if (it.hue == null || it.saturation == null || it.lightness == null) return [2, 0, 0];
    if (it.saturation < T.NEUTRAL_SATURATION) return [1, 0, -it.lightness];
    return [0, Math.floor(it.hue / T.HUE_BAND), -it.lightness];
  };
  // A seeded place for each picture: the same seed puts the same picture in
  // the same order whatever else is filtered out, so searching or changing
  // scope never reshuffles. Only Shuffle again changes the seed.
  T.rank = function (seed, id) {
    var h = (2166136261 ^ seed) >>> 0;
    for (var i = 0; i < id.length; i++) { h ^= id.charCodeAt(i); h = Math.imul(h, 16777619); }
    h ^= h >>> 13; h = Math.imul(h, 0x5bd1e995); h ^= h >>> 15;
    return h >>> 0;
  };
  var collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
  T.byTitle = function (a, b) { return collator.compare(a.title || "", b.title || "") || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0); };
  T.SORTS = ["az", "color", "new", "old", "random"];
  T.sort = function (list, how, seed) {
    var out = list.slice();
    if (how === "color") out.sort(function (a, b) {
      var x = T.colourKey(a), y = T.colourKey(b);
      return x[0] - y[0] || x[1] - y[1] || x[2] - y[2] || T.byTitle(a, b);
    });
    else if (how === "new" || how === "old") out.sort(function (a, b) {
      if (!a.created_at !== !b.created_at) return a.created_at ? -1 : 1;   // undated last, both ways
      var d = (a.created_at || 0) - (b.created_at || 0);
      return (how === "new" ? -d : d) || T.byTitle(a, b);
    });
    else if (how === "random") out.sort(function (a, b) { return T.rank(seed, a.id) - T.rank(seed, b.id) || T.byTitle(a, b); });
    else out.sort(T.byTitle);
    return out;
  };

  // ---------------------------------------------------------------- the gate
  // The server's spec and sentences (thumbnail_library.SPEC), filled the
  // same way, so the browser's refusal reads exactly as the server's.
  T.mb = function (n) { return (Math.round(n / 104857.6) / 10).toFixed(1).replace(/\.0$/, "") + " MB"; };
  T.allowed = function (names) {
    return names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " or " + names[names.length - 1];
  };
  T.message = function (code, m, spec) {
    m = m || {};
    var v = { size: T.mb(m.bytes || 0), limit: T.mb(spec.max_bytes),
              type_phrase: spec.type_phrases[m.type] || (m.type ? "a " + m.type : "this file"),
              allowed: T.allowed(spec.type_names), width: m.width || 0, height: m.height || 0,
              ratio: spec.aspect_width + ":" + spec.aspect_height,
              min_width: spec.min_width, min_height: spec.min_height };
    return spec.messages[code].replace(/\{(\w+)\}/g, function (_, k) { return v[k]; });
  };
  T.ALLOWED_TYPES = ["JPEG", "PNG", "WebP"];
  T.sniff = function (b) {
    function at(i, s) { for (var j = 0; j < s.length; j++) if (b[i + j] !== s.charCodeAt(j)) return false; return true; }
    if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "JPEG";
    if (b[0] === 0x89 && at(1, "PNG\r\n\x1a\n")) return "PNG";
    if (at(0, "RIFF") && at(8, "WEBP")) return "WebP";
    if (at(0, "GIF87a") || at(0, "GIF89a")) return "GIF";
    if (at(0, "BM")) return "BMP";
    if (at(0, "II*\x00") || at(0, "MM\x00*")) return "TIFF";
    if (at(0, "%PDF")) return "PDF";
    if (at(0, "\x00\x00\x01\x00")) return "ICO";
    if (at(4, "ftyp")) {
      if (at(8, "avif") || at(8, "avis")) return "AVIF";
      if (["heic", "heix", "hevc", "heif", "mif1", "msf1"].some(function (x) { return at(8, x); })) return "HEIC";
    }
    var text = String.fromCharCode.apply(null, Array.prototype.slice.call(b, 0, 1024)).toLowerCase();
    if (/^[﻿\s]*(<svg|<\?xml)/.test(text) || text.indexOf("<svg") >= 0) return "SVG";
    return "";
  };
  // What is known before the picture is decoded, and after: the order of
  // the server's checks (too large, type, unreadable, shape, size).
  T.checkHead = function (size, head, spec) {
    var m = { bytes: size };
    if (size > spec.max_bytes) return { ok: false, code: "too_large", measured: m };
    if (!size) return { ok: false, code: "unreadable", measured: m };
    m.type = T.sniff(head);
    if (m.type && T.ALLOWED_TYPES.indexOf(m.type) < 0) return { ok: false, code: "wrong_type", measured: m };
    return { ok: true, measured: m };
  };
  T.checkSize = function (m, spec) {
    var target = spec.aspect_width / spec.aspect_height;
    if (Math.abs(m.width / m.height - target) / target > spec.aspect_tolerance) return { ok: false, code: "wrong_aspect", measured: m };
    if (m.width < spec.min_width || m.height < spec.min_height) return { ok: false, code: "too_small", measured: m };
    return { ok: true, measured: m };
  };

  // ---------------------------------------------------------- best matches
  // The plan's Section 10. Each picture takes the highest score that
  // applies, plus BEST.EXTRA for every other reason that also applies; ties
  // go to the picture more categories wear, then the newer. Starting values,
  // expected to be tuned.
  T.BEST = { parent: 100, history: 90, sibling: 80, child: 70, name: 60, ancestor: 50, branch: 40, facet: 20,
             EXTRA: 5, LIMIT: 8, MIN_WORD: 3, STOP: ["the", "and", "of", "for"] };
  T.nameWords = function (text) {
    return String(text || "").toLowerCase().split(/[^a-z0-9]+/).filter(function (w) {
      return w.length >= T.BEST.MIN_WORD && T.BEST.STOP.indexOf(w) < 0;
    });
  };
  T.best = function (node, items, info, history, currentId, limit) {
    var B = T.BEST, me = info[node] || { parent: "", facet: node, l1: "", depth: 0 };
    var parent = me.parent, ancestors = T.ancestors(info, node);
    var higher = ancestors.slice(1);                     // grandparent and up, the facet too
    var mine = {};
    T.nameWords(T.label(info, node)).forEach(function (w) { mine[w] = 1; });
    var before = {};
    (history || []).forEach(function (h) {
      if (h.thumbnail_id) before[h.thumbnail_id] = 1;
      if (h.previous_thumbnail_id) before[h.previous_thumbnail_id] = 1;
    });
    var branch = me.depth >= 1 ? (me.l1 || node) : "";
    var out = [];
    items.forEach(function (it) {
      if (it.id === currentId) return;
      var users = (it.used_by || []).filter(function (u) { return u !== node; });
      var reasons = [];
      function add(score, why) { reasons.push({ score: score, why: why }); }
      if (parent && users.indexOf(parent) >= 0) add(B.parent, "Parent: " + T.label(info, parent));
      if (before[it.id]) add(B.history, "Used here before");
      var sib = users.filter(function (u) { return info[u] && info[u].parent === parent && parent; })[0];
      if (sib) add(B.sibling, "Sibling: " + T.label(info, sib));
      var child = users.filter(function (u) { return T.ancestors(info, u).indexOf(node) >= 0; })[0];
      if (child) add(B.child, "Child: " + T.label(info, child));
      var texts = [it.title].concat(users.map(function (u) { return T.label(info, u); }));
      var word = "";
      texts.some(function (t) { return T.nameWords(t).some(function (w) { if (mine[w]) { word = w; return true; } return false; }); });
      if (word) add(B.name, "Name match: " + word);
      var anc = users.filter(function (u) { return higher.indexOf(u) >= 0; })[0];
      if (anc) add(B.ancestor, "Ancestor: " + T.label(info, anc));
      if (branch && it._in && it._in[branch]) add(B.branch, "Same branch: " + T.label(info, branch));
      if (me.facet && it._in && it._in[me.facet]) add(B.facet, "Same facet: " + T.label(info, me.facet));
      if (!reasons.length) return;
      reasons.sort(function (a, b) { return b.score - a.score; });
      out.push({ item: it, score: reasons[0].score + B.EXTRA * (reasons.length - 1), why: reasons[0].why });
    });
    out.sort(function (a, b) {
      return b.score - a.score || (b.item.used_by || []).length - (a.item.used_by || []).length
        || (b.item.created_at || 0) - (a.item.created_at || 0) || T.byTitle(a.item, b.item);
    });
    return out.slice(0, limit || B.LIMIT);
  };

  root.FAMThumbs = T;
  if (typeof module !== "undefined" && module.exports) module.exports = T;
})(typeof window !== "undefined" ? window : globalThis);
