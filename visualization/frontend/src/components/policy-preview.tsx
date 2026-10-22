import { useEffect, useMemo, useRef, useState } from "react"
import type { Root, RootContent } from "hast"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import "github-markdown-css/github-markdown.css"

import { ScrollArea } from "@/components/ui/scroll-area"
import { cn } from "@/lib/utils"
import type { PolicyDocument, PolicyHighlight } from "@/types"

const EMPTY_HIGHLIGHTS: PolicyHighlight[] = []
const HIGHLIGHT_BLOCKS = new Set([
  "h1",
  "h2",
  "h3",
  "h4",
  "h5",
  "h6",
  "p",
  "li",
  "tr",
  "pre",
])

function preparePolicyMarkdown(content: string, title: string) {
  const normalized = content.replace(/^\uFEFF/, "")
  const lines = normalized.split(/\r?\n/)
  const titleHeading = `# ${title}`.toLowerCase()
  const titleIndex = lines.findIndex(
    (line) => line.trim().toLowerCase() === titleHeading
  )
  let start = titleIndex > 0 ? titleIndex : 0
  if (!start && lines[0]?.trim() === "---") {
    const headerEnd = lines.findIndex(
      (line, index) => index > 0 && line.trim() === "---"
    )
    if (headerEnd > 0) start = headerEnd + 1
  }
  // Blank hidden metadata instead of removing lines, preserving source positions.
  return lines.map((line, index) => (index < start ? "" : line)).join("\n")
}

function highlightPolicy(highlights: PolicyHighlight[]) {
  return () => (tree: Root) => {
    function visit(node: Root | RootContent): boolean {
      if (node.type !== "root" && node.type !== "element") return false
      const position = node.position
      const isBlock =
        node.type === "element" && HIGHLIGHT_BLOCKS.has(node.tagName)
      const index =
        isBlock && position
          ? highlights.findIndex(
              (span) =>
                position.start.line <= span.end_line &&
                position.end.line >= span.start_line
            )
          : -1
      const span = highlights[index]
      const fullyCovered =
        span &&
        position &&
        span.start_line <= position.start.line &&
        span.end_line >= position.end.line
      // A fully covered list item includes its formula and nested outcomes.
      if (!fullyCovered) {
        let childHighlighted = false
        for (const child of node.children) {
          childHighlighted = visit(child) || childHighlighted
        }
        if (childHighlighted) return true
      }
      if (node.type !== "element" || !position || index < 0) return false
      node.properties.className = ["policy-highlight"]
      node.properties["data-policy-highlight"] = index
      node.properties["data-source-lines"] =
        `${position.start.line}-${position.end.line}`
      return true
    }
    visit(tree)
  }
}

function scrollToPassage(article: HTMLElement | null, index: number) {
  const passage = article?.querySelector<HTMLElement>(
    `[data-policy-highlight="${index}"]`
  )
  const viewport = article?.closest<HTMLElement>(
    '[data-slot="scroll-area-viewport"]'
  )
  if (!passage || !viewport) return
  const toolbarHeight =
    article?.previousElementSibling?.getBoundingClientRect().height ?? 0
  viewport.scrollTo({
    top:
      viewport.scrollTop +
      passage.getBoundingClientRect().top -
      viewport.getBoundingClientRect().top -
      toolbarHeight -
      16,
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "instant"
      : "smooth",
  })
}

export function PolicyPreview({
  policy,
  compact = false,
  highlights,
}: {
  policy: PolicyDocument
  compact?: boolean
  highlights?: PolicyHighlight[]
}) {
  const articleRef = useRef<HTMLElement>(null)
  const [markers, setMarkers] = useState<
    Array<{ top: number; height: number } | null>
  >([])
  const sourceHighlights = useMemo(
    () =>
      (highlights ?? EMPTY_HIGHLIGHTS).filter(
        (span) => span.source_id === policy.source_id
      ),
    [highlights, policy.source_id]
  )
  const highlightPlugin = useMemo(
    () => highlightPolicy(sourceHighlights),
    [sourceHighlights]
  )
  useEffect(() => {
    const frame = requestAnimationFrame(() =>
      scrollToPassage(articleRef.current, 0)
    )
    return () => cancelAnimationFrame(frame)
  }, [policy.content, sourceHighlights])

  useEffect(() => {
    const article = articleRef.current
    const viewport = article?.closest<HTMLElement>(
      '[data-slot="scroll-area-viewport"]'
    )
    if (!article || !viewport) return
    const measure = () => {
      const viewportTop = viewport.getBoundingClientRect().top
      const scrollTop = viewport.scrollTop
      const total = viewport.scrollHeight
      setMarkers(
        sourceHighlights.map((_, index) => {
          const passages = Array.from(
            article.querySelectorAll<HTMLElement>(
              `[data-policy-highlight="${index}"]`
            )
          )
          if (!passages.length) return null
          const first = passages[0].getBoundingClientRect()
          const last = passages[passages.length - 1].getBoundingClientRect()
          return {
            top: ((first.top - viewportTop + scrollTop) / total) * 100,
            height: ((last.bottom - first.top) / total) * 100,
          }
        })
      )
    }
    const observer = new ResizeObserver(measure)
    observer.observe(article)
    observer.observe(viewport)
    const frame = requestAnimationFrame(measure)
    return () => {
      observer.disconnect()
      cancelAnimationFrame(frame)
    }
  }, [policy.content, sourceHighlights])

  const article = (
    <article
      ref={articleRef}
      className={cn(
        "markdown-body policy-preview",
        compact && "policy-preview-compact"
      )}
      data-color-mode="dark"
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[highlightPlugin]}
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
  if (!highlights) return article

  return (
    <section className="policy-reader" aria-label="Policy context">
      <ScrollArea className="policy-scroll-area h-full">
        <nav className="policy-source-nav" aria-label="Linked policy passages">
          <h2 className="policy-source-label">
            Paystub Policy in Natural Language
          </h2>
          {!sourceHighlights.length && (
            <p className="policy-source-note">
              No linked policy passage for this node.
            </p>
          )}
          <div className="policy-source-links">
            {sourceHighlights.map((span, index) => (
              <button
                key={`${span.start_line}-${span.end_line}`}
                type="button"
                onClick={() => scrollToPassage(articleRef.current, index)}
                aria-label={`Go to policy lines ${span.start_line} to ${span.end_line}`}
              >
                {span.start_line === span.end_line
                  ? `Line ${span.start_line}`
                  : `Lines ${span.start_line}–${span.end_line}`}
              </button>
            ))}
          </div>
          {sourceHighlights
            .filter((span) => span.note)
            .map((span) => (
              <p className="policy-source-note" key={span.start_line}>
                {span.note}
              </p>
            ))}
        </nav>
        {article}
      </ScrollArea>
      <nav className="policy-overview" aria-label="Policy highlights overview">
        {sourceHighlights.map((span, index) => {
          const marker = markers[index]
          return (
            marker && (
              <button
                key={`${span.start_line}-${span.end_line}`}
                className="policy-overview-marker"
                style={{ top: `${marker.top}%`, height: `${marker.height}%` }}
                type="button"
                aria-label={`Jump to highlighted policy lines ${span.start_line} to ${span.end_line}`}
                title={`Highlighted lines ${span.start_line}–${span.end_line}`}
                onClick={() => scrollToPassage(articleRef.current, index)}
              />
            )
          )
        })}
      </nav>
    </section>
  )
}
