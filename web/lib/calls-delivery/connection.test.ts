// The reader and the worker reach one named project each, over verified TLS (#620). The certificates are throwaway public
// ones made for this test; their keys were never kept.
import { describe, expect, it } from "vitest";
import { databaseConnection } from "./connection.mjs";
import targets from "./targets.json";

const CA = `-----BEGIN CERTIFICATE-----
MIIBjTCCATOgAwIBAgIUfmeoFEWJYrakWl1Y4v3SYvu7NhMwCgYIKoZIzj0EAwIw
GzEZMBcGA1UEAwwQY2FsbHM2MjAgdGVzdCBDQTAgFw0yNjEyMjMwNjEwMDRaGA8y
MTI2MTEyOTA2MTAwNFowGzEZMBcGA1UEAwwQY2FsbHM2MjAgdGVzdCBDQTBZMBMG
ByqGSM49AgEGCCqGSM49AwEHA0IABIds/gSpXz4D1DmglgQr09n5V+sAFO4YUEix
CUmy25ts6lyMQIjDmk+ul79HoDsvEVZiyAd3K6RYg42hm1sa6XijUzBRMB0GA1Ud
DgQWBBQWfT0pnj04wQpw/g1zApFHYHdU+DAfBgNVHSMEGDAWgBQWfT0pnj04wQpw
/g1zApFHYHdU+DAPBgNVHRMBAf8EBTADAQH/MAoGCCqGSM49BAMCA0gAMEUCIQCT
P/2pwRFO4g4M6FcR8ru0MmX0ww7wbuROHpBEi2+RvgIgJWMn8VUm2yZLfSpxNKbc
vvyJzv8pJSsjPjwEBeq6HnA=
-----END CERTIFICATE-----`;
const LEAF = `-----BEGIN CERTIFICATE-----
MIIBjTCCATSgAwIBAgIUArxxvtZqNiAa4S4WYzAQbJOY4J4wCgYIKoZIzj0EAwIw
HTEbMBkGA1UEAwwSY2FsbHM2MjAgdGVzdCBsZWFmMCAXDTI2MTIyMzA2MTAwNFoY
DzIxMjYxMTI5MDYxMDA0WjAdMRswGQYDVQQDDBJjYWxsczYyMCB0ZXN0IGxlYWYw
WTATBgcqhkjOPQIBBggqhkjOPQMBBwNCAASSFyRONmwOqD8/R1usANrLHEskzu9m
jzgQcMalPDoM2xJzVViLtBUf0uAShbChgWpQ2CEKUEg2g6IOSgh6W51Co1AwTjAd
BgNVHQ4EFgQU87/Yr7SS1K2jB+w28AHJLyDHwmIwHwYDVR0jBBgwFoAU87/Yr7SS
1K2jB+w28AHJLyDHwmIwDAYDVR0TAQH/BAIwADAKBggqhkjOPQQDAgNHADBEAiBp
TPYSlaibS7Tb0+RFX6IrlLSK8f9wMQ9/HJovBIoIzgIgezbj9azbS8QkmJt9c+1L
QbKTmnojh0sJucBm4xNnJ50=
-----END CERTIFICATE-----`;
const dev = targets.dev.ref;
const production = targets.production.ref;
const api = (ref: string) => `https://${ref}.supabase.co`;
const pool = "aws-0-ap-south-1.pooler.supabase.com:5432/postgres";
const good = {
  role: "worker" as const, dsn: `postgresql://calls620_worker.${production}:pw@${pool}`, ca: CA,
  apiUrl: api(production), expected: "production",
};

