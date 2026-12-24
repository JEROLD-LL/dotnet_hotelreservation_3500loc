// Parse Mermaid sources with Mermaid's real grammars (vendored mermaid-parser-bundle 0.2.0,
// MIT, the version @legacyleap/fsd-plugin pinned). Runs under Node >= 20 or Bun.
//
// stdin:  JSON array of Mermaid source strings
// stdout: JSON array of {valid: true, type} | {valid: false, message}, in the same order
import { parse } from "./mermaid-parser-bundle.mjs"

const chunks = []
for await (const chunk of process.stdin) chunks.push(chunk)
const sources = JSON.parse(Buffer.concat(chunks).toString("utf8") || "[]")
const results = []
for (const code of sources) {
  try {
    const result = await parse(String(code))
    results.push({ valid: true, type: result.type })
  } catch (error) {
    results.push({ valid: false, message: error instanceof Error ? error.message : String(error) })
  }
}
process.stdout.write(JSON.stringify(results))
