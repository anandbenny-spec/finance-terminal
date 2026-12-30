// The message encryption against RFC 8291's worked example (section 5 and appendix A), and the sender's signature and answers.
import { createECDH, createPublicKey, generateKeyPairSync, verify } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { authorization, encrypt, send, signingKey } from "./push.mjs";

const RFC = {
  plaintext: "When I grow up, I want to be a watermelon",
  senderPrivate: "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw",
  devicePublic: "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
  auth: "BTBZMqHH6r4Tts7J_aSIgg",
  salt: "DGv6ra1nlYgDCS1FRnbzlw",
  body:
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_" +
    "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN",
};

const pem = () => generateKeyPairSync("ec", { namedCurve: "prime256v1" }).privateKey.export({ type: "sec1", format: "pem" }) as string;
const phone = () => ({ endpoint: "https://fcm.googleapis.com/fcm/send/abc", p256dh: createECDH("prime256v1").generateKeys("base64url"), auth: RFC.auth });

describe("encrypt", () => {
  it("gives RFC 8291's example, byte for byte", () => {
    const sender = createECDH("prime256v1");
    sender.setPrivateKey(Buffer.from(RFC.senderPrivate, "base64url"));
    const body = encrypt(RFC.plaintext, { p256dh: RFC.devicePublic, auth: RFC.auth }, { sender, salt: Buffer.from(RFC.salt, "base64url") });
    expect(body.toString("base64url")).toBe(RFC.body);
  });

  it("uses a fresh key and salt for every message, and refuses one too long to deliver", () => {
    const device = phone();
    expect(encrypt("x", device).equals(encrypt("x", device))).toBe(false);
    expect(encrypt("x".repeat(3993), device).length).toBe(4096);
    expect(() => encrypt("x".repeat(3994), device)).toThrow("too long");
  });
});

describe("the sender's signature", () => {
  it("is a token for the push service's origin that verifies with the published key", () => {
    const signer = signingKey(pem());
    const header = authorization("https://web.push.apple.com/abc", signer, "https://example.test", 1_000_000_000_000);
    const [, token, key] = /^vapid t=([^,]+), k=(.+)$/.exec(header)!;
    expect(key).toBe(signer.publicKey);
    expect(key).toMatch(/^[A-Za-z0-9_-]{87}$/);
    const [head, claims, signature] = token.split(".");
    expect(JSON.parse(Buffer.from(claims, "base64url").toString())).toEqual({ aud: "https://web.push.apple.com", exp: 1_000_043_200, sub: "https://example.test" });
    const ok = verify("sha256", Buffer.from(`${head}.${claims}`), { key: createPublicKey(signer.key), dsaEncoding: "ieee-p1363" }, Buffer.from(signature, "base64url"));
    expect(ok).toBe(true);
  });

  it("refuses a key that isn't P-256", () => {
    const other = generateKeyPairSync("ec", { namedCurve: "secp384r1" }).privateKey.export({ type: "sec1", format: "pem" }) as string;
    expect(() => signingKey(other)).toThrow("P-256");
  });
});

describe("send", () => {
  const signer = signingKey(pem());
  it.each([
    [201, "sent"],
    [404, "gone"],
    [410, "gone"],
    [429, "failed"],
    [500, "failed"],
  ])("reads a %i as %s", async (status, state) => {
    const fetcher = vi.fn().mockResolvedValue(new Response(null, { status }));
    expect(await send({ title: "t" }, phone(), signer, "https://example.test", fetcher)).toBe(state);
    const [, init] = fetcher.mock.calls[0];
    expect(init.redirect).toBe("error");
    expect(init.headers["Content-Encoding"]).toBe("aes128gcm");
  });

  it("reads an unreachable service as failed", async () => {
    expect(await send({ title: "t" }, phone(), signer, "https://example.test", vi.fn().mockRejectedValue(new Error("down")))).toBe("failed");
  });
});
