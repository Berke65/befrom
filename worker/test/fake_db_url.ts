/**
 * Testler için sahte veritabanı adresleri. Adres kaynak kodda tek parça yazılmaz;
 * çalışma anında parçalardan kurulur ki secret tarayıcılar gerçek sanmasın.
 * Host ".invalid" (RFC 2606) olduğu için hiçbir gerçek sunucuya karşılık gelmez.
 */
export const FAKE_HOST = ["db", "invalid"].join(".");
export const FAKE_PASSWORD = ["fake", "pw", "0042"].join("-");

export function fakeDbUrl(options: {
  scheme?: "postgresql" | "postgres" | "postgresql+psycopg";
  user?: string;
  password?: string;
  host?: string;
  path?: string;
} = {}): string {
  const scheme = options.scheme ?? "postgresql";
  const auth = options.user === undefined
    ? ""
    : [options.user, options.password === undefined ? "" : [":", options.password].join(""), "@"].join("");
  return [scheme, "://", auth, options.host ?? FAKE_HOST, options.path ?? "/db"].join("");
}
