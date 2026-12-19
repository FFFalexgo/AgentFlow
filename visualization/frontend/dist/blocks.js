const picker = document.querySelector("#registration")
const blocksRoot = document.querySelector("#blocks")
const errorRoot = document.querySelector("#error")

function element(tag, className, text) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (text !== undefined) node.textContent = text
  return node
}

async function request(path, body) {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`)
  return data
}

function inheritedInfoCount(block, blocks) {
  if (block.classification === "info") return 0
  const taskPath = block.section_covered.section_path
  return blocks.filter((candidate) => {
    const parentPath = candidate.section_covered.section_path
    return candidate.classification === "info" &&
      parentPath.length < taskPath.length &&
      parentPath.every((part, index) => part === taskPath[index])
  }).length
}

function renderBlock(block, blocks) {
  const info = block.classification === "info"
  const range = block.section_covered.line_range
  const wrapper = element("section", `block ${info ? "info" : "task"}`)
  const header = element("header", "block-header")
  const title = element("div", "block-title")
  const meta = element("div", "block-meta")

  title.append(
    element("span", "block-id", block.block_id),
    element("strong", "block-heading", block.section_covered.heading),
  )

  const inherited = inheritedInfoCount(block, blocks)
  if (inherited) {
    meta.append(element("span", "inherited", `${inherited} inherited info`))
  }
  meta.append(
    element("span", "block-kind", info ? "INFO" : "TASK"),
    element("span", "line-range", `L${range.start}–${range.end}`),
  )
  header.append(title, meta)

  const source = element("div", "source")
  const lines = block.text.split(/\r\n|\r|\n/)
  if (lines.at(-1) === "") lines.pop()
  lines.forEach((line, index) => {
    const row = element("div", "source-line")
    row.append(
      element("span", "line-number", String(range.start + index)),
      element("code", "", line || " "),
    )
    source.append(row)
  })
  wrapper.append(header, source)
  return wrapper
}

function renderRegistration(document) {
  const blocks = document.blocks
  documentTitle.textContent = document.title
  documentSource.textContent = document.source
  status.textContent = document.status
  blockCount.textContent = String(blocks.length)
  lineCount.textContent = String(
    blocks.at(-1)?.section_covered.line_range.end ?? 0,
  )
  blocksRoot.replaceChildren(...blocks.map((block) => renderBlock(block, blocks)))
  blocksRoot.setAttribute("aria-busy", "false")
  errorRoot.hidden = true
}

const documentTitle = document.querySelector("#policy-title")
const documentSource = document.querySelector("#policy-source")
const status = document.querySelector("#status")
const blockCount = document.querySelector("#block-count")
const lineCount = document.querySelector("#line-count")

async function loadRegistration(path) {
  blocksRoot.setAttribute("aria-busy", "true")
  try {
    renderRegistration(await request("/api/registration", { registration: path }))
  } catch (error) {
    blocksRoot.replaceChildren()
    errorRoot.textContent = error.message
    errorRoot.hidden = false
  }
}

async function start() {
  try {
    const bootstrap = await request("/api/bootstrap")
    const registrations = bootstrap.registrations || []
    if (!registrations.length) throw new Error("No block registrations found under graph/.")
    picker.replaceChildren(
      ...registrations.map((registration) => {
        const option = element(
          "option",
          "",
          `${registration.policy_id} · ${registration.block_count} blocks`,
        )
        option.value = registration.path
        return option
      }),
    )
    picker.disabled = false
    await loadRegistration(picker.value)
  } catch (error) {
    blocksRoot.setAttribute("aria-busy", "false")
    errorRoot.textContent = error.message
    errorRoot.hidden = false
  }
}

picker.addEventListener("change", () => loadRegistration(picker.value))
start()