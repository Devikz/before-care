import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";

const path = new URL("../tests/fixtures/contracts/golden.json", import.meta.url);
const fixture = JSON.parse(await readFile(path, "utf8"));
const document = fixture.SourceDocument;
const reference = fixture.ExtractionBatch.facts[0].provenance;
const normalized = document.original_text.replace(/\r\n?/g, "\n");
const quote = Array.from(normalized).slice(reference.char_start, reference.char_end).join("");
const digest = (value) => createHash("sha256").update(value, "utf8").digest("hex");

assert.equal(digest(document.original_text), document.original_sha256);
assert.equal(digest(normalized), reference.document.sha256);
assert.equal(quote, reference.quote);
assert.equal(digest(quote), reference.quote_sha256);
assert.notEqual(normalized.slice(reference.char_start, reference.char_end), reference.quote);
assert.equal(fixture.ExtractionBatch.facts[0].value.value, 7990);
console.log("Shared Unicode span, UTF-8 digests, and integer-basis-point fixture verified in Node.");
