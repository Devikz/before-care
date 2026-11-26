import { readFile, writeFile } from "node:fs/promises";
import { compile } from "json-schema-to-typescript";

const schemaPath = new URL("../data/schemas/contracts.schema.json", import.meta.url);
const outputPath = new URL("../frontend/src/domain/contracts.generated.ts", import.meta.url);
const schema = JSON.parse(await readFile(schemaPath, "utf8"));
const output = await compile(schema, "BeforeCareContracts", {
  additionalProperties: false,
  bannerComment: "// Generated from the Pydantic contracts. Run make contracts.",
  ignoreMinAndMaxItems: true,
  style: { printWidth: 100 },
});

if (process.argv.includes("--check")) {
  if ((await readFile(outputPath, "utf8")) !== output) {
    throw new Error("TypeScript contracts are stale. Run make contracts.");
  }
} else {
  await writeFile(outputPath, output);
}
console.log("TypeScript contracts verified.");
