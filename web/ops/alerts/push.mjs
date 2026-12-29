// Web Push with Node's own crypto, no dependency: the message encryption of RFC 8291 (aes128gcm, RFC 8188) and the sender's
// signature of RFC 8292 (VAPID). push.test.ts checks the encryption against RFC 8291's worked example.
import { createCipheriv, createECDH, createPrivateKey, hkdfSync, randomBytes, sign } from "node:crypto";

const RECORD_SIZE = 4096;
/** The most a message may hold: push services accept a 4,096-byte body, less the header (86), the tag (16) and the padding mark. */
export const MAX_PLAINTEXT = 3993;
const hkdf = (secret, salt, info, length) => Buffer.from(hkdfSync("sha256", secret, salt, info, length));

/** The request body for one device. `sender` and `salt` are fresh for every message; only the test passes its own. */
export function encrypt(text, device, { sender = createECDH("prime256v1"), salt = randomBytes(16) } = {}) {
  const plain = Buffer.from(text);
  if (plain.length > MAX_PLAINTEXT) throw Error("message too long");
  let senderPublic;
  try {
    senderPublic = sender.getPublicKey();
  } catch {
    senderPublic = sender.generateKeys();
  }
  const devicePublic = Buffer.from(device.p256dh, "base64url");
  const shared = sender.computeSecret(devicePublic);
  const info = Buffer.concat([Buffer.from("WebPush: info\0"), devicePublic, senderPublic]);
  const ikm = hkdf(shared, Buffer.from(device.auth, "base64url"), info, 32);
  const key = hkdf(ikm, salt, "Content-Encoding: aes128gcm\0", 16);
  const nonce = hkdf(ikm, salt, "Content-Encoding: nonce\0", 12);
  const cipher = createCipheriv("aes-128-gcm", key, nonce);
  const sealed = Buffer.concat([cipher.update(Buffer.concat([plain, Buffer.from([2])])), cipher.final(), cipher.getAuthTag()]);
  const size = Buffer.alloc(4);
  size.writeUInt32BE(RECORD_SIZE);
  return Buffer.concat([salt, size, Buffer.from([senderPublic.length]), senderPublic, sealed]);
}

/** The signing key from the secret's PEM text, with its public half as browsers take it (65 bytes, base64url). */
export function signingKey(pem) {
  const key = createPrivateKey(pem);
  const { crv, x, y } = key.export({ format: "jwk" });
  if (crv !== "P-256") throw Error("the signing key must be a P-256 key");
  return { key, publicKey: Buffer.concat([Buffer.from([4]), Buffer.from(x, "base64url"), Buffer.from(y, "base64url")]).toString("base64url") };
}

export function authorization(endpoint, { key, publicKey }, subject, now = Date.now()) {
  const part = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const unsigned = `${part({ typ: "JWT", alg: "ES256" })}.${part({ aud: new URL(endpoint).origin, exp: Math.floor(now / 1000) + 12 * 3600, sub: subject })}`;
  const signature = sign("sha256", Buffer.from(unsigned), { key, dsaEncoding: "ieee-p1363" }).toString("base64url");
  return `vapid t=${unsigned}.${signature}, k=${publicKey}`;
}

/** Sends one message to one device: "sent", "gone" (the phone no longer takes messages) or "failed". */
export async function send(message, device, signer, subject, fetcher = fetch) {
  try {
    const response = await fetcher(device.endpoint, {
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(20_000),
      headers: {
        Authorization: authorization(device.endpoint, signer, subject),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        TTL: "86400",
        Urgency: "high",
      },
      body: encrypt(JSON.stringify(message), device),
    });
    if (response.ok) return "sent";
    return response.status === 404 || response.status === 410 ? "gone" : "failed";
  } catch {
    return "failed";
  }
}
