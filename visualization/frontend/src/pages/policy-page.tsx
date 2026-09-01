import { useEffect, useState } from "react"
import { FileQuestionIcon, FileTextIcon, LoaderCircleIcon } from "lucide-react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"
import { toast } from "sonner"
import "github-markdown-css/github-markdown.css"

import { Badge } from "@/components/ui/badge"
import { api } from "@/lib/api"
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

export function PolicyPage({ packagePath }: { packagePath: string }) {
  const [result, setResult] = useState<{
    packagePath: string
    policy: PolicyDocument | null
    error: string | null
  }>({ packagePath: "", policy: null, error: null })

  useEffect(() => {
    if (!packagePath) return
    api
      .policy(packagePath)
      .then((policy) => setResult({ packagePath, policy, error: null }))
      .catch((requestError: Error) => {
        setResult({
          packagePath,
          policy: null,
          error: requestError.message,
        })
        toast.error(requestError.message)
      })
  }, [packagePath])

  if (!packagePath) {
    return (
      <div className="policy-empty-state">
        <FileQuestionIcon aria-hidden="true" />
        <h1>No policy found</h1>
        <p>
          Add a valid graph package to the graph folder, then reload the
          workspace.
        </p>
      </div>
    )
  }

  if (result.packagePath === packagePath && result.error) {
    return (
      <div className="policy-empty-state">
        <FileQuestionIcon aria-hidden="true" />
        <h1>Policy unavailable</h1>
        <p>{result.error}</p>
      </div>
    )
  }

  if (result.packagePath !== packagePath || !result.policy) {
    return (
      <div className="flex flex-1 items-center justify-center text-muted-foreground">
        <LoaderCircleIcon className="animate-spin" />
        <span className="ml-2 text-sm">Loading policy</span>
      </div>
    )
  }

  const policy = result.policy

  return (
    <div className="policy-workspace">
      <div className="policy-editor">
        <header className="policy-editor-bar">
          <div className="policy-editor-tab">
            <FileTextIcon />
            <div className="min-w-0">
              <h1 className="truncate text-sm font-medium">{policy.title}</h1>
              <p className="truncate text-xs text-muted-foreground">
                {policy.source}
              </p>
            </div>
          </div>
          <Badge variant="outline">Markdown preview</Badge>
        </header>
        <article
          className="markdown-body policy-preview"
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
      </div>
    </div>
  )
}
