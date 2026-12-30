"use strict";
// The German text in the code is the key. /language.js brings LANGUAGE and CATALOG, both filled by the server.
const locale = {en: "en-GB", de: "de-DE", fr: "fr-FR", es: "es-ES", it: "it-IT"}[LANGUAGE];
function tr(key, ...values) {
  return (CATALOG[key] ?? key).replace(/\{(\d)\}/g, (all, i) => i in values ? values[i] : all);
}
// 2026-12-30 as a day in the chosen language. English names the month, so that nobody confuses it with the day.
const dayFormat = new Intl.DateTimeFormat(locale, {
  timeZone: "UTC", day: "2-digit", month: LANGUAGE === "en" ? "short" : "2-digit", year: "numeric",
});
function showDay(day) {
  const at = new Date(day + "T00:00:00Z");
  return Number.isFinite(at.getTime()) ? dayFormat.format(at) : day;
}
const trendStart = new Intl.DateTimeFormat(locale, {timeZone: "UTC", day: "2-digit", month: LANGUAGE === "en" ? "short" : "2-digit"});
// The server answers and stores its messages in German. Some contain a number or a name, others are joined.
const saidPatterns = Object.keys(CATALOG)
  .filter(key => /\{\d\}/.test(key) && (key.startsWith("S. ") || key.replace(/\{\d\}/g, "").trim().length > 7))
  .sort((a, b) => b.length - a.length)
  .map(key => [new RegExp("^" + key.split(/(\{\d\})/).map(part =>
    /^\{\d\}$/.test(part) ? "([^]+?)" : part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("") + "$"), key]);
function said(text) {
  if (typeof text !== "string" || LANGUAGE === "de") return text;
  const whole = saidWhole(text);
  if (whole !== null) return whole;
  for (const [cut, glue] of [[" · ", " · "], [/, (?=S\. \d)/, ", "], [/(?<=[.!?]) (?=[A-ZÄÖÜ„])/, " "]]) {
    const parts = text.split(cut);
    if (parts.length > 1) return parts.map(said).join(glue);
  }
  return text;
}
function saidWhole(text) {
  if (Object.hasOwn(CATALOG, text)) return CATALOG[text];
  for (const [pattern, key] of saidPatterns) {
    const found = pattern.exec(text);
    // A joined message must not disappear inside a value.
    if (found && !found.slice(1).some(value => value.includes(" · ") || value.includes(". ") || value.includes(", S. ")))
      return tr(key, ...found.slice(1).map(value => CATALOG[value] ?? value));
  }
  return null;
}