describe("databaseConnection", () => {
  it("accepts each target's own worker and reader, and always verifies the server", () => {
    expect(databaseConnection(good)).toEqual({ connectionString: good.dsn, ssl: { ca: CA, rejectUnauthorized: true } });
    expect(databaseConnection({ ...good, role: "reader", dsn: `postgresql://calls620_reader:pw@db.${production}.supabase.co:5432/postgres` }).ssl).toBeDefined();
    expect(databaseConnection({ ...good, dsn: `postgresql://calls620_worker.${dev}:pw@${pool}`, apiUrl: api(dev), expected: "dev" }).ssl).toBeDefined();
    expect(databaseConnection({ ...good, role: "reader", dsn: `postgresql://calls620_reader.${dev}:pw@${pool}`, apiUrl: api(dev), expected: "dev" }).ssl).toBeDefined();
  });

  it.each([
    ["the reader's login in the worker", "worker", "calls620_reader"],
    ["the worker's login in the reader", "reader", "calls620_worker"],
    ["another Calls login", "worker", "calls_preview_worker"],
  ] as const)("refuses %s on dev", (_label, role, login) => {
    const dsn = `postgresql://${login}.${dev}:pw@${pool}`;
    expect(() => databaseConnection({ ...good, role, dsn, apiUrl: api(dev), expected: "dev" })).toThrow(`the login is not dev's ${role}`);
  });

  it.each([
    ["dev's Data API with production expected", { apiUrl: api(dev) }],
    ["production's Data API with dev expected", { expected: "dev" }],
    ["an unknown target", { expected: "staging" }],
    ["an unknown project", { apiUrl: "https://aaaaaaaaaaaaaaaaaaaa.supabase.co" }],
    ["dev's login on production", { dsn: `postgresql://calls620_worker.${dev}:pw@${pool}` }],
    ["dev's direct host on production", { dsn: `postgresql://calls620_worker:pw@db.${dev}.supabase.co:5432/postgres` }],
    ["the reader's login in the worker", { dsn: `postgresql://calls620_reader.${production}:pw@${pool}` }],
    ["the job login", { dsn: `postgresql://job_writer.${production}:pw@${pool}` }],
    ["an admin login", { dsn: `postgresql://postgres.${production}:pw@${pool}` }],
    ["another host", { dsn: `postgresql://calls620_worker.${production}:pw@example.com:5432/postgres` }],
    ["a host that only ends like the pooler", { dsn: `postgresql://calls620_worker.${production}:pw@aws-0-ap-south-1.pooler.supabase.com.example.com:5432/postgres` }],
    ["another region's pooler", { dsn: `postgresql://calls620_worker.${production}:pw@aws-0-us-east-1.pooler.supabase.com:5432/postgres` }],
    ["the transaction pooler", { dsn: good.dsn.replace("5432", "6543") }],
    ["an option that turns verification off", { dsn: `${good.dsn}?sslmode=no-verify` }],
    ["no password", { dsn: good.dsn.replace(":pw@", "@") }],
    ["no certificate", { ca: undefined }],
    ["text that isn't a certificate", { ca: "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----" }],
    ["a certificate that isn't a CA", { ca: LEAF }],
    ["an expired CA", { now: Date.parse("2199-01-01") }],
    ["a loopback database while a hosted target is named", { dsn: "postgresql://calls_worker_test@127.0.0.1:5432/x", apiUrl: "http://127.0.0.1:1" }],
    ["a loopback Data API in front of a hosted database", { apiUrl: "http://127.0.0.1:1", expected: undefined }],
    ["a missing URL", { dsn: undefined }],
  ])("refuses %s", (_label, change) => {
    expect(() => databaseConnection({ ...good, ...change })).toThrow(/^invalid worker connection/);
  });

  it("never puts the connection URL in its error", () => {
    const secret = "a-password-nobody-should-see";
    const dsn = new URL("postgresql://x@example.com:5432/postgres");
    dsn.password = secret;
    try {
      databaseConnection({ ...good, dsn: dsn.href });
      expect.unreachable();
    } catch (error) {
      expect(String(error)).not.toContain(secret);
    }
  });

  it("leaves the local verifier's loopback pair alone", () => {
    const dsn = "postgresql://calls_reader_test@127.0.0.1:44620/calls620";
    expect(databaseConnection({ role: "reader", dsn, ca: undefined, apiUrl: "http://127.0.0.1:44722" })).toEqual({ connectionString: dsn });
  });
});
