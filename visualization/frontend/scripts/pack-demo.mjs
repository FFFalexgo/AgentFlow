import { readFile, writeFile } from "node:fs/promises"
import { resolve, dirname } from "node:path"

const output = resolve("dist-demo")
let html = (await readFile(resolve(output, "index.html"), "utf8")).replace(/\r/g, "")
await writeFile(resolve(output, "index.html"), html)
const script = html.match(/<script[^>]*src="([^"]+)"[^>]*><\/script>/)
const style = html.match(/<link[^>]*href="([^"]+\.css)"[^>]*>/)
if (!script || !style)
  throw new Error("Expected one bundled script and stylesheet")
const scriptText = await readFile(resolve(output, script[1]), "utf8")
const stylePath = resolve(output, style[1])
let css = await readFile(stylePath, "utf8")
for (const match of [...css.matchAll(/url\((?:["']?)([^)"']+)(?:["']?)\)/g)]) {
  const path = match[1]
  if (path.startsWith("data:") || path.startsWith("#")) continue
  const bytes = await readFile(resolve(dirname(stylePath), path))
  const mime = path.endsWith(".woff2")
    ? "font/woff2"
    : "application/octet-stream"
  css = css.replace(
    match[0],
    `url(data:${mime};base64,${bytes.toString("base64")})`
  )
}
html = html.replace(
  script[0],
  () =>
    `<script type="module">${scriptText.replace(/<\/script/gi, "<\\/script")}</script>`
)
html = html.replace(style[0], () => `<style>${css}</style>`)
await writeFile(resolve(output, "paystub-demo.html"), html)
console.log(
  "Created dist-demo/paystub-demo.html with embedded graph, policies, styles, scripts, and fonts."
)
