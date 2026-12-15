import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import * as sqlModule from "../src/sql";

const SRC_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const RAW_SQL_PATTERN =
  /\b(?:SELECT\s+[\s\S]*?\s+FROM|INSERT\s+INTO|UPDATE\s+[a-z_]+\s+SET|DELETE\s+FROM)\b/i;

describe("SQL kataloğu ve kapsam", () => {
  it("keeps all Worker SQL inside src/sql.ts", () => {
    const files = readdirSync(SRC_DIR).filter((name) => name.endsWith(".ts") && name !== "sql.ts");
    const offenders: string[] = [];
    for (const file of files) {
      const content = readFileSync(join(SRC_DIR, file), "utf8");
      if (RAW_SQL_PATTERN.test(content)) {
        offenders.push(file);
      }
    }
    expect(offenders).toEqual([]);
  });

  it("includes every exported SQL constant and query builder in workerSqlCatalog()", () => {
    const catalogNames = new Set(sqlModule.workerSqlCatalog().map((entry) => entry.name));
    const missing: string[] = [];
    for (const [name, exported] of Object.entries(sqlModule)) {
      if (name === "workerSqlCatalog") continue;
      if (typeof exported === "string" || typeof exported === "function") {
        if (!catalogNames.has(name)) {
          missing.push(name);
        }
      }
    }
    expect(missing).toEqual([]);
  });

  it("matches $N placeholders with parameter counts in every catalog entry", () => {
    const catalog = sqlModule.workerSqlCatalog();
    expect(catalog.length).toBeGreaterThan(0);
    for (const entry of catalog) {
      expect(entry.query.text.trim().length).toBeGreaterThan(0);
      const matches = [...entry.query.text.matchAll(/\$(\d+)/g)].map((m) => Number(m[1]));
      const maxParam = matches.length === 0 ? 0 : Math.max(...matches);
      expect(maxParam, `${entry.name} placeholder count`).toBe(entry.query.values.length);
      for (let i = 1; i <= maxParam; i++) {
        expect(matches, `${entry.name} missing $${i}`).toContain(i);
      }
    }
  });
});
