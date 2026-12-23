// The only way the reader and the worker reach a database (#620). A hosted connection must name one known project
// three times over (Data API URL, host or tenant, login) and verify the server against the supplied CA.
import { X509Certificate } from "node:crypto";
import targets from "./targets.json" with { type: "json" };

const loopback = new Set(["127.0.0.1", "localhost"]);

export function targetFor(apiUrl) {
  return Object.keys(targets).find((name) => apiUrl === `https://${targets[name].ref}.supabase.co`) ?? null;
}

/** pg's connection settings, or an error whose message holds no part of the URL. */
export function databaseConnection({ role, dsn, ca, apiUrl, expected, now = Date.now() }) {
  const refuse = (reason) => { throw Error(`invalid ${role} connection: ${reason}`); };
  if (!dsn || !URL.canParse(dsn) || !apiUrl || !URL.canParse(apiUrl)) refuse("missing or malformed URL");
  const url = new URL(dsn);
  // The local verifier: a loopback database behind a loopback Data API, and never when a hosted target is named.
  if (!expected && loopback.has(url.hostname) && loopback.has(new URL(apiUrl).hostname)) return { connectionString: dsn };

  const name = targetFor(apiUrl);
  if (!name) refuse("unknown Data API project");
  if (expected && expected !== name) refuse(`the Data API project is not ${expected}'s`);
  const { ref, region, logins } = targets[name];
  if (!["postgres:", "postgresql:"].includes(url.protocol) || url.port !== "5432" || !url.password || url.search || url.hash) {
    refuse("expected a session connection on port 5432 with a password and no options");
  }
  const user = decodeURIComponent(url.username);
  const direct = url.hostname === `db.${ref}.supabase.co`;
  const pooled = new RegExp(`^aws-\\d+-${region}\\.pooler\\.supabase\\.com$`).test(url.hostname);
  if (!direct && !pooled) refuse(`the host is not ${name}'s`);
  const login = direct ? user : user.endsWith(`.${ref}`) ? user.slice(0, -ref.length - 1) : null;
  if (!login || !(logins ? login === logins[role] : /^calls[a-z0-9]*_[a-z0-9_]+$/.test(login))) {
    refuse(`the login is not ${name}'s ${role}`);
  }
  return { connectionString: dsn, ssl: { ca: certificateAuthority(ca, now, refuse), rejectUnauthorized: true } };
}

function certificateAuthority(pem, now, refuse) {
  const blocks = pem?.match(/-----BEGIN CERTIFICATE-----[\s\S]+?-----END CERTIFICATE-----/g);
  if (!blocks) refuse("missing CA certificate");
  for (const block of blocks) {
    let certificate;
    try {
      certificate = new X509Certificate(block);
    } catch {
      refuse("unreadable CA certificate");
    }
    if (!certificate.ca) refuse("the certificate is not a CA");
    if (Date.parse(certificate.validTo) <= now || Date.parse(certificate.validFrom) > now) refuse("the CA certificate is out of date");
  }
  return pem;
}
