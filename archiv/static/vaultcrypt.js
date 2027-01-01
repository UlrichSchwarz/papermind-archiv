"use strict";
// The encryption of the vault. Only functions of the browser itself, no library and no server.
// One random key opens the vault. It is stored twice: locked with the password and with the recovery key.
// Each entry is one encrypted text. It holds the title, the notes and a key of its own for each file.
const vaultCrypt = (() => {
  const ROUNDS = 1000000, PIECE = 4 * 1024 * 1024, TAG = 16, NONCE = 12;
  // Without letters that look like digits
  const LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
  const bytes = text => new TextEncoder().encode(text);
  const random = size => crypto.getRandomValues(new Uint8Array(size));
  const hex = data => [...new Uint8Array(data)].map(b => b.toString(16).padStart(2, "0")).join("");
  const name = () => hex(random(16));
  function encode(data) {
    let text = "";
    for (let i = 0; i < data.length; i += 32768) text += String.fromCharCode(...data.subarray(i, i + 32768));
    return btoa(text);
  }
  const decode = text => Uint8Array.from(atob(text), c => c.charCodeAt(0));
  const aes = (raw, extractable = false) => crypto.subtle.importKey("raw", raw, "AES-GCM", extractable, ["encrypt", "decrypt"]);
  // The purpose is part of the proof. Nobody can pass one encrypted text off as another.
  async function seal(key, data, purpose) {
    const iv = random(NONCE);
    const out = new Uint8Array(await crypto.subtle.encrypt({name: "AES-GCM", iv, additionalData: bytes(purpose)}, key, data));
    const all = new Uint8Array(NONCE + out.length);
    all.set(iv);
    all.set(out, NONCE);
    return encode(all);
  }
  async function open(key, text, purpose) {
    const all = decode(text);
    return new Uint8Array(await crypto.subtle.decrypt({name: "AES-GCM", iv: all.subarray(0, NONCE), additionalData: bytes(purpose)}, key, all.subarray(NONCE)));
  }

  async function fromPassword(password, salt, rounds) {
    const base = await crypto.subtle.importKey("raw", bytes(password.normalize("NFC")), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({name: "PBKDF2", hash: "SHA-256", salt: decode(salt), iterations: rounds}, base, {name: "AES-GCM", length: 256}, false, ["encrypt", "decrypt"]);
  }
  // The recovery key is random and long, so it needs no salt and no slow rounds.
  async function fromRecovery(written) {
    const base = await crypto.subtle.importKey("raw", bytes(tidy(written)), "HKDF", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({name: "HKDF", hash: "SHA-256", salt: new Uint8Array(), info: bytes("papermind-vault-recovery")}, base, {name: "AES-GCM", length: 256}, false, ["encrypt", "decrypt"]);
  }
  const tidy = written => written.toUpperCase().replace(/O/g, "0").replace(/[IL]/g, "1").replace(/[^0-9A-Z]/g, "");
  // 32 characters with 5 bits each
  const recoveryKey = () => [...random(32)].map(b => LETTERS[b & 31]).join("").match(/.{4}/g).join("-");

  async function lockPassword(raw, password) {
    const salt = encode(random(16));
    return {salt, rounds: ROUNDS, password: await seal(await fromPassword(password, salt, ROUNDS), raw, "vault-password")};
  }
  const lockRecovery = async (raw, written) => seal(await fromRecovery(written), raw, "vault-recovery");
  async function unlock(keys, {password, recovery}) {
    return password !== undefined
      ? open(await fromPassword(password, keys.salt, keys.rounds), keys.password, "vault-password")
      : open(await fromRecovery(recovery), keys.recovery, "vault-recovery");
  }

  const purpose = (id, revision) => "entry|" + id + "|" + revision;
  const sealEntry = (key, id, revision, content) => seal(key, bytes(JSON.stringify(content)), purpose(id, revision));
  const openEntry = async (key, id, revision, body) => JSON.parse(new TextDecoder().decode(await open(key, body, purpose(id, revision))));

  // A file has a key that is used for nothing else, so its pieces can simply be counted.
  // Number, place and end are part of the proof: pieces cannot be swapped, repeated or cut off.
  const piece = (id, i, last) => {
    const iv = new Uint8Array(NONCE);
    new DataView(iv.buffer).setUint32(8, i);
    return {name: "AES-GCM", iv, additionalData: bytes("file|" + id + "|" + i + "|" + (last ? "last" : "more"))};
  };
  const sealedSize = size => size + Math.ceil(size / PIECE) * TAG;
  async function sealFile(id, data, send) {
    const raw = random(32), key = await aes(raw), count = Math.ceil(data.length / PIECE);
    for (let i = 0; i < count; i++) {
      const part = await crypto.subtle.encrypt(piece(id, i, i === count - 1), key, data.subarray(i * PIECE, (i + 1) * PIECE));
      await send(i * (PIECE + TAG), part, (i + 1) / count);
    }
    return encode(raw);
  }
  async function openFile(id, raw, sealed) {
    const key = await aes(decode(raw)), step = PIECE + TAG, count = Math.ceil(sealed.length / step);
    const data = new Uint8Array(sealed.length - count * TAG);
    for (let i = 0; i < count; i++)
      data.set(new Uint8Array(await crypto.subtle.decrypt(piece(id, i, i === count - 1), key, sealed.subarray(i * step, (i + 1) * step))), i * PIECE);
    return data;
  }
  const sha = async data => hex(await crypto.subtle.digest("SHA-256", data));
  return {random, name, aes, tidy, recoveryKey, lockPassword, lockRecovery, unlock, sealEntry, openEntry, sealedSize, sealFile, openFile, sha};
})();
