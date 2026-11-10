import "github-markdown-css/github-markdown.css"
import { useEffect, useRef } from "react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"

import { cn } from "@/lib/utils"
import type { PolicyBlock, PolicyDocument } from "@/types"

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
  blocks,
  referencedBlockIds = [],
  highlightedBlockIds = [],
  selectedBlockId,
  onSelectBlock,
}: {
  policy: PolicyDocument
  compact?: boolean
  blocks?: PolicyBlock[]
  referencedBlockIds?: string[]
  highlightedBlockIds?: string[]
  selectedBlockId?: string | null
  onSelectBlock?: (blockId: string) => void
}) {
  const blockElements = useRef<Record<string, HTMLElement | null>>({})
  const referenced = new Set(referencedBlockIds)
  const highlighted = new Set(highlightedBlockIds)

  useEffect(() => {
    const firstBlockId = highlightedBlockIds[0]
    if (firstBlockId) {
      blockElements.current[firstBlockId]?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      })
    }
  }, [highlightedBlockIds])

  if (blocks) {
    return (
      <article
        className={cn(
          "markdown-body policy-preview policy-block-preview",
          compact && "policy-preview-compact"
        )}
        aria-label={`${policy.title} policy blocks`}
        data-color-mode="dark"
      >
        {blocks.map((block) => {
          const isReferenced = referenced.has(block.block_id)
          const isHighlighted = highlighted.has(block.block_id)
          const isSelected = selectedBlockId === block.block_id
          return (
            <section
              key={block.block_id}
              ref={(element) => {
                blockElements.current[block.block_id] = element
              }}
              className={cn(
                "policy-block",
                block.classification === "info"
                  ? "is-info"
                  : isReferenced
                    ? "is-referenced"
                    : "is-unreferenced",
                isHighlighted && "is-referenced",
                isSelected && "is-selected"
              )}
              aria-label={`${block.block_id}, lines ${block.section_covered.line_range.start} to ${block.section_covered.line_range.end}`}
              role="button"
              tabIndex={0}
              onClick={() => onSelectBlock?.(block.block_id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault()
                  onSelectBlock?.(block.block_id)
                }
              }}
            >
              <span className="policy-block-locator">
                {block.block_id} · lines {block.section_covered.line_range.start}-
                {block.section_covered.line_range.end} · {block.classification === "info" ? "information" : isReferenced ? "referenced" : "unreferenced"}
              </span>
              <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  table: ({ children }) => (
                    <div className="policy-table-shell"><table>{children}</table></div>
                  ),
                }}
              >
                {block.text}
              </ReactMarkdown>
            </section>
          )
        })}
      </article>
    )
  }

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
