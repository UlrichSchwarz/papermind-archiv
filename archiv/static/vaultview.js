"use strict";
// Shows what is in the vault without the help of the server, which cannot read it.
// PDF.js draws PDFs. Mails, texts and office files appear as plain text, without their layout.
const vaultView = (() => {
  const MOST = 200000, UNPACKED = 50 * 1024 * 1024;
  const all = (node, name) => [...node.getElementsByTagNameNS("*", name)];
  const binary = data => { let text = ""; for (let i = 0; i < data.length; i += 32768) text += String.fromCharCode(...data.subarray(i, i + 32768)); return text; };
  const unbinary = text => Uint8Array.from(text, c => c.charCodeAt(0));
  function decode(data, charset = "") {
    if (charset) try { return new TextDecoder(charset).decode(data); } catch { /* An unknown name, so guess. */ }
    if (data[0] === 0xff && data[1] === 0xfe) return new TextDecoder("utf-16le").decode(data);
    if (data[0] === 0xfe && data[1] === 0xff) return new TextDecoder("utf-16be").decode(data);
    try { return new TextDecoder("utf-8", {fatal: true}).decode(data); } catch { return new TextDecoder("windows-1252").decode(data); }
  }

  // Mails

  const quoted = text => text.replace(/=\r?\n/g, "").replace(/=([0-9A-F]{2})/gi, (_, code) => String.fromCharCode(parseInt(code, 16)));
  const based = text => { try { return atob(text.replace(/[^A-Za-z0-9+/=]/g, "")); } catch { return ""; } };
  const words = text => decode(unbinary(text)).replace(/(=\?[^?]+\?[BQ]\?[^?]*\?=)\s+(?==\?)/gi, "$1")
    .replace(/=\?([^?*]+)[^?]*\?([BQ])\?([^?]*)\?=/gi, (_, charset, way, body) => decode(unbinary(/b/i.test(way) ? based(body) : quoted(body.replace(/_/g, " "))), charset));
function setting(value, name) {
    const found = new RegExp("\\b" + name + "(?:\\*0?)?\\*?=\\s*(?:\"([^\"]*)\"|([^;\\s]+))", "i").exec(value), text = found?.[1] || found?.[2] || "";
    // utf-8''Schl%C3%BCssel.pdf
    const coded = /^([\w-]+)'[^']*'(.*)$/.exec(text);
    return coded ? decode(unbinary(coded[2].replace(/%([0-9A-F]{2})/gi, (_, code) => String.fromCharCode(parseInt(code, 16)))), coded[1]) : text;
  }
  function mailPart(raw, found, depth = 0) {
    const cut = /\r?\n\r?\n/.exec(raw), head = (cut ? raw.slice(0, cut.index) : raw).replace(/\r?\n[ \t]+/g, " "), body = cut ? raw.slice(cut.index + cut[0].length) : "";
    const header = name => (new RegExp("^" + name + ":[ \\t]*(.*)$", "im").exec(head) || [])[1]?.trim() || "";
    const type = header("Content-Type") || "text/plain", file = setting(header("Content-Disposition"), "filename") || setting(type, "name");
    if (/^multipart\//i.test(type) && depth < 10) {
      const edge = "--" + setting(type, "boundary");
      if (edge !== "--") for (const part of ("\n" + body).split("\n" + edge).slice(1)) if (!part.startsWith("--")) mailPart(part.replace(/^[^\n]*\n/, ""), found, depth + 1);
    } else if (file || !/^text\//i.test(type)) found.files.push((/[^\x00-\xff]/.test(file) ? file : words(file)) || type.split(";")[0]);
    else {
      const way = header("Content-Transfer-Encoding").toLowerCase();
      const text = decode(unbinary(way === "base64" ? based(body) : way === "quoted-printable" ? quoted(body) : body), setting(type, "charset"));
      (/^text\/html/i.test(type) ? found.html : found.plain).push(text);
    }
    return header;
  }
  // A document of its own, in which nothing runs and nothing is loaded
  function bare(html) {
    const page = new DOMParser().parseFromString(html, "text/html");
    for (const node of page.querySelectorAll("script,style,head")) node.remove();
    for (const node of page.querySelectorAll("br,p,div,tr,li,h1,h2,h3")) node.append("\n");
    return page.body.textContent.replace(/[ \t\u00a0]+/g, " ").replace(/ ?\n ?/g, "\n");
  }
  function mail(data) {
    const found = {plain: [], html: [], files: []}, header = mailPart(binary(data), found);
    const lines = [["Absender", "From"], ["Empfänger", "To"], ["Datum", "Date"], ["Betreff", "Subject"]].map(([label, name]) => [label, words(header(name))]).filter(line => line[1]);
    if (found.files.length) lines.push(["Anhänge", found.files.join(", ")]);
    return lines.map(([label, value]) => tr(label) + ": " + value).join("\n") + "\n\n" + (found.plain.length ? found.plain : found.html.map(bare)).join("\n\n");
  }

  // Office files are ZIP archives with XML inside

  function contents(data) {
    const look = new DataView(data.buffer, data.byteOffset, data.length), files = new Map();
    let end = data.length - 22;
    while (end >= 0 && look.getUint32(end, true) !== 0x06054b50) end--;
    if (end < 0) throw Error("zip");
    let at = look.getUint32(end + 16, true);
    for (let n = look.getUint16(end + 10, true); n > 0 && look.getUint32(at, true) === 0x02014b50; n--) {
      const name = look.getUint16(at + 28, true);
      files.set(decode(data.subarray(at + 46, at + 46 + name)), {way: look.getUint16(at + 10, true), size: look.getUint32(at + 20, true), start: look.getUint32(at + 42, true)});
      at += 46 + name + look.getUint16(at + 30, true) + look.getUint16(at + 32, true);
    }
    return {names: [...files.keys()], async xml(name) {
      const file = files.get(name);
      if (!file) return null;
      const start = file.start + 30 + look.getUint16(file.start + 26, true) + look.getUint16(file.start + 28, true);
      let stream = new Blob([data.subarray(start, start + file.size)]).stream();
      if (file.way === 8) stream = stream.pipeThrough(new DecompressionStream("deflate-raw"));
      const pieces = [], source = stream.getReader();
      for (let size = 0, next; !(next = await source.read()).done; pieces.push(next.value))
        if ((size += next.value.length) > UNPACKED) { source.cancel(); throw Error("size"); }
      return new DOMParser().parseFromString(await new Blob(pieces).text(), "application/xml");
    }};
  }
  // The text of one paragraph, with its tabs and line breaks
  function flat(node) {
    let text = "";
    for (const child of node.childNodes) {
      const name = child.localName;
      if (child.nodeType === 3) text += child.data;
      else if (name === "tab") text += "\t";
      else if (["br", "cr", "line-break"].includes(name)) text += "\n";
      else if (name === "s") text += " ".repeat(Math.min(100, Number(child.getAttribute("text:c")) || 1));
      else if (!["pPr", "rPr", "instrText", "delText", "annotation", "Fallback"].includes(name)) text += flat(child);
    }
    return text;
  }
  const outer = (node, names) => { for (let up = node.parentNode; up; up = up.parentNode) if (names.includes(up.localName)) return true; return false; };
  async function written(files) {
    const page = await files.xml("word/document.xml");
    return all(page, "p").filter(p => !outer(p, ["p"])).map(flat).join("\n");
  }
  async function opened(files) {
    const page = await files.xml("content.xml"), lines = [];
    for (const node of page.getElementsByTagNameNS("*", "*")) {
      if (node.localName === "table") lines.push("", node.getAttribute("table:name") || "");
      else if (node.localName === "table-row") lines.push([...node.children].map(cell => all(cell, "p").map(flat).join(" ") + "\t".repeat(Math.min(20, Number(cell.getAttribute("table:number-columns-repeated")) || 1))).join("").trimEnd());
      else if (["p", "h"].includes(node.localName) && !outer(node, ["table-row", "p", "h", "annotation"])) lines.push(flat(node));
    }
    return lines.join("\n");
  }
  async function counted(files) {
    const shared = all(await files.xml("xl/sharedStrings.xml") || document, "si").map(si => all(si, "t").filter(t => t.parentNode.localName !== "rPh").map(t => t.textContent).join(""));
    const styles = await files.xml("xl/styles.xml") || document;
    // Dates are numbers that only their format gives away.
    const own = new Map(all(styles, "numFmt").map(f => [Number(f.getAttribute("numFmtId")), /[dy]/i.test(f.getAttribute("formatCode").replace(/"[^"]*"|\[[^\]]*\]|\\./g, ""))]));
    const dates = all(all(styles, "cellXfs")[0] || document.createElement("i"), "xf").map(xf => Number(xf.getAttribute("numFmtId"))).map(id => own.get(id) ?? (id >= 14 && id <= 17 || id === 22));
    const late = all(await files.xml("xl/workbook.xml") || document, "workbookPr")[0]?.getAttribute("date1904");
    const value = cell => {
      const raw = all(cell, "v")[0]?.textContent ?? "", type = cell.getAttribute("t");
      if (type === "s") return shared[raw] ?? "";
      if (type === "inlineStr") return all(cell, "t").map(t => t.textContent).join("");
      if (type === "b") return raw === "1" ? "✓" : "–";
      if (!type || type === "n") {
        if (raw && dates[Number(cell.getAttribute("s"))]) return new Date((Number(raw) + (["1", "true"].includes(late) ? 1462 : 0) - 25569) * 86400000).toLocaleDateString(locale, {timeZone: "UTC"});
        return raw && Number(raw).toLocaleString(locale, {maximumFractionDigits: 10, useGrouping: false});
      }
      return raw;
    };
    const lines = [], sheets = files.names.filter(name => /^xl\/worksheets\/[^/]+\.xml$/.test(name)).sort((a, b) => a.localeCompare(b, "en", {numeric: true}));
    for (const name of sheets) {
      for (const row of all(await files.xml(name), "row")) lines.push(all(row, "c").map(value).join("\t").trimEnd());
      lines.push("");
    }
    return lines.join("\n");
  }

  const ways = {
    txt: decode, eml: mail,
    docx: data => written(contents(data)), xlsx: data => counted(contents(data)),
    odt: data => opened(contents(data)), ods: data => opened(contents(data)),
  };
  const text = async (kind, data) => (await ways[kind](data)).replace(/\r\n?/g, "\n").replace(/\n{3,}/g, "\n\n").trim().slice(0, MOST);

  // PDF.js is loaded only when there is a PDF to draw.
  let reader = null;
  function load() {
    reader ??= import("/static/pdfjs/pdf.js").then(library => {
      library.GlobalWorkerOptions.workerSrc = "/static/pdfjs/worker.js";
      return library;
    });
    reader.catch(() => { reader = null; });
    return reader;
  }
  // The reader takes the bytes for itself. Without WebAssembly the rules of this page stay as strict as they are.
  const pdf = async data => (await load()).getDocument({data: data.slice(), useWasm: false, wasmUrl: "/static/pdfjs/", enableXfa: false, maxImageSize: 100e6, verbosity: 0});
  async function drawPage(page, width, height = Infinity) {
    const whole = page.getViewport({scale: 1}), viewport = page.getViewport({scale: Math.min(width / whole.width, height / whole.height)});
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(viewport.width));
    canvas.height = Math.max(1, Math.round(viewport.height));
    await page.render({canvas, viewport, background: "#fff"}).promise;
    return canvas;
  }
  // A small sheet of paper with the beginning of the text
  function drawText(content) {
    const canvas = document.createElement("canvas"), pen = canvas.getContext("2d");
    canvas.width = 480;
    canvas.height = 340;
    pen.fillStyle = "#fff";
    pen.fillRect(0, 0, 480, 340);
    pen.fillStyle = "#222";
    pen.font = "15px system-ui, sans-serif";
    // Below the box for picking an entry
    let y = 84;
    for (const line of content.split("\n")) {
      let rest = line.replace(/\t/g, "    ").slice(0, 1000);
      do {
        let size = Math.min(rest.length, 90);
        while (size > 1 && pen.measureText(rest.slice(0, size)).width > 424) size--;
        const space = size < rest.length ? rest.lastIndexOf(" ", size) : -1;
        if (space > 0) size = space;
        pen.fillText(rest.slice(0, size), 28, y);
        rest = rest.slice(size).trimStart();
        y += 21;
      } while (rest && y < 345);
      if (y >= 345) break;
    }
    return canvas;
  }
  return {load, pdf, drawPage, drawText, text, hasText: kind => Object.hasOwn(ways, kind)};
})();
