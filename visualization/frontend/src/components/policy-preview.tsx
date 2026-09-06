import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import "github-markdown-css/github-markdown.css"

import { cn } from "@/lib/utils"
import type { PolicyDocument } from "@/types"

function preparePolicyMarkdown(content: string, title: string) {
  const normalized = content.replace(/^\uFEFF/, "")
  const lines = normalized.split(/\r?\n/)
  const titleHeading = `# ${title}`.toLowerCase()
  const titleIndex = lines.findIndex(
    (line) => line.trim().toLowerCase() === titleHeading
  )

  if (titleIndex > 0) return lines.slice(titleIndex).join("\n").trim()

  if (lines[0]?.trim() === "---") {
    const headerEnd = lines.findIndex(
      (line, index) => index > 0 && line.trim() === "---"
    )
    if (headerEnd > 0)
      return lines
        .slice(headerEnd + 1)
        .join("\n")
        .trim()
  }

  return normalized.trim()
}

export function PolicyPreview({
  policy,
  compact = false,
}: {
  policy: PolicyDocument
  compact?: boolean
}) {
  return (
    <article
      className={cn(
        "markdown-body policy-preview",
        compact && "policy-preview-compact"
      )}
      data-color-mode="dark"
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          table: ({ children }) => (
            <div className="policy-table-shell">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {preparePolicyMarkdown(policy.content, policy.title)}
      </ReactMarkdown>
    </article>
  )
}
