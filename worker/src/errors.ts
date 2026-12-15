const STEP_KEY = "befromStep";
const CODE_ALPHABET = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ";

/** Hatayı adım adıyla işaretleyip aynen yeniden fırlatır; en içteki adım adı korunur. */
export async function withStep<T>(step: string, work: () => Promise<T>): Promise<T> {
  try {
    return await work();
  } catch (error) {
    throw tagStep(error, step);
  }
}

export function tagStep(error: unknown, step: string): unknown {
  if (!(error instanceof Error)) {
    const wrapped = new Error(String(error));
    Object.defineProperty(wrapped, STEP_KEY, { value: step, configurable: true });
    return wrapped;
  }
  if (stepOf(error) === null) {
    try {
      Object.defineProperty(error, STEP_KEY, { value: step, configurable: true });
    } catch {
      // Dondurulmuş hata nesnesi: adım adı olmadan devam eder.
    }
  }
  return error;
}

export function stepOf(error: unknown): string | null {
  if (!error || typeof error !== "object") return null;
  const step = (error as Record<string, unknown>)[STEP_KEY];
  return typeof step === "string" ? step : null;
}

/** Cloudflare Logs'ta aranabilen kısa kod: E-XXXXXX. */
export function errorCode(fill: (bytes: Uint8Array) => void = (bytes) => crypto.getRandomValues(bytes)): string {
  const bytes = new Uint8Array(6);
  fill(bytes);
  let code = "";
  for (const byte of bytes) code += CODE_ALPHABET[byte % CODE_ALPHABET.length];
  return `E-${code}`;
}

/** Postgres SQLSTATE kodu (ör. 42P01); hatanın kendisinde ya da cause zincirinde aranır. */
export function pgCodeOf(error: unknown): string | null {
  let current: unknown = error;
  for (let depth = 0; depth < 4 && current && typeof current === "object"; depth += 1) {
    const code = (current as Record<string, unknown>).code;
    if (typeof code === "string" && /^[0-9A-Z]{5}$/.test(code)) return code;
    current = (current as Record<string, unknown>).cause;
  }
  return null;
}

/** Ortam değişkenlerindeki gizli değerler; loga yazılmadan önce metinden silinir. */
export function secretValues(values: (string | undefined)[]): string[] {
  const secrets: string[] = [];
  for (const raw of values) {
    const value = (raw ?? "").trim();
    if (value.length < 4) continue;
    secrets.push(value);
    const password = /:\/\/[^:/@\s]+:([^@\s]+)@/.exec(value);
    if (password && password[1].length >= 4) secrets.push(password[1]);
  }
  return secrets.sort((a, b) => b.length - a.length);
}

export function redact(text: string, secrets: string[] = []): string {
  let hidden = text;
  for (const secret of secrets) hidden = hidden.split(secret).join("***");
  return hidden
    .replace(/\(connection string:[^)]*\)/gi, "(connection string: ***)")
    .replace(/postgres(?:ql)?(?:\+[a-z0-9]+)?:\/\/\S+/gi, "postgresql://***")
    .replace(/:\/\/[^\s/:@]+:[^\s/@]+@/g, "://***@")
    .replace(/bot\d+:[A-Za-z0-9_-]+/g, "bot***")
    .replace(/\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}/g, "***")
    .replace(/\bgithub_pat_[A-Za-z0-9_]{20,}/g, "***")
    .replace(/\bBearer\s+[^\s"']+/gi, "Bearer ***");
}

export function publicError(
  error: unknown,
  secrets: string[] = [],
): { message: string; stack?: string } {
  const message = error instanceof Error ? error.message : String(error);
  const stack = error instanceof Error ? error.stack : undefined;
  return {
    message: redact(message, secrets),
    stack: stack ? redact(stack, secrets) : undefined,
  };
}

export function logError(input: {
  code: string;
  step: string;
  error: unknown;
  updateId?: unknown;
  secrets?: string[];
}): void {
  const reported = publicError(input.error, input.secrets);
  console.error(JSON.stringify({
    level: "error",
    code: input.code,
    step: input.step,
    update_id: input.updateId ?? null,
    message: reported.message,
    pg_code: pgCodeOf(input.error),
    stack: reported.stack,
  }));
}
