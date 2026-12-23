export type CallsTarget = "dev" | "production";
export function targetFor(apiUrl: string | undefined): CallsTarget | null;
export function databaseConnection(settings: {
  role: "reader" | "worker";
  dsn: string | undefined;
  ca: string | undefined;
  apiUrl: string | undefined;
  expected?: string;
  now?: number;
}): { connectionString: string; ssl?: { ca: string; rejectUnauthorized: true } };
